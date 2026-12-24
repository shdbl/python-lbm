# 发布说明

## 0.2.0（当前版本）

`python_lbm` 0.2.0 新增离线本地交互式三维模拟控制台（`python-lbm studio`），继续保持 Windows x86-64、CPython 3.9–3.12 支持范围。配套数据包同步发布 `python-lbm-data` 0.2.0（数据内容与 0.1.0/0.1.1 一致）。

### 主要新特性与修复

- **交互式三维模拟控制台（`python-lbm studio`）**：新增 `python_lbm.studio` 子包与命令行入口 `python-lbm studio`（源码目录也可双击 `python-lbm.cmd`），启动仅监听 `127.0.0.1` 的本地服务并自动打开浏览器。
- **实时地球可视化与交互**：基于 Canvas 2D 逐像素正射投影与真实高斯纬度查找表，支持风速/位势高度/温度扰动渲染、动态风场流线、地图选点、垂直廓线实时预览、多气压层切换、试验档案管理与 NetCDF 导出。
- **可选积分观测钩子**：`python_lbm.run.step_observer` 支持只读观察积分步，不影响普通 API/CLI 运行。
- **Windows 中文路径兼容修复**：修复 `netCDF4` 在 Windows 非 ASCII 路径下创建与重开临时文件的编码问题。
- 新增[控制台使用说明](studio.md)与 `tests/test_studio.py`。

## 0.1.1

`python_lbm` 0.1.1 是 0.1.0 的兼容性修复版本，继续保持 Windows x86-64、CPython 3.9–3.12 的支持范围。配套数据包同步发布 `python-lbm-data` 0.1.1，数据内容与 0.1.0 一致。

### 主要修复与改进

- 顶层导出 `TimeStep` 和 `Dissipation`，可直接传给 `model.configure(...)`；两种对象同样提供 `.to_dict()`。
- 修复对象写法与字典写法生成不同配置哈希的问题，避免影响续跑与阶段复用判断。
- 为 `LBM` 和 `Result` 增加 `__repr__`，`print(model)` 可查看四步配置摘要及阻尼/扩散改动。
- 改进逐日运行进度行的输出格式。
- 增强 `__repr__` 对未校验配置或缺失输出元数据的容错。
- 同步更新用户手册与 API 文档。

安装与升级命令见[Windows 安装](getting-started/installation.md)；0.1.0 的功能与已知限制仍然适用。

## 0.1.0

`python_lbm` 0.1.0 是面向 Windows 的分发版本（支持 PyPI 在线安装和 Windows ZIP 本地安装），提供 T42L20 CLASSIC 干动力线性斜压模式的现代 Python/C++ 实现与可复现工作流。

### 配套气候数据

通过独立纯数据包 `python-lbm-data`（已列为 `python_lbm` 默认依赖，Windows ZIP 中亦内附 wheel 与 `data/` 副本）提供独立重建的 NCEP 1958–1997 月平均气候态、地面气压和 ETOPO5 地形，并提供 `python_lbm.data_dir()` / `python_lbm.data_file()` / `python_lbm.verify_data()`、`python -m python_lbm data ...` 以及 `LBM.basic_state(source="NCEP")` 自动定位支持；[配套数据与分发说明](getting-started/data-distribution.md)记录来源、引用与复建方法，[验证对照](science/bundled-data.md)提供输入、季节背景和 30 天响应的均方根误差。

### 主要特性

- **模式核心**：T42L20 CLASSIC 干动力积分；Python 参考后端与 C++17 原生加速核（`python_lbm._core`）；支持 `python`、`cpp`、`auto` 后端选择、线程控制、自适应/固定步长及常用物理参数配置。
- **基本态与强迫**：Gtool 基本态读取与生成、地形处理；经典强迫生成；三维定常强迫的 NetCDF/xarray ↔ 经典 GRD 转换与 `*.provenance.json` 来源留档（`sigma_forcing`）；气压层三维加热到模式 σ 层的显式转换（`pressure_heating`，仅气压层→T42 20 层 σ）。
- **科研 API**：`LBM` / `Result` 高层接口、试验配置、`prepare_basic → prepare_forcing → integrate → postprocess → run` 分步与一键执行；结果导出 GRD/NetCDF，`to_xarray()`。
- **试验记录**：自动记录输入文件的位置、参数和运行状态。已有结果不会被覆盖。中断后可用 `resume=True` 从已保存的进度继续计算。
- **诊断与输出**：结果 GRD/NetCDF、气压层输出（显式层表与边界/插值选项）、逐日 `dayNN.npz`、`steps.csv`、历史 Gtool 流与周期重启槽。
- **工具**：命令行入口包括 `python -m python_lbm STAGE CONFIG`、`python -m python_lbm sigma-forcing ...`、`python -m python_lbm.batch` 和 `python -m python_lbm.performance`。源码树中的 `python_lbm.verify` 用于历史基准校验。批处理的内存指标由 psutil 提供。
- 默认安装包含 xarray、psutil 和 Pint。

### 已知限制与边界

- 当前只覆盖 **T42L20 CLASSIC 干动力** 配置；湿动力、其他水平/垂直分辨率、非 CLASSIC 强迫布局作为积分核心、GPU 后端与严格线性模式不在 0.1.0 范围。
- 真实 ERA5 数据接口扩展暂缓。使用真实观测气压层加热数据时，需针对具体资料、样本期和时段单独验证其物理合理性。
- 原版 Fortran 的参数、程序与输出排版没有被逐一复刻：部分参数为固定默认/暂缓/未开放；原版可执行文件（`ncepsbs`、`mkfrcng`、`tintgr` 等）没有同名替代。操作步骤见[从原版 LBM 到 python-lbm](tutorials/from-zero-lbm.md)，字段对应关系见[原版字段映射](reference/original-workflow.md)，支持范围见[已知限制](science/known-limitations.md)。
- 预构建 wheel 为 Windows x86-64（CPython 3.9–3.12）；仅支持上述 Windows 环境，请使用匹配 Python 标签的 wheel。wheel 不包含测试、工具、示例配置或历史输入/输出数据。
- 安装后 `python -m python_lbm.verify` 无法运行（它依赖源码树上层的 `CHECKSUMS.md5` 与历史基准文件），仅用于开发验证。NetCDF 只作为 `python_lbm` 的读写和数据分析格式，并非原版 Fortran LBM 的原生格式。
- 需要具体历史参考/回归证据的场景请以仓库的验证记录为准；发布包本身不携带这些报告与大型数据。

### 升级与兼容性

- 0.1.0 为首个版本，暂无旧版本迁移要求。配置遵循 `schema_version`（当前为 1）；读取旧试验配置前请确认字段与当前 schema 兼容，输出路径需为新目录。
- 后续版本可能增加新的可选字段/入口；默认数值路径与历史兼容性会通过测试和发布说明明确区分。

完整使用说明从 [首页](index.md) 开始；问题排查与限制见 [已知限制](science/known-limitations.md) 与 [验证范围与证据](science/validation.md)。
