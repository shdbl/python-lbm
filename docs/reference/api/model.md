# 核心试验接口（`python_lbm.model`）

`python_lbm.model` 提供高层入口 `LBM` 与结果对象 `Result`。参数说明、返回值和示例直接从源码 docstring 生成。

## `LBM` 方法一览（按四步流程分组）

| 阶段 | 方法 | 说明 |
| --- | --- | --- |
| 初始化与配置 | `LBM(resolution='T42L20', workdir='lbm-experiment')` | 创建试验对象（默认 `days=30`、`intcal=120` 自适应调步、`opl=True`、`netcdf=True`） |
| 初始化与配置 | `from_config(source, *, base_dir=None)` | 从 YAML/JSON 文件或字典加载试验 |
| 初始化与配置 | `to_config()` | 返回已校验配置字典副本 |
| 初始化与配置 | `save_config(path)` | 保存为 YAML 或 JSON（不覆盖已有文件） |
| ① 生成背景态 | `basic_state(*, file=None, source=None, months=None, **settings)` | 指定已有背景文件，或用 NCEP/ERA40 生成背景态 |
| ② 生成强迫 | `heating(*, lon=None, lat=None, radius=None, amplitude=None, sigma_peak=0.5, vdil=17, data=None, vertical=None, **settings)` | 设置理想局地加热/冷却，或传入三维气压层加热场 |
| ② 生成强迫 | `real_heating(source, *, units=None, ...)` | 使用二维 K/day 加热场配置强迫 |
| ② 生成强迫 | `forcing(*, file=None, source=None, enabled=True, case=1, **settings)` | 使用已有 GRD、转换 σ 层 NetCDF 或使用原版经典参数 |
| ③ 运行模式 | `configure(**integration_settings)` | 修改积分时长、步长、阻尼、初值、后端/线程等 |
| ③ 运行模式 | `run(*, days=None, dt_minutes=None, resume=False)` | 一键执行 `basic → forcing → integrate → postprocess` |
| ④ 后处理 | `output(**settings)` | 设置输出气压层、σ 层、NetCDF 或多组输出 |
| 检查与分步 | `inspect(stage='run')` | 查看有效配置与计划路径（不积分） |
| 检查与分步 | `validate(stage='run')` | 校验输入依赖与输出路径冲突 |
| 检查与分步 | `status()` | 查看各阶段状态与已完成天数 |
| 检查与分步 | `prepare_basic(*, resume=False)` | 仅执行背景态准备 |
| 检查与分步 | `prepare_forcing(*, resume=False)` | 仅执行强迫准备 |
| 检查与分步 | `integrate(*, days=None, dt_minutes=None, resume=False)` | 仅执行积分阶段 |
| 检查与分步 | `postprocess(*, resume=False)` | 仅执行后处理阶段 |

## `Result` 方法一览

| 方法 / 属性 | 说明 |
| --- | --- |
| `open(source)` | 从试验目录、积分目录或成功 manifest 重新打开结果 |
| `config` | 规范化配置字典副本 |
| `manifest` | 运行记录字典副本 |
| `to_xarray(*, name=None, **options)` | 载入完整内存 `xarray.Dataset` 并自动关闭文件 |
| `open_xarray(*, name=None, **options)` | 按需打开 NetCDF（推荐配合 `with` 使用） |
| `to_netcdf(path=None, *, name=None)` | 返回 NetCDF 路径；传入 `path` 时复制到新位置（不覆盖） |
| `paths(kind=None)` | 返回产物路径元组 |
| `heating_report()` | 校验强迫文件并返回 K/day 峰值位置报告 |

## 详细接口文档

```{eval-rst}
.. autoclass:: python_lbm.model.LBM
   :members:
   :show-inheritance:
```

```{eval-rst}
.. autoclass:: python_lbm.model.Result
   :members:
   :show-inheritance:
```

## 相关页面

- [准备与修改背景态](../../examples/background.md) · [理想热源强迫](../../examples/forcing.md) · [积分设置与运行](../../examples/run.md) · [结果分析与输出](../../examples/results.md)
- [参数参考](../parameters.md)
- [试验与工作流](experiment.md)
- [配置对象](config.md)
