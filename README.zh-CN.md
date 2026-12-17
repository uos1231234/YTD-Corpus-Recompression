# YTD Corpus Recompression（毅拓达语料重压缩）

[English](README.md) · [文件格式](FORMAT.md) · [实测与复现](BENCHMARKS.md)

YTD 用来给 gzip 语料做冷备份。还原后，原来的文件名字段、时间戳、tar 元数据和填充仍在原来的位置，整份压缩文件的 SHA-256 应与下载时相同。适合需要依照旧清单复现数据、可以接受较慢恢复速度的场景。训练时继续使用原来的分片。

在 [Stack V2 Edu 的一个公开完整分片](BENCHMARKS.md)上，原包 474.45 MB，重压后 353.52 MB，节省 **25.49%**。在共享的普通 CPU 环境中，含逐字节校验的压缩耗时约 28 分 39 秒，独立恢复耗时约 19 分 28 秒。此结果仅覆盖该分片。

## 使用方法

请用 Python 3.11 或更新版本的独立环境，在仓库目录执行下列命令。前两条安装工具并显示恢复环境依赖，后两条只使用生成的测试数据。

```sh
python -m pip install .
python -c "import sys, zlib; print(sys.version, zlib.ZLIB_RUNTIME_VERSION)"
python benchmark.py
python -m unittest -v
```

下列命令分别进行压缩、校验和还原。每次成功都会显示原始 gzip 文件的 SHA-256。两个输出路径都应当尚不存在。

```sh
ytd pack part.json.gz part.ycr
ytd verify part.ycr
ytd restore part.ycr recovered.json.gz
```

压缩时先还原并逐字节比对输入，成品更小才会保留。做对照实验时可用 `--allow-larger` 保留膨胀样本。请另外保存原始清单与恢复环境，在实际恢复机器上校验原件摘要，再决定如何管理原包。程序不会主动删除原件。

## 适用范围

- 支持单流 gzip，可无附加字段或仅有文件名。也支持以小写 `.tar.gz` 或 `.tgz` 结尾、包含普通 `.json.gz` 或 `.jsonl.gz` 成员的嵌套包。内层单个压缩成员最多 128 MiB，tar 间隙和末尾各最多 1 MiB，重建配方压缩前后均限 16 MiB。
- 通过回放 zlib 压缩等级和结束方式识别可重建的压缩流。内层原文跨成员连续编码，每 16 MiB 重置一次 PPMd 模型。无法精确重建时直接拒绝，不会近似恢复。串接 gzip、Parquet 和 Zstandard 不在支持范围内。
- 恢复时需要相同的 zlib 运行时版本。不同构建仍可能产生不同字节，请保留经过测试的解码环境。目标位置需要容纳临时文件。POSIX 系统上的输出文件系统需支持硬链接。
- 仅处理可信归档。重压后依然可以恢复原文及路径、时间戳等元数据。工具不提供加密、匿名化或来源认证，也不限制还原后的文件总大小。

PPMd 和可逆重压已有先例。YTD 的工作集中在语料分片的参数识别、跨成员分帧、保留容器结构与发布前核对。代码采用 Apache-2.0，外部依赖和语料各自沿用原许可。
