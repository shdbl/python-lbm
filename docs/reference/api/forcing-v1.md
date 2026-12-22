# 模式 σ 层强迫转换（`python_lbm.sigma_forcing`）

`python_lbm.sigma_forcing` 在 NetCDF、`xarray.Dataset`、带坐标的 NumPy 映射与经典 GRD 之间转换三维定常强迫。日常试验直接用 `model.forcing(source=...)` 即可；本页函数用于单独检查输入或提前生成 `.grd` 文件。

参数说明、返回值和示例直接从源码 docstring 生成。

## 规范字段与布局

| 字段 | 规范单位 | 形状 | 物理量 |
| --- | --- | --- | --- |
| `v` | `s-2` | `(20, 64, 128)` | 涡度倾向 |
| `d` | `s-2` | `(20, 64, 128)` | 散度倾向 |
| `t` | `K s-1` | `(20, 64, 128)` | 温度倾向 |
| `p` | `s-1` | `(64, 128)` | 对数地面气压倾向 |
| `q` | `kg kg-1 s-1` | `(20, 64, 128)` | 比湿倾向（仅 `classic_q` 布局） |

`CANONICAL_UNITS` 保存规范单位，`FIELD_ORDER` 为 `('v', 'd', 't', 'p', 'q')`，`LAYOUTS` 定义 `classic` 与 `classic_q` 两种布局。

## 核心函数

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

## 数据对象与异常

```{eval-rst}
.. autoclass:: python_lbm.sigma_forcing.ForcingDataset
   :members:
```

```{eval-rst}
.. autoclass:: python_lbm.sigma_forcing.ForcingCoordinates
   :members:
```

```{eval-rst}
.. autoclass:: python_lbm.sigma_forcing.ForcingError
   :members:
   :undoc-members:
   :show-inheritance:
```

## 相关页面

- [气压层加热转换](forcing-v2.md) · [强迫转换命令行](forcing-cli.md)
- [σ 层多变量强迫（NetCDF）](../../tutorials/netcdf-forcing.md) · [强迫数据选择与准备](../../user-guide/forcing.md)
- [文件格式](../formats.md) · [参数参考](../parameters.md)
