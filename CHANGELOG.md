# 更新日志

本文件记录 python-lbm 的重要变更。

## 0.1.0

首个公开发布版本（Windows x86-64，CPython 3.9–3.12）。

- T42L20 CLASSIC 干动力线性斜压模式核心，支持 Python 参考后端和 C++17 原生加速后端。
- `LBM` / `Result` 高层 API，涵盖基本态准备、强迫生成、积分、后处理、批量试验和断点续跑。
- 经典 Gtool/GRD 文件读写、NetCDF/xarray 输入输出和气压层后处理。
- 通过独立数据包 `python-lbm-data` 提供由 NOAA NCEP/NCAR 再分析资料和 ETOPO5 独立重建的 T42 示例气候数据。
- 提供命令行入口 `python -m python_lbm` 和安装后的 `python-lbm` 命令。

详细用法见 [用户手册](docs/index.md)，已知限制见 [已知限制](docs/science/known-limitations.md)。
