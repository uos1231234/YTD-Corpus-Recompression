# YTD Corpus Recompression

[中文说明](README.zh-CN.md) · [Archive format](FORMAT.md) · [Measurements](BENCHMARKS.md)

YTD makes smaller cold copies of supported gzip corpus shards. Restoring a
copy recreates the original **compressed file**, including its gzip header,
tar metadata and padding. This matters when a data manifest pins the SHA-256
of the downloaded file.

Use the original JSONL shards for training. Keep YTD archives separately on
a storage tier where a slower restore is acceptable. Test a restore on the
intended recovery machine before relying on it.

On [one public Stack V2 Edu shard](BENCHMARKS.md), YTD stored 474.45 MB
of gzip data in 353.52 MB, saving **25.49%**. On a shared CPU runtime,
packing with byte verification took 28 min 39 s and a separate restore took
19 min 28 s. This is a measured tradeoff for a single shard.

## Try it

Use Python 3.11 or later in an isolated environment. Run the following from a
checkout. The only runtime package is [pyppmd](https://github.com/miurahr/pyppmd)
1.3.3. Record the Python and zlib versions with the backup.

```sh
python -m pip install .
python -c "import sys, zlib; print(sys.version, zlib.ZLIB_RUNTIME_VERSION)"
python benchmark.py
python -m unittest -v
```

For your own trusted shard, use fresh paths for both outputs.

```sh
ytd pack part.json.gz part.ycr
ytd verify part.ycr
ytd restore part.ycr recovered.json.gz
python -c "import hashlib; print(hashlib.file_digest(open('recovered.json.gz','rb'), 'sha256').hexdigest())"
```

Compare the printed digest with an independently saved original hash. The
same commands work for a supported `.tar.gz` containing compressed members.
Each successful command prints the SHA-256 of the original gzip file.

## What it does

1. Replay the gzip stream with candidate zlib levels and two final flush
   sequences. Keep a recipe only if every compressed byte matches.
2. For a nested tar, preserve the bytes between payloads and identify the
   recipe of each inner gzip. Concatenate the decoded payloads in storage
   order, without parsing records or discarding duplicates.
3. Encode 16 MiB frames using PPMd I, order 6, with a 64 MiB model. Context
   can cross short member boundaries within a frame. Each frame carries a
   digest of its compressed payload.
4. Restore into a byte comparator before publishing a new archive. Refuse
   files that do not shrink unless `--allow-larger` is given for a trial.
   Restore writes to a temporary file and publishes only after the original
   SHA-256 matches. Existing output paths are never replaced.

## Limits

- Single gzip streams with plain headers or an optional filename. No
  concatenated streams, arbitrary DEFLATE encoders, Parquet or Zstandard.
  Matching is deliberately conservative. Some well-formed files will fail.
- Lowercase `.tar.gz` and `.tgz` select the nested mode. It accepts regular
  `.json.gz` and `.jsonl.gz` members and directory metadata. Inner gzip
  files can be up to 128 MiB **compressed**, individual gaps and the tail up
  to 1 MiB each, and the recipe up to 16 MiB before and after gzip.
- Keep a matching zlib runtime. The reader checks the version string. Even
  equal strings can hide build differences, so test the actual recovery
  environment. Keep enough space for a temporary output. On POSIX the
  destination filesystem must support hard links.
- Use only **trusted archives**. Headers may retain paths, names, owners and
  timestamps. Compression does not encrypt or anonymize data. Hashes detect
  corruption but cannot authenticate a sender. Decoded output has no global
  size bound. The Python streaming callback sees bytes before the final
  digest check. Use the CLI for verified file publication.

## Scope and related work

[Precomp](https://github.com/schnaader/precomp-cpp) and
[preflate-rs](https://github.com/microsoft/preflate-rs) are prior work on
recoverable recompression. YTD is an independent implementation for a
narrow archive layout. Its contribution is the combination of per-member
replay, a shared framed corpus stream and exact gzip reconstruction with
verification before publication. PPMd, DEFLATE and reversible recompression
are established techniques. No tensor transform or neural model is used.

YTD source is licensed under [Apache-2.0](LICENSE). PyPPMd is installed
separately under its own license. Corpus licenses and access conditions
remain with their respective owners. No training data is distributed here.
