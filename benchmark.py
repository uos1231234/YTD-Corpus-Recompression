"""Reproduce an end-to-end trial. Supply a trusted shard or use a generated tar."""
import argparse
import gzip
import io
import json
import lzma
import platform
import random
import tarfile
import tempfile
import time
import zlib
from pathlib import Path

import pyppmd

import ytd


def fixture(path):
    rng = random.Random(1729)
    with (path.open("wb") as file,
          gzip.GzipFile(filename="sample.tar", fileobj=file, mode="wb",
                        mtime=0, compresslevel=6) as wrapper,
          tarfile.open(fileobj=wrapper, mode="w") as tar):
        for i in range(16):
            lines = []
            for j in range(512):
                a, b = rng.randrange(100000), rng.randrange(100000)
                row = dict(id=f"{i}/{j}", source="synthetic",
                           text=f"What is {a} plus {b}? The sum is {a+b}.")
                lines.append(json.dumps(row).encode() + b"\n")
            chunk = gzip.compress(b"".join(lines), 1 + i % 9, mtime=0)
            info = tarfile.TarInfo(f"part-{i:02}.jsonl.gz")
            info.size = len(chunk)
            tar.addfile(info, io.BytesIO(chunk))


def trial(src, work, expected=None):
    sha = ytd.digest(src)
    if expected and sha != expected.lower():
        raise ValueError("source SHA-256 mismatch")
    archive, restored = work / "trial.ycr", work / "restored.gz"
    t = time.perf_counter()
    ytd.convert("pack", src, archive, allow_larger=True)
    packed = time.perf_counter()
    ytd.convert("restore", archive, restored)
    end = time.perf_counter()
    if ytd.digest(restored) != sha:
        raise ValueError("restored file differs")
    size, coded = src.stat().st_size, archive.stat().st_size
    result = dict(original_bytes=size, archive_bytes=coded,
                  reduction_percent=round(100 * (1 - coded / size), 3),
                  pack_with_verification_s=round(packed - t, 3),
                  restore_s=round(end - packed, 3), original_sha256=sha,
                  python=platform.python_version(), pyppmd=pyppmd.__version__,
                  zlib=zlib.ZLIB_RUNTIME_VERSION)
    if size < (16 << 20):
        original = src.read_bytes()
        result.update(direct_xz_bytes=len(lzma.compress(original)),
                      direct_ppmd_payload_bytes=len(ytd.encode(original)))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shard", type=Path, nargs="?")
    parser.add_argument("--sha256")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        if not args.shard:
            args.shard = work / "generated.tar.gz"
            fixture(args.shard)
        trial(args.shard, work, args.sha256)
