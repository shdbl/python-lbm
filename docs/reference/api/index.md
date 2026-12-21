# API Reference

`python_lbm` 的公开 Python API。模块页由 Sphinx autodoc 从源码 docstring 生成；函数、类和参数的权威定义以当前源码为准。顶层导出与 `python_lbm.__all__` 一致，见 [`python_lbm` 顶层导出](python_lbm.md)。

## 模块总览

| 模块 | 职责 | 关键对象 |
| --- | --- | --- |
| [`python_lbm`](python_lbm.md) | 顶层公开导出（延迟导入） | `LBM`、`Result`、`Experiment`、`load_experiment`、`run_experiment`、`data_dir`、`data_file`、`data_provenance`、`verify_data`、`load_batch`、`run_batch`、`prepare_heating`、`prepare_era5_basic`、`write_pattern`、`write_provenance`、`regrid`、`regrid_field`、`GridError`、`TARGET_LAT`、`TARGET_LON` 等，完整列表见顶层导出 |
| [`python_lbm.basic_io`](basic-io.md) | 基本态检查、读取与转换 | `BasicCoordinates`、`BasicState`、`BasicStateError`、`convert_basic`、`inspect_basic`、`read_basic`、`validate_basic`、`write_basic_gtool`、`write_basic_netcdf` |
| [`python_lbm.data`](data.md) | 配套示例数据定位与校验 | `DATA_FILES`、`data_dir`、`data_file`、`data_provenance`、`verify_data` |
| [`python_lbm.model`](model.md) | 高层试验构建、执行入口与结果对象 | `LBM`、`Result` |
| [`python_lbm.experiment`](experiment.md) | 加载、校验并执行配置文件或 Python 字典 | `Experiment`、`load_experiment`、`run_experiment`、`read_config` |
| [`python_lbm.config`](config.md) | 配置校验、配置错误与数值配置值对象 | `ConfigError`、`validate_config`、`TimeStep`、`Dissipation` |
| [`python_lbm.run`](run.md) | 底层积分入口 | `run` |
| [`python_lbm.workflow`](workflow.md) | 分步运行、保护已有结果、查看运行记录和续跑 | `run_stage` |
| [`python_lbm.sigma_forcing`](forcing-v1.md) | 三维定常强迫输入检查、标准化与 GRD/NetCDF 转换 | `inspect_forcing`、`validate_forcing`、`convert_forcing`、`ForcingDataset`、`ForcingError` |
| [`python_lbm.pressure_heating`](forcing-v2.md) | 气压层三维加热场到 CLASSIC SIG20 的转换 | `pressure_heating`、`convert_pressure_heating` |
| [`python_lbm.forcing_cli`](forcing-cli.md) | `python -m python_lbm sigma-forcing` 命令行入口 | `main` |
| [`python_lbm.calendar_policy`](calendar-policy.md) | 原版 NMCALN / NMTIME.PERPET 日历策略与状态 | `policy_from_integration`、`CalendarPolicy`、`CalendarState` |
| [`python_lbm.batch`](batch.md) | 多试验隔离并行与批次报告 | `load_batch`、`run_batch` |
| [`python_lbm.era5`](era5.md) | ERA5 基本态与真实加热水平场的准备、写出 | `prepare_heating`、`prepare_era5_basic`、`write_pattern`、`write_provenance` |
| [`python_lbm.regrid`](regrid.md) | 水平网格校验与双线性重网格到 T42 | `regrid`、`regrid_field`、`GridError`、`TARGET_LAT`、`TARGET_LON` 等，完整列表见顶层导出 |
| [`python_lbm.pressure`](pressure.md) | 气压层输出转换与 GRD 导出 | `Pressure`、`export` |
| [`python_lbm.external`](external.md) | 外部 Gtool 历史流导出为 GRD | `export` |
| [`python_lbm.netcdf`](netcdf.md) | 逐日结果导出为 NetCDF | `export` |

## 常用公共对象

- 高层试验：{py:class}`~python_lbm.model.LBM`、{py:class}`~python_lbm.model.Result`、{py:class}`~python_lbm.experiment.Experiment`、{py:func}`~python_lbm.experiment.load_experiment`、{py:func}`~python_lbm.experiment.run_experiment`
- 配置与工作流：{py:class}`~python_lbm.config.ConfigError`、{py:func}`~python_lbm.config.validate_config`、{py:func}`~python_lbm.run.run`、{py:func}`~python_lbm.workflow.run_stage`
- 强迫与日历：{py:func}`~python_lbm.sigma_forcing.convert_forcing`、{py:func}`~python_lbm.pressure_heating.pressure_heating`、{py:func}`~python_lbm.pressure_heating.convert_pressure_heating`、{py:func}`~python_lbm.calendar_policy.policy_from_integration`、{py:class}`~python_lbm.calendar_policy.CalendarPolicy`、{py:class}`~python_lbm.calendar_policy.CalendarState`
- 数据、批处理与输出：{py:func}`~python_lbm.batch.load_batch`、{py:func}`~python_lbm.batch.run_batch`、{py:func}`~python_lbm.era5.prepare_heating`、{py:func}`~python_lbm.era5.prepare_era5_basic`、{py:func}`~python_lbm.regrid_field`、{py:class}`~python_lbm.GridError`、{py:data}`~python_lbm.TARGET_LAT`、{py:data}`~python_lbm.TARGET_LON`、{py:class}`~python_lbm.pressure.Pressure`、{py:func}`~python_lbm.pressure.export`、{py:func}`~python_lbm.external.export`、{py:func}`~python_lbm.netcdf.export`

## 入口选择

- 配置试验、分步执行或一键运行：`LBM`（[`model.md`](model.md)）。
- 加载已有配置文件或 Python 字典：`load_experiment` / `run_experiment`（[`experiment.md`](experiment.md)）。
- 命令行：`python -m python_lbm STAGE CONFIG [--resume]` 与 `python -m python_lbm sigma-forcing ...`，见 [CLI 参考](../cli.md)。
- 三维定常强迫转换：`python_lbm.sigma_forcing`（[模式层强迫](forcing-v1.md)）；气压层加热转换：`python_lbm.pressure_heating`（[气压层加热](forcing-v2.md)）。
- 批处理：`load_batch` / `run_batch`（[`batch.md`](batch.md)）。

以下模块属于内部实现，不作为稳定公开 API 文档化：`python_lbm._*`、`python_lbm.basic_selection`、`python_lbm.forcing_conversion`、`python_lbm.planning`、`python_lbm.manifest`、`python_lbm.history`、`python_lbm.gtool`、`python_lbm.io`、`python_lbm.vertical`、`python_lbm.make_basic`、`python_lbm.make_forcing`、`python_lbm.validate_run`。其中 `python_lbm.forcing_conversion` 是 `LBM.forcing(source=...)`、`LBM.heating(data=...)` 与配置校验使用的内部转换配置层；其公开入口见 [`model.md`](model.md) 与 [`config.md`](config.md)。个别教程中为方便构造理想场或底层校验直接引用了 `python_lbm.vertical.SIG`、`python_lbm.make_basic.save` 或 `python_lbm.io.forcing`，属于内部实现路径，未来维护时可能调整签名或位置。

## 相关页面

- 快速上手：[Windows 安装](../../getting-started/installation.md)、[第一次运行：画出一张温度响应图](../../getting-started/first-map.md)、[快速开始：一天的冬季加热试验](../../getting-started/quickstart.md)、[从原版 LBM 到 python-lbm](../../tutorials/from-zero-lbm.md)、[配套数据与分发说明](../../getting-started/data-distribution.md)、[目录结构与结果文件](../../getting-started/project-structure.md)
- 实战示例集：[实战示例集](../../examples/index.md)
- 专题使用指南：[核心概念：基本态、强迫与响应](../../user-guide/concepts.md)、[强迫数据选择与准备](../../user-guide/forcing.md)、[气压层三维加热数据](../../tutorials/pressure-heating.md)、[σ 层多变量强迫（NetCDF）](../../tutorials/netcdf-forcing.md)、[受控对比试验：改变热源纬度](../../tutorials/first-experiment.md)、[积分时长、步长与日历](../../user-guide/calendar-and-time.md)、[输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)、[计算后端与 C++ 多线程](../../how-to/use-cpp-backend.md)、[YAML 配置与多任务批处理](../../how-to/run-t42l20.md)
- 科学原理与验证：[方程与数值离散](../../science/equations.md)、[原版 Fortran 映射](../../science/fortran-map.md)、[验证范围与证据](../../science/validation.md)、[对原版算法的复现程度](../../science/reproduction-accuracy.md)、[自制数据与原版 LBM 的对比](../../science/bundled-data.md)、[已知限制](../../science/known-limitations.md)
- 技术参考与项目信息：[参数参考](../parameters.md)、[文件格式](../formats.md)、[命令行参考](../cli.md)、[原版脚本字段映射](../original-workflow.md)、[原版运行脚本与 SETPAR 全文](../../tutorials/original-workflow-source.md)、[术语表](../../glossary.md)、[发布说明](../../release-notes.md)、[开发指南](../../contributing/development.md)

```{toctree}
:maxdepth: 1
:hidden:

python_lbm
model
basic-io
data
experiment
config
run
workflow
forcing-v1
forcing-v2
forcing-cli
calendar-policy
batch
era5
regrid
pressure
external
netcdf
```
