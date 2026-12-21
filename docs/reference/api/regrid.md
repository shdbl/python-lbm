# 水平重网格（`python_lbm.regrid`）

`python_lbm.regrid` 校验输入网格、单位和覆盖范围，并把水平场双线性重网格到 python-lbm T42 Gaussian 网格（64×128）。新代码使用 `python_lbm.regrid_field`；旧的 `python_lbm.regrid` 调用名保留。

```{eval-rst}
.. automodule:: python_lbm.regrid
   :no-members:
```

## 公共对象

| 对象 | 说明 |
| --- | --- |
| `regrid_field(source, *, name=None, lat=None, lon=None, lat_dim=None, lon_dim=None, lat_units=None, lon_units=None, units=None, expected_units=None, assume_target=False, metadata=None)` | 校验并重网格到 T42；返回 `(values_float64, provenance)` |
| `regrid` | `regrid_field` 的历史别名 |
| `GridError` | 坐标、单位、覆盖范围、维度或非有限数据错误 |
| `TARGET_LAT` | 目标 Gaussian 纬度数组（64 点） |
| `TARGET_LON` | 目标经度数组（128 点） |

输入可为 xarray `DataArray` 或 NumPy 数组。NumPy 输入需显式提供 `lat`、`lon` 及单位；`assume_target=True` 只用于最后两个轴已为 64×128 T42 网格的数组。前置维度保留，返回 float64 数值与 provenance 映射；数据单位只记录，不推断或换算。

```{eval-rst}
.. autofunction:: python_lbm.regrid_field
```

```{eval-rst}
.. autoclass:: python_lbm.GridError
   :no-members:
   :show-inheritance:
```

```{eval-rst}
.. py:data:: python_lbm.TARGET_LAT

   python-lbm T42 Gaussian 目标纬度，形状 ``(64,)``，float64，单位 degrees_north。
```

```{eval-rst}
.. py:data:: python_lbm.TARGET_LON

   python-lbm T42 目标经度，形状 ``(128,)``，float64，范围 0 到 357.1875 degrees_east。
```

## 相关页面

- [真实数据准备](era5.md)
- [强迫数据选择与准备](../../user-guide/forcing.md)
- [文件格式](../formats.md)
- [模型与结果](model.md)
- [参数参考](../parameters.md)
