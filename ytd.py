"""YTD Corpus Recompression. Use only on trusted local archives."""
import argparse
import base64
import gzip
import hashlib
import io
import json
import os
import struct
import tarfile
import tempfile
import zlib
from pathlib import Path

import pyppmd

BLOCK = 16 << 20
MEMORY = 64 << 20
ORDER = 6
HEADER = struct.Struct("<4sBI")
FRAME = struct.Struct("<II")
MAX_RECIPE = 16 << 20
MAX_MEMBER = 128 << 20  # compressed bytes of an inner member
MAX_GAP = 1 << 20


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_exact(stream, n):
    require(n >= 0, "negative read length")
    data = stream.read(n)
    require(len(data) == n, "truncated input")
    return data


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def unb64(value):
    return base64.b64decode(value, validate=True)


def gzip_header(stream):
    head = bytearray(read_exact(stream, 10))
    require(head[:3] == b"\x1f\x8b\x08" and head[3] in (0, 8),
            "expected gzip with optional filename only")
    if head[3] == 8:
        for _ in range(65536):
            head.extend(read_exact(stream, 1))
            if not head[-1]:
                break
        else:
            raise ValueError("gzip filename too long")
    return bytes(head)


def find_recipe(open_input, hint=None):
    """Reject a level as soon as a byte differs. No DEFLATE patch data."""
    with open_input() as f:
        head = gzip_header(f)
    preferred = {2: 9, 4: 1}.get(head[8], 6)
    levels = dict.fromkeys([hint, preferred, 6, 3, 1, 9, 2, 4, 5, 7, 8, 0])
    for level in levels:
        if level is None:
            continue
        with open_input() as source, open_input() as reference:
            reference.seek(len(head))
            obj = zlib.compressobj(level, wbits=-15)
            size = crc = 0
            with gzip.GzipFile(fileobj=source, mode="rb") as decoded:
                while chunk := decoded.read(1 << 20):
                    size += len(chunk)
                    crc = zlib.crc32(chunk, crc)
                    part = obj.compress(chunk)
                    if reference.read(len(part)) != part:
                        break
                else:
                    trailer = struct.pack("<II", crc, size & 0xffffffff)
                    plain = obj.copy().flush() + trailer
                    sync = obj.flush(zlib.Z_SYNC_FLUSH) + obj.flush() + trailer
                    rest = reference.read(max(len(plain), len(sync)) + 1)
                    if rest in (plain, sync):
                        return b64(head), size, level, rest == sync
    raise ValueError("cannot reproduce this gzip stream with local zlib")


def scan(path, nested):
    header, size, level, sync = find_recipe(lambda: path.open("rb"))
    recipe = dict(sha256=digest(path), zlib=zlib.ZLIB_RUNTIME_VERSION,
                  outer=header, level=level, sync=sync, size=size)
    if not nested:
        return recipe
    members = []
    hint = None
    with tarfile.open(path, mode="r:gz") as tar, gzip.open(path) as raw:
        for entry in tar:
            if entry.isdir():
                continue
            require(entry.isfile() and not entry.issparse() and
                    entry.name.endswith((".jsonl.gz", ".json.gz")),
                    "expected regular gzipped JSON(L) members")
            gap = entry.offset_data - raw.tell()
            require(0 <= gap <= MAX_GAP and entry.size <= MAX_MEMBER,
                    "tar gap or member too large")
            before = read_exact(raw, gap)
            data = read_exact(raw, entry.size)
            params = find_recipe(lambda: io.BytesIO(data), hint)
            hint = params[2]
            members.append([b64(before), *params])
        suffix = raw.read(MAX_GAP + 1)
        require(members and len(suffix) <= MAX_GAP, "empty tar or long tail")
    recipe.update(members=members, suffix=b64(suffix))
    return recipe


def raw_blocks(path, nested):
    """Share a PPM context across file boundaries until a frame fills."""
    if not nested:
        with gzip.open(path) as f:
            while chunk := f.read(BLOCK):
                yield chunk
        return
    carry = bytearray()
    with tarfile.open(path, "r:gz") as tar:
        for entry in tar:
            if entry.isdir():
                continue
            with tar.extractfile(entry) as packed, gzip.GzipFile(fileobj=packed) as f:
                while chunk := f.read(BLOCK - len(carry)):
                    carry.extend(chunk)
                    if len(carry) == BLOCK:
                        yield bytes(carry)
                        carry.clear()
    if carry:
        yield bytes(carry)


def encode(data):
    enc = pyppmd.Ppmd8Encoder(ORDER, MEMORY)
    # Preserve the model across small writes, including incompressible runs.
    parts = (enc.encode(data[i:i+8192]) for i in range(0, len(data), 8192))
    return b"".join(parts) + enc.flush()


class GzipWriter:
    def __init__(self, emit, header, level, sync):
        self.emit = emit
        self.sync = sync
        self.obj = zlib.compressobj(level, wbits=-15)
        self.size = self.crc = 0
        emit(unb64(header))

    def push(self, data):
        self.size += len(data)
        self.crc = zlib.crc32(data, self.crc)
        self.emit(self.obj.compress(data))

    def finish(self):
        if self.sync:
            self.emit(self.obj.flush(zlib.Z_SYNC_FLUSH))
        self.emit(self.obj.flush())
        self.emit(struct.pack("<II", self.crc, self.size & 0xffffffff))



def write_archive(source, out, nested):
    recipe = scan(source, nested)
    raw = json.dumps(recipe, separators=(",", ":")).encode("ascii")
    require(len(raw) <= MAX_RECIPE, "recipe too large")
    meta = gzip.compress(raw, mtime=0)
    require(len(meta) <= MAX_RECIPE, "compressed recipe too large")
    out.write(HEADER.pack(b"YCR1", 3, len(meta)))
    out.write(meta)
    for block in raw_blocks(source, nested):
        payload = encode(block)
        out.write(FRAME.pack(len(block), len(payload)))
        out.write(hashlib.sha256(payload).digest())
        out.write(payload)


def restore(stream, emit):
    magic, codec, size = HEADER.unpack(read_exact(stream, HEADER.size))
    require(magic in (b"YCR1", b"ICR1") and codec == 3, "unknown archive format")
    require(0 < size <= MAX_RECIPE, "bad recipe length")
    with gzip.GzipFile(fileobj=io.BytesIO(read_exact(stream, size))) as meta:
        raw = meta.read(MAX_RECIPE + 1)
    require(len(raw) <= MAX_RECIPE, "recipe too large")
    recipe = json.loads(raw)
    require(recipe["zlib"] == zlib.ZLIB_RUNTIME_VERSION,
            f"need zlib {recipe['zlib']}, found {zlib.ZLIB_RUNTIME_VERSION}")

    def blocks():
        while header := stream.read(FRAME.size):
            length, size = FRAME.unpack(header)
            require(0 < length <= BLOCK and 0 < size <= 2 * BLOCK, "invalid frame")
            checksum = read_exact(stream, 32) if magic == b"YCR1" else None
            payload = read_exact(stream, size)
            if checksum is not None:
                require(hashlib.sha256(payload).digest() == checksum, "bad frame checksum")
            decoder = pyppmd.Ppmd8Decoder(ORDER, MEMORY)
            decoded = decoder.decode(payload, length + 1)
            require(decoder.eof and len(decoded) == length, "bad PPMd output")
            yield decoded

    verifier = hashlib.sha256()

    def write(data):
        verifier.update(data)
        emit(data)

    outer = GzipWriter(write, recipe["outer"], recipe["level"], recipe.get("sync", False))
    chunks = iter(blocks())
    if "members" in recipe:
        buf = memoryview(b"")
        for gap, header, length, level, sync in recipe["members"]:
            require(length >= 0, "negative member length")
            outer.push(unb64(gap))
            inner = GzipWriter(outer.push, header, level, sync)
            while length:
                if not buf:
                    buf = memoryview(next(chunks, b""))
                    require(buf, "missing member bytes")
                n = min(length, len(buf))
                inner.push(buf[:n])
                length -= n
                buf = buf[n:]
            inner.finish()
        require(not buf and next(chunks, None) is None, "extra member bytes")
        outer.push(unb64(recipe["suffix"]))
    else:
        for block in chunks:
            outer.push(block)
    if magic == b"YCR1":
        require(outer.size == recipe["size"], "size mismatch")
    outer.finish()
    require(verifier.hexdigest() == recipe["sha256"], "archive hash mismatch")
    return verifier.hexdigest()


def convert(action, source, destination, *, allow_larger=False):
    """Publish only after verification, never replacing an existing path."""
    source, destination = Path(source), Path(destination)
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    require(action in ("pack", "restore"), "unknown action")
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        tmp = Path(folder) / "result"
        if action == "pack":
            nested = source.name.endswith((".tar.gz", ".tgz"))
            with tmp.open("xb") as out:
                write_archive(source, out, nested)
            with tmp.open("rb") as packed, source.open("rb") as original:
                def compare(data):
                    require(original.read(len(data)) == data, "byte comparison failed")

                sha = restore(packed, compare)
                require(not original.read(1), "truncated reconstruction")
            require(allow_larger or tmp.stat().st_size < source.stat().st_size,
                    "no space saving, use --allow-larger for experiments")
        else:
            with source.open("rb") as packed, tmp.open("xb") as out:
                sha = restore(packed, out.write)
        # Hard-link publication is atomic on common local file systems. exFAT
        # lacks hard links, so use a no-replace rename on Windows instead.
        if os.name == "nt":
            tmp.rename(destination)
        else:
            os.link(tmp, destination)
    return sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["pack", "restore", "verify"])
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    parser.add_argument("--allow-larger", action="store_true")
    args = parser.parse_args()
    if (args.action == "verify") != (args.destination is None):
        parser.error("supply a destination for pack or restore only")
    if args.allow_larger and args.action != "pack":
        parser.error("--allow-larger requires pack")
    try:
        if args.action == "verify":
            with args.source.open("rb") as f:
                print(restore(f, lambda data: None))
        else:
            print(convert(args.action, args.source, args.destination,
                          allow_larger=args.allow_larger))
    except (OSError, ValueError, KeyError, TypeError, struct.error, EOFError,
            tarfile.TarError, zlib.error, pyppmd.PpmdError) as exc:
        parser.exit(1, f"ytd: {type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()
