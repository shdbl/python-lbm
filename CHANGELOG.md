# 更新日志

本文件记录 python-lbm 的重要变更。

## 0.2.0

新增本地交互式三维模拟控制台（`python-lbm studio`）。

- 新增 `python_lbm.studio` 子包与 `python-lbm studio` 命令行入口（源码目录支持双击 `python-lbm.cmd`），提供零前端构建、离线运行的本地 Web 三维模拟控制台。
- 支持正射投影地球渲染（Canvas 2D + 真实高斯纬度双线性插值 + 地形海岸线与风场流线）、地图选点、垂直廓线实时预览、200/500/850 hPa 等气压层切换、试验档案管理与 NetCDF 导出。
- 新增 `python_lbm.run.step_observer` 可选上下文钩子，用于实时观察每个积分步而不影响常规库/CLI 运行与 C++ 加速段。
- 修复 Windows 下非 ASCII 路径中 `netCDF4` 临时文件创建/重开编码差异导致导出失败的问题。
- 新增 `docs/studio.md` 控制台文档、`tests/test_studio.py` 与 `tools/build_studio_map.py`。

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
