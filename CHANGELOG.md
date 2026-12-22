# 更新日志

本文件记录 python-lbm 的重要变更。

## 0.1.1

兼容性与可用性修复版本。

- 顶层导出 `TimeStep` 与 `Dissipation`，可直接传入 `model.configure(...)`，并新增 `.to_dict()`。
- 统一 dataclass 对象与字典写法的配置归一化，避免二者生成不同的 canonical 配置与续跑哈希。
- 为 `LBM` 和 `Result` 增加 `__repr__`；`print(model)` 现在会显示相对默认值发生变化的阻尼/扩散字段。
- 改进积分运行时的逐日进度输出格式。
- 增强 `__repr__` 对未校验配置或缺失输出元数据的容错。
- 同步更新用户手册和 API 文档。

## 0.1.0

首个公开发布版本（Windows x86-64，CPython 3.9–3.12）。

- T42L20 CLASSIC 干动力线性斜压模式核心，支持 Python 参考后端和 C++17 原生加速后端。
- `LBM` / `Result` 高层 API，涵盖基本态准备、强迫生成、积分、后处理、批量试验和断点续跑。
- 经典 Gtool/GRD 文件读写、NetCDF/xarray 输入输出和气压层后处理。
- 通过独立数据包 `python-lbm-data` 提供由 NOAA NCEP/NCAR 再分析资料和 ETOPO5 独立重建的 T42 示例气候数据。
- 提供命令行入口 `python -m python_lbm` 和安装后的 `python-lbm` 命令。

详细用法见 [用户手册](docs/index.md)，已知限制见 [已知限制](docs/science/known-limitations.md)。
