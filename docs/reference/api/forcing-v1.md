# 模式 σ 层强迫转换（`python_lbm.sigma_forcing`）

`python_lbm.sigma_forcing` 在 NetCDF、xarray Dataset、带坐标的 NumPy 映射与经典 GRD 之间转换三维定常强迫。必需场为 `v`、`d`、`t`、`p`，`q` 可选；单位必须声明，默认严格校验，只有 `unit_policy="convert"` 才做显式单位换算。

```{eval-rst}
.. automodule:: python_lbm.sigma_forcing
   :no-members:
```

## 规范字段与布局

| 字段 | 规范单位 | 形状（`v`/`d`/`t`/`q`；`p` 除外） |
| --- | --- | --- |
| `v` | `s-2` | `(20, 64, 128)` |
| `d` | `s-2` | `(20, 64, 128)` |
| `t` | `K s-1` | `(20, 64, 128)` |
| `p` | `s-1` | `(64, 128)` |
| `q` | `kg kg-1 s-1` | `(20, 64, 128)`，可选 |

`CANONICAL_UNITS` 保存规范单位，`FIELD_ORDER` 为 `('v', 'd', 't', 'p', 'q')`。`LAYOUTS` 定义 GRD 布局：`classic` 只含 `v/d/t/p`；`classic_q` 额外包含 `q`。`ForcingDataset` 的公开属性包括 `fields`、`units`、`coordinates`、`provenance`、`warnings`、`units_status`、`layout`、`case`、`case_count`、`sigma_convention`、`geometry_only`、`source_kind`。`ForcingCoordinates` 的字段为 `lat`、`lon`、`sigma`、`sigma_convention`、`lat_units`、`lon_units`、`sigma_units`。

## 公共对象

| 对象 | 说明 |
| --- | --- |
| `inspect_forcing(source, *, allow_geometry_only=False, **options)` | 返回可 JSON 序列化的诊断；允许未声明单位 |
| `validate_forcing(source, *, strict_units=True, raise_errors=True, **options)` | 只校验；`raise_errors=False` 时返回结构化错误报告 |
| `normalize_forcing(source, *, allow_geometry_only=False, **options)` | 规范化到显式声明的 T42 σ 层网格，返回 `ForcingDataset` |
| `convert_forcing(source, destination, *, output_format='grd', dry_run=False, overwrite=False, allow_geometry_only=False, **options)` | 校验、规范化并独占发布文件与 provenance |
| `read_forcing_grd(path, *, layout='classic', case=1, sidecar=None, verify_sidecar=True)` | 读取经典 GRD 为规范数据集视图 |
| `write_forcing_grd(dataset, path, *, layout='classic', create_sidecar=True, overwrite=False, command=None, case=None)` | 写出 GRD 与确定性 provenance 旁路文件 |
| `ForcingDataset` | 不可变规范强迫视图（`fields`、`units`、`coordinates`、`provenance` 等） |
| `ForcingCoordinates` | 规范坐标对象 |
| `ForcingError` | 带 `code`、`message`、`path`、`field`、`details`、`warnings` 的错误；`to_dict()` 返回可 JSON 序列化字典 |

`output_format` 支持 `grd`、`netcdf` 和 `nc`。`dry_run=True` 只校验和规范化，不写文件。`overwrite` 控制重复输出；默认独占写入。`ForcingError` 的 `code` 可用于 API 与 CLI 分支处理。

```{eval-rst}
.. autoclass:: python_lbm.sigma_forcing.ForcingError
   :members:
   :undoc-members:
   :show-inheritance:
```

```{eval-rst}
.. autoclass:: python_lbm.sigma_forcing.ForcingCoordinates
   :members:
   :undoc-members:
```

```{eval-rst}
.. autoclass:: python_lbm.sigma_forcing.ForcingDataset
   :members:
   :undoc-members:
```

```{eval-rst}
.. autofunction:: python_lbm.sigma_forcing.inspect_forcing
```

```{eval-rst}
.. autofunction:: python_lbm.sigma_forcing.validate_forcing
```

```{eval-rst}
.. autofunction:: python_lbm.sigma_forcing.normalize_forcing
```

```{eval-rst}
.. autofunction:: python_lbm.sigma_forcing.convert_forcing
```

```{eval-rst}
.. autofunction:: python_lbm.sigma_forcing.read_forcing_grd
```

```{eval-rst}
.. autofunction:: python_lbm.sigma_forcing.write_forcing_grd
```

## 相关页面

- [气压层加热转换](forcing-v2.md)
- [强迫转换命令行](forcing-cli.md)
- [σ 层多变量强迫（NetCDF）](../../tutorials/netcdf-forcing.md)
- [强迫数据选择与准备](../../user-guide/forcing.md)
- [文件格式](../formats.md)
- [参数参考](../parameters.md)
