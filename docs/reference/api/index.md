# API 参考

本页按常用程度和用途分组。日常写试验脚本只需要看第 1 组；各配置字段的取值范围和约束见[参数参考](../parameters.md)。

## 1. 核心试验接口（日常最常用）

| 模块 | 主要对象 | 适用场景 |
| --- | --- | --- |
| [`python_lbm`](python_lbm.md) | `LBM`、`Result`、`read_basic`、`convert_basic` 等 | 顶层公开导出总表（与 `__all__` 一致） |
| [`python_lbm.model`](model.md) | `LBM`、`Result` | 构建试验、运行模式、读取 NetCDF/xarray 结果 |
| [`python_lbm.basic_io`](basic-io.md) | `read_basic`、`inspect_basic`、`validate_basic`、`convert_basic`、`BasicState` | 检查、修改、保存和转换 T42L20 背景场 |

## 2. 强迫与输入数据转换

| 模块 | 主要对象 | 适用场景 |
| --- | --- | --- |
| [`python_lbm.pressure_heating`](forcing-v2.md) | `pressure_heating`、`convert_pressure_heating` | 气压层三维加热场插值到模式 σ 层 |
| [`python_lbm.sigma_forcing`](forcing-v1.md) | `inspect_forcing`、`validate_forcing`、`convert_forcing`、`ForcingDataset` | σ 层多变量强迫校验与 GRD/NetCDF 转换 |
| [`python_lbm.era5`](era5.md) | `prepare_heating`、`prepare_era5_basic`、`write_pattern` | ERA5 平均场与二维真实加热场预处理 |
| [`python_lbm.regrid`](regrid.md) | `regrid_field`、`TARGET_LAT`、`TARGET_LON`、`GridError` | 水平网格校验与双线性重网格到 T42 |
| [`python_lbm.data`](data.md) | `data_dir`、`data_file`、`verify_data`、`data_provenance` | 定位与校验随包自带的 NCEP/ETOPO5 数据 |

## 3. 配置、批处理与工作流

| 模块 | 主要对象 | 适用场景 |
| --- | --- | --- |
| [`python_lbm.experiment`](experiment.md) | `Experiment`、`load_experiment`、`run_experiment` | 加载、校验并执行 YAML/JSON 配置 |
| [`python_lbm.batch`](batch.md) | `load_batch`、`run_batch` | 多组试验隔离并行与批次报告 |
| [`python_lbm.config`](config.md) | `ConfigError`、`validate_config`、`TimeStep`、`Dissipation` | 配置校验错误与冻结配置值对象 |
| [`python_lbm.run`](run.md) | `run` | 底层积分入口 |
| [`python_lbm.workflow`](workflow.md) | `run_stage` | 分阶段执行与断点续跑管理 |
| [`python_lbm.calendar_policy`](calendar-policy.md) | `CalendarPolicy`、`CalendarState`、`policy_from_integration` | 原版 `NMCALN` / `PERPET` 日历策略 |

## 4. 输出导出与命令行

| 模块 | 主要对象 | 适用场景 |
| --- | --- | --- |
| [`python_lbm.pressure`](pressure.md) | `Pressure`、`export` | 气压层插值输出与 GRD 导出 |
| [`python_lbm.netcdf`](netcdf.md) | `export` | 逐日结果导出为 NetCDF |
| [`python_lbm.external`](external.md) | `export` | 外部 Gtool 历史流导出为 GRD |
| [`python_lbm.forcing_cli`](forcing-cli.md) | `main` | `python -m python_lbm sigma-forcing` 命令行 |

> **稳定性说明**：`python_lbm._*`、`forcing_conversion`、`planning`、`manifest`、`history`、`gtool`、`io`、`vertical`、`make_basic`、`make_forcing`、`validate_run`、`basic_selection` 属于内部实现，未来可能调整签名，不作为稳定公开 API。

## 相关页面

- [参数参考](../parameters.md) · [文件格式](../formats.md) · [命令行参考](../cli.md) · [原版脚本字段映射](../original-workflow.md)

```{toctree}
:maxdepth: 1
:hidden:

python_lbm
model
basic-io
forcing-v2
forcing-v1
era5
regrid
data
experiment
batch
config
run
workflow
calendar-policy
pressure
netcdf
external
forcing-cli
```
