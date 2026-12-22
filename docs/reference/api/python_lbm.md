# `python_lbm` 顶层导出

`python_lbm` 包在 `__all__` 中公开下列名称，并通过 `__getattr__` 延迟导入对应对象。`import python_lbm` 后可直接使用这些名称。

```{eval-rst}
.. automodule:: python_lbm
   :no-members:
```

## 导出对象

| 名称 | 模块页 | 用途 |
| --- | --- | --- |
| `BasicCoordinates` | [基本态文件](basic-io.md) | 基本态坐标 |
| `BasicState` | [基本态文件](basic-io.md) | 基本态数据 |
| `BasicStateError` | [基本态文件](basic-io.md) | 基本态错误 |
| `Dissipation` | [`config.md`](config.md) | 耗散/阻尼/扩散配置对象（可直接传给 `configure`） |
| `TimeStep` | [`config.md`](config.md) | 积分步长配置对象（可直接传给 `configure`） |
| `convert_basic` | [基本态文件](basic-io.md) | 转换文件格式 |
| `data_dir` | [配套数据接口](data.md) | 返回配套 NCEP/ETOPO5 示例数据目录 |
| `data_file` | [配套数据接口](data.md) | 按文件名获取配套数据路径并可选校验 SHA-256 |
| `data_provenance` | [配套数据接口](data.md) | 读取配套数据的 `provenance.json` 元数据 |
| `inspect_basic` | [基本态文件](basic-io.md) | 查看变量和坐标 |
| `read_basic` | [基本态文件](basic-io.md) | 读取基本态 |
| `validate_basic` | [基本态文件](basic-io.md) | 检查基本态 |
| `verify_data` | [配套数据接口](data.md) | 校验全部配套示例数据文件大小与 SHA-256 |
| `write_basic_gtool` | [基本态文件](basic-io.md) | 写出Gtool3 |
| `write_basic_netcdf` | [基本态文件](basic-io.md) | 写出NetCDF |
| `LBM` | [`model.md`](model.md) | 构建并运行一个 T42L20 CLASSIC 试验 |
| `Result` | [`model.md`](model.md) | 试验 manifest 与结果文件访问 |
| `Experiment` | [`experiment.md`](experiment.md) | 已校验、已解析路径的试验映射 |
| `load_experiment` | [`experiment.md`](experiment.md) | 加载配置文件路径或 Python 字典 |
| `run_experiment` | [`experiment.md`](experiment.md) | 按阶段执行已加载或原始配置 |
| `load_batch` | [`batch.md`](batch.md) | 读取并校验批次规格 |
| `run_batch` | [`batch.md`](batch.md) | 并行运行批次并返回报告 |
| `prepare_heating` | [`era5.md`](era5.md) | 校验并重网格二维真实加热场 |
| `prepare_era5_basic` | [`era5.md`](era5.md) | 由 ERA5 平均场构建 python-lbm 基本态 |
| `write_pattern` | [`era5.md`](era5.md) | 写出 64×128 加热 pattern 及 provenance |
| `write_provenance` | [`era5.md`](era5.md) | 独占写出 provenance JSON |
| `regrid` | [`regrid.md`](regrid.md) | 旧调用名；与 `regrid_field` 指向同一函数 |
| `regrid_field` | [`regrid.md`](regrid.md) | 校验并双线性重网格到 T42 Gaussian 网格 |
| `GridError` | [`regrid.md`](regrid.md) | 网格、单位、覆盖范围或数据值错误 |
| `TARGET_LAT` | [`regrid.md`](regrid.md) | python-lbm T42 Gaussian 目标纬度数组 |
| `TARGET_LON` | [`regrid.md`](regrid.md) | python-lbm T42 目标经度数组 |

`python_lbm.__version__` 为当前包版本字符串。

## 自动摘要

```{eval-rst}
.. autosummary::
   :nosignatures:

   BasicCoordinates
   BasicState
   BasicStateError
   Dissipation
   TimeStep
   convert_basic
   data_dir
   data_file
   data_provenance
   inspect_basic
   read_basic
   validate_basic
   verify_data
   write_basic_gtool
   write_basic_netcdf
   LBM
   Result
   Experiment
   load_experiment
   run_experiment
   load_batch
   run_batch
   prepare_heating
   prepare_era5_basic
   write_pattern
   write_provenance
   regrid
   regrid_field
   GridError
   TARGET_LAT
   TARGET_LON
```

## 相关页面

- [API 总览](index.md)
- [受控对比试验：改变热源纬度](../../tutorials/first-experiment.md)
- [核心概念](../../user-guide/concepts.md)
- [实战示例集](../../examples/index.md)
- [配置与校验](config.md)
- [参数参考](../parameters.md)
