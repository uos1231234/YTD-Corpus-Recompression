"""Test with generated data only. No corpus or network required."""
import gzip
import io
import struct
import subprocess
import sys
import random
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ytd


def member(data, level=6, sync=False):
    stream = io.BytesIO()
    with gzip.GzipFile(filename="records.jsonl", mode="wb", mtime=123,
                       fileobj=stream, compresslevel=level) as out:
        out.write(data)
        if sync:
            out.flush()
    return stream.getvalue()


def nested(entries):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 123.25
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(raw.getvalue(), compresslevel=5, mtime=123)


class TestCorpus(unittest.TestCase):
    def setUp(self):
        wd = tempfile.TemporaryDirectory()
        self.addCleanup(wd.cleanup)
        self.root = Path(wd.name)
        self.archive = self.root / "result.ycr"
        self.output = self.root / "restored"

    def check(self, data, name="doc.json.gz"):
        source = self.root / name
        source.write_bytes(data)
        sha = ytd.convert("pack", source, self.archive, allow_larger=True)
        self.assertEqual(sha, ytd.digest(source))
        self.assertEqual(ytd.convert("restore", self.archive, self.output), sha)
        self.assertEqual(self.output.read_bytes(), data)
        self.assertEqual(source.read_bytes(), data)
        self.archive.unlink()
        self.output.unlink()

    def test_single_and_empty(self):
        for level in (0, 1, 3, 6, 9):
            self.check(member(b"", level))
            self.check(member(b'{"a":2}\r\n' * 300, level, sync=True))
        self.check(gzip.compress(bytes(range(256)) * 100, mtime=0))

    def test_nested_across_frames(self):
        long_name = "sub/" + "x" * 122 + ".jsonl.gz"
        data = nested([(long_name, member(b"A" * 10000, 3)),
                       ("b.json.gz", member(b"", 9)),
                       ("c.jsonl.gz", member("绀轰緥\n".encode() * 4096, 6, True))])
        with patch.object(ytd, "BLOCK", 16384):
            self.check(data, "samples.tar.gz")

    def test_refuse_overwrite_and_growth(self):
        source = self.root / "small.gz"
        source.write_bytes(member(b"a"))
        with self.assertRaisesRegex(ValueError, "space saving"):
            ytd.convert("pack", source, self.archive)
        self.assertFalse(self.archive.exists())
        self.archive.write_bytes(b"mine")
        with self.assertRaises(FileExistsError):
            ytd.convert("pack", source, self.archive)
        self.assertEqual(self.archive.read_bytes(), b"mine")

    def test_reject_unsupported(self):
        for name, data in [("multi.gz", member(b"x") + member(b"y")),
                           ("bad.tar.gz", nested([("notes.txt", b"x")])),
                           ("short.gz", member(b"x")[:-1])]:
            source = self.root / name
            source.write_bytes(data)
            with self.assertRaises((ValueError, EOFError, OSError)):
                ytd.convert("pack", source, self.archive, allow_larger=True)
            self.assertFalse(self.archive.exists())

    def test_corruption(self):
        source = self.root / "sample.gz"
        source.write_bytes(member(b"a" * 30000))
        ytd.convert("pack", source, self.archive, allow_larger=True)
        data = self.archive.read_bytes()
        for bad in (data[:4], data[:-1], data + b"\x00",
                    data[:-1] + bytes([data[-1] ^ 1]),
                    ytd.HEADER.pack(b"YCR1", 3, 2**31)):
            self.archive.write_bytes(bad)
            with self.assertRaises((ValueError, struct.error)):
                ytd.convert("restore", self.archive, self.output)
            self.assertFalse(self.output.exists())

    def test_cli_paths_and_round_trip(self):
        src = self.root / "tiny example.json.gz"
        contents = gzip.compress(b'{"name":"a"}\n' * 400, mtime=0)
        src.write_bytes(contents)

        def invoke(*args):
            return subprocess.run([sys.executable, "-m", "ytd", *args],
                                  capture_output=True, text=True)

        expected = ytd.digest(src)
        packed = invoke("pack", src, self.archive, "--allow-larger")
        self.assertEqual(packed.returncode, 0, packed.stderr)
        self.assertEqual(invoke("verify", self.archive).stdout.strip(), expected)
        self.assertEqual(invoke("restore", self.archive, self.output).returncode, 0)
        self.assertEqual(self.output.read_bytes(), contents)
        self.assertNotEqual(invoke("restore", self.archive, self.output).returncode, 0)
        self.assertEqual(self.output.read_bytes(), contents)

    def test_wrong_final_hash(self):
        src = self.root / "single.gz"
        src.write_bytes(member(b"data"))
        ytd.convert("pack", src, self.archive, allow_larger=True)
        data = self.archive.read_bytes()
        head = ytd.HEADER.size
        magic, kind, n = ytd.HEADER.unpack(data[:head])
        recipe = json.loads(gzip.decompress(data[head:head+n]))
        recipe["sha256"] = "0" * 64
        meta = gzip.compress(json.dumps(recipe).encode())
        self.archive.write_bytes(ytd.HEADER.pack(magic, kind, len(meta))
                                 + meta + data[head+n:])
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            ytd.convert("restore", self.archive, self.output)
        self.assertFalse(self.output.exists())

    def test_incompressible_frame_boundary(self):
        rng = random.Random(42)
        self.check(gzip.compress(rng.randbytes(ytd.BLOCK + 13), compresslevel=1))

    def test_legacy_ppmd_layout(self):
        data = nested([("shard.json.gz", member(b"hello\n" * 60))])
        src = self.root / "sample.tar.gz"
        src.write_bytes(data)
        recipe = ytd.scan(src, True)
        del recipe["size"], recipe["sync"]
        meta = gzip.compress(json.dumps(recipe).encode())
        payload = ytd.encode(b"hello\n" * 60)
        self.archive.write_bytes(ytd.HEADER.pack(b"ICR1", 3, len(meta)) + meta +
                                 ytd.FRAME.pack(360, len(payload)) + payload)
        ytd.convert("restore", self.archive, self.output)
        self.assertEqual(self.output.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
