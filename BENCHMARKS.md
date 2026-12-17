# Measurements

## Controlled example

Run `python benchmark.py` after installation. The fixture creates 16 gzip
members of generated arithmetic examples, with mixed compression levels,
inside one gzip-compressed tar. Results below were measured on Linux with
CPython 3.13.18, zlib 1.3 and PyPPMd 1.3.3. Different builds may produce
different files.

| Representation | Bytes |
| --- | ---: |
| Original nested gzip | 131,455 |
| XZ applied directly to the original | 131,524 |
| PPMd applied directly, payload only | 135,212 |
| YCR1, including recipe and frame checksum | 77,298 |

This deliberately repetitive fixture tests the value of looking through
both compression layers. It does not predict results for real corpora.

## One published single gzip shard

We selected the smallest of 95 gzip shards by file size before measuring
compression. The source is [Stack V2 Edu](https://huggingface.co/datasets/common-pile/stackv2_edu_filtered/tree/c354dbe88469a1153e97c6a63ac50591849654de)
at revision `c354dbe88469a1153e97c6a63ac50591849654de`, file
`stack-edu-0094.json.gz`. Consult the dataset card for licensing and
access terms. No source records are included here.

Download the file separately and run:

```sh
python benchmark.py stack-edu-0094.json.gz --sha256 fab627a4e8add9478c5c08107cf5f2385bab1c3f741a3771a855cb1c32d09f56
```

| Quantity | Result |
| --- | ---: |
| Uncompressed stream | 2,108,683,520 bytes |
| Original gzip | 474,450,587 bytes |
| YCR1 file | 353,520,193 bytes |
| Reduction relative to gzip | 25.49% |
| Pack, including byte comparison | 1,718.97 seconds |
| Restore to a separate file | 1,168.26 seconds |

An independent byte comparison and SHA-256 check matched the original
after restoring to a new file. The archive produced in this run had digest
`eefcd382b56ec4c7d96565c29a4cdc5f9c65b92d547a8dca18873aea460bfbec`.
Compare the original gzip digest for recovery checks. Container metadata
can vary across builds. The gzip recipe
used compression level 9 and a final sync flush. The trial used a two-vCPU
Google Colab CPU runtime on Linux, CPython 3.13.18, zlib 1.3 and PyPPMd
1.3.3. Times are wall clock measurements from one run sharing the machine
with other checks. They exclude download, a separate exploratory recipe
probe and an independent final file hash. The pack command rediscovers the
recipe. Sizes include the archive metadata but exclude the Python runtime
and package installation.

The tradeoff is CPU time for storage. Restoring the exact gzip stream
requires running DEFLATE again. Keep the gzip files for regular reads,
streaming and random access. Benchmark representative shards before
estimating a storage budget. No claim is made for the rest of the dataset.
