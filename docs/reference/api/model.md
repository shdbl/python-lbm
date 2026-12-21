# 模型与结果（`python_lbm.model`）

`python_lbm.model` 提供高层入口 `LBM` 与结果对象 `Result`。`LBM` 保存完整试验配置，执行时委托 `run_experiment`；`Result` 包装运行记录和输出文件。

```{eval-rst}
.. automodule:: python_lbm.model
   :no-members:
```

## 公共对象

| 对象 | 说明 |
| --- | --- |
| `LBM` | 构建 T42L20 CLASSIC 试验、设置配置、准备阶段并运行 |
| `Result` | 保存运行记录，枚举或导出产物，读取 NetCDF/xarray，生成加热报告 |

### `LBM` 方法概览

| 方法 | 作用 |
| --- | --- |
| `LBM(resolution='T42L20', workdir='lbm-experiment')` | 创建默认试验配置（积分设置沿用 YAML/底层默认：`days=30`、`fast=False`、`time_step` 为 40 分钟与 `intcal=120`；后处理 `opl=True`、`netcdf=True`） |
| `from_config(source, *, base_dir=None)` | 从配置文件路径或 Python 字典加载试验 |
| `to_config()` | 返回独立的已校验配置映射 |
| `inspect(stage="run")` | 查看试验计划，包括天数、步长和计算方式 |
| `validate(stage="run")` | 检查输入依赖与输出路径冲突，不执行积分 |
| `status()` | 查看各步骤状态和已完成的天数 |
| `save_config(path)` | 独占写出试验配置文件 |
| `basic_state(file=..., source=..., months=..., **settings)` | 设置外部基本态文件，或配置 NCEP/ERA40 基本态生成 |
| `forcing(file=..., source=..., enabled=True, case=1, **settings)` | 设置外部强迫文件、转换输入或经典强迫生成字段 |
| `heating(*, lon=None, lat=None, radius=None, amplitude=None, sigma_peak=0.5, vdil=17, data=None, vertical=None, **settings)` | 配置水平呈椭圆、垂直呈高斯分布的加热，或用 `data` + `vertical="pressure"` 配置气压层加热 |
| `real_heating(source, *, units=None, lat=None, lon=None, lat_units=None, lon_units=None, lat_dim=None, lon_dim=None, assume_target=False, metadata=None, variable=None, **settings)` | 用二维 K/day 加热场配置 `khpr=5` 强迫，仅文件路径输入可用 `variable` 选变量 |
| `output(**settings)` | 设置完整 `postprocess` 字段 |
| `configure(**integration_settings)` | 设置完整 `integrate` 字段 |
| `prepare_basic(*, resume=False)` | 读取或生成基本态并返回路径 |
| `prepare_forcing(*, resume=False)` | 准备强迫并返回路径；无强迫配置时返回 `None` |
| `integrate(*, days=None, dt_minutes=None, resume=False)` | 仅执行积分阶段 |
| `postprocess(*, resume=False)` | 仅执行后处理阶段 |
| `run(*, days=None, dt_minutes=None, resume=False)` | 执行 `basic → forcing → integrate → postprocess` 完整流程 |

`heating(data=..., vertical="pressure")` 的默认 `unit_policy="convert"`、`regrid=True`。`terrain` 可省略；不传 `surface_pressure` 时使用试验背景态的 GAPS。`time_step`、`dissipation`、`constants`、`calendar`、`perpet` 等高级字段通过 `configure()` 或 `from_config()` 设置。`days` 与已有 `end_date` 冲突时，`integrate()`/`run()` 报错。

### `Result` 方法概览

| 方法/属性 | 作用 |
| --- | --- |
| `open(source)` | 用 `Result.open` 从试验目录、积分目录或成功运行记录重新打开结果 |
| `config` | 获取配置副本 |
| `manifest` | 获取运行记录副本 |
| `open_xarray(*, name=None, **options)` | 用 `with` 按需读取 NetCDF，退出时关闭 |
| `paths(kind=None)` | 返回指定 `kind` 的产物 `Path` 元组；`kind=None` 返回全部 |
| `to_netcdf(path=None, *, name=None)` | 返回生成的 NetCDF；传 `path` 时独占复制 |
| `to_xarray(*, name=None, **options)` | 读取并关闭 NetCDF，返回已载入的 xarray Dataset |
| `heating_report()` | 校验并读取强迫文件，返回加热场峰值、位置与 `scaled_peak` 等 K/day 报告 |

```{eval-rst}
.. autoclass:: python_lbm.model.LBM
   :members:
   :exclude-members: basic_state, heating, forcing, real_heating, configure, output, prepare_basic, prepare_forcing, integrate, postprocess, run
   :undoc-members:
   :show-inheritance:
```

## 设置试验参数

下面的方法可直接在 Python 代码中调用。每个方法的签名列出显式参数；完整原版字段和高级设置可通过相应的参数表查看。

```{eval-rst}
.. automethod:: python_lbm.model.LBM.basic_state

   设置背景态来源，返回当前 LBM 对象。调用后使用 :meth:`~python_lbm.model.LBM.prepare_basic` 生成背景文件，或者使用 :meth:`~python_lbm.model.LBM.run` 执行完整试验。

   :param file: 已有背景态 Gtool 或 NetCDF 文件路径，使用此参数时无需再选择气候资料。
   :param source: 气候资料类型，取 ``"NCEP"`` 或 ``"ERA40"``。
   :param months: 按日历顺序排列的连续月份，例如 ``(12, 1, 2)``。
   :param settings: 背景生成字段。NCEP 默认会自动使用配套 ``python-lbm-data`` 中的 ``ncep.clim.y58-97.t42.grd`` 与 ``grz.t42``（当 ``ousez=False`` 时自动使用 ``ncep.clim.y58-97.ps.t42.grd``）；也可显式传入自定义的 ``cncep``、``calt``、``cncep2`` 路径（例如替换成原版数据）。ERA40 必须显式提供 ``cecm`` 和 ``calt``。用 ``zonal_mean=True`` 生成纬向平均背景。
   :return: 当前 LBM 对象。

   其余选项（``kmo``、``navg``、``ozm``、``onh``、``osh``、``smooth_degree``、``cbs0`` 等）见 :ref:`背景态参数表 <basic-parameters>`。
   ``months`` 与 ``kmo/navg`` 二选一，``zonal_mean`` 与 ``ozm`` 二选一。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.heating

   设置理想局地加热或气压层加热。理想加热需要指定位置、范围和强度。

   :param lon: 热源中心经度，°E。
   :param lat: 热源中心纬度，°N。
   :param radius: 经纬向半宽（度）；标量表示两个方向相同，也可传 ``(经度方向半宽, 纬度方向半宽)``。
   :param amplitude: 加热峰值幅度，K/day；负值代表冷却。
   :param sigma_peak: 高斯垂直廓线中心，默认 0.5；越小位置越高。
   :param vdil: 高斯垂直宽度系数，默认 17；增大使廓线变窄。
   :param data: 自备三维气压层加热资料，使用时令 ``vertical="pressure"``，并提供压力、经纬度坐标和单位。
   :param vertical: 使用 ``data`` 时必须为 ``"pressure"``；理想热源时省略。
   :param settings: 理想强迫的额外参数或气压层转换选项。气压层输入默认重网格、转换单位，可指定 ``surface_pressure``、``terrain`` 等；详见 :ref:`强迫参数表 <forcing-parameters>` 和 :doc:`气压层加热转换 <../api/forcing-v2>`。
   :return: 当前 LBM 对象。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.forcing

   设置已有强迫、生成新强迫或转换模式 σ 层数据。

   :param file: 已有强迫 GRD 文件路径。
   :param source: 待转换的 σ 层强迫文件或数据对象。
   :param enabled: 是否开启定常强迫，默认 True；False 用于无强迫试验。
   :param case: GRD 中的个例编号，从 1 开始。
   :param settings: 理想强迫字段（如 ``khpr``、``kvpr``、``vamp``、``otmp``）或 σ 层转换选项。见 :ref:`强迫参数表 <forcing-parameters>`。
   :return: 当前 LBM 对象。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.real_heating

   使用自备二维水平加热率数据配置强迫。

   :param source: 二维 NumPy 数组、xarray.DataArray 或 NetCDF 文件路径。
   :param units: 加热率单位，应为 K/day；可从带单位的数据读取。
   :param lat: 输入纬度坐标。
   :param lon: 输入经度坐标。
   :param lat_units: 纬度单位。
   :param lon_units: 经度单位。
   :param lat_dim: 纬度维名。
   :param lon_dim: 经度维名。
   :param assume_target: 确认无坐标的数组已经位于模式 T42 网格时设为 True。
   :param metadata: 数据来源等记录。
   :param variable: NetCDF 变量名；仅文件路径输入时使用。
   :param settings: 垂直形状等生成字段，例如 ``kvpr=2``、``vcnt=0.5``、``vdil=17``，见 :ref:`强迫参数表 <forcing-parameters>`。
   :return: 当前 LBM 对象。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.configure

   :param integration_settings: 积分字段，例如 ``days`` （天）、``time_step`` （步长设置）、``dissipation`` （阻尼）、``threads`` （线程数）、``scale`` （强迫倍率）。所有字段、默认值、单位和约束见 :ref:`积分参数表 <integration-parameters>`。
   :return: 当前 LBM 对象。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.output

   :param settings: 输出字段，例如 ``opl=True`` 输出气压层，``opl=False`` 输出 σ 层，``pressure_levels_hpa`` 选择气压，``netcdf`` 控制 NetCDF 输出，``groups`` 支持多个输出组。所有字段见 :ref:`输出参数表 <output-parameters>`。
   :return: 当前 LBM 对象。
```

## 执行试验

```{eval-rst}
.. automethod:: python_lbm.model.LBM.prepare_basic

   准备背景态文件。已有背景文件时返回其路径；使用气候资料配置时会先生成文件。

   :param resume: 默认 False，设 True 可复用通过校验的已有生成结果。
   :return: 背景态文件路径。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.prepare_forcing

   根据已有强迫、理想形状或输入数据准备强迫文件。

   :param resume: 默认 False，设 True 可复用通过校验的已有生成结果。
   :return: 强迫文件路径；关闭强迫时为 None。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.integrate

   执行积分阶段。对于需要生成的背景或强迫，先调用相应的准备方法。

   :param days: 积分时长（天），省略时采用已有配置。
   :param dt_minutes: 固定时间步长（分钟），省略时采用已有配置。
   :param resume: 默认 False，设 True 从原有积分目录继续，详见 :doc:`../../user-guide/history-and-output`。

   积分参数详见 :ref:`integration-parameters`。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.postprocess

   将已有积分输出转换成选定的气压层或 σ 层结果，按配置生成 NetCDF。

   :param resume: 默认 False，设 True 可复用通过校验的已有结果。

   输出选项见 :ref:`output-parameters`。
```

```{eval-rst}
.. automethod:: python_lbm.model.LBM.run

   依次准备背景、生成强迫、积分、后处理。

   :param days: 积分时长（天），可选；省略时采用当前设置。
   :param dt_minutes: 固定时间步长（分钟），可选；省略时采用当前设置。
   :param resume: 默认 False，设 True 继续同一个工作目录下的试验。
   :return: :class:`python_lbm.model.Result`，可用其方法读取 NetCDF 或 xarray 数据。

   已设定 ``end_date`` 时，不能同时指定 ``days``。
```

```{eval-rst}
.. autoclass:: python_lbm.model.Result
   :members:
   :undoc-members:
   :show-inheritance:
```

## 相关页面

- [受控对比试验：改变热源纬度](../../tutorials/first-experiment.md)
- [气压层三维加热数据](../../tutorials/pressure-heating.md)
- [YAML 配置与多任务批处理](../../how-to/run-t42l20.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
- [试验与工作流](experiment.md)
- [配置对象](config.md)
- [底层积分入口](run.md)
