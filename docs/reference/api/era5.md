# 真实数据准备（`python_lbm.era5`）

`python_lbm.era5` 校验并重网格真实加热水平场，并由已平均的 ERA5 场构建 python-lbm 基本态。带坐标的 xarray `DataArray` 路径使用默认安装的 `xarray`；NumPy 路径不依赖 xarray。

```{eval-rst}
.. automodule:: python_lbm.era5
   :no-members:
```

## 公共函数

| 函数 | 说明 |
| --- | --- |
| `prepare_heating(source, *, name='real_heat', units=None, lat=None, lon=None, lat_dim=None, lon_dim=None, lat_units=None, lon_units=None, assume_target=False, metadata=None)` | 校验单位与坐标，把二维加热场重网格到 T42；返回 `(pattern, provenance)`，`pattern` 为 64×128 float64、K/day |
| `prepare_era5_basic(fields, *, levels, terrain, ps_source, smooth_degree=42, ozm=False, osw=False, metadata=None, field_units=None, terrain_units=None, gravity=9.80665)` | 由已平均的 ERA5 `DataArray` 构建 python-lbm 基本态；返回 `(basic_fields, provenance)` |
| `write_pattern(path, pattern, provenance)` | 独占写出 64×128 大端 float64 Gtool pattern 及 `<file>.provenance.json` |
| `write_provenance(path, provenance)` | 独占写出 provenance JSON |

`prepare_era5_basic` 的 `fields` 键包括 `u`、`v`、`t`、`z`、`q`、`slp` 和/或 `ps`；`ps_source` 必须为 `"z2ps"`、`"slp"` 或 `"direct"`，没有默认值。输入时间维度或额外维度会被拒绝；单位必须由 DataArray 或 `field_units`/`terrain_units` 显式提供。

```{eval-rst}
.. autofunction:: python_lbm.era5.prepare_heating
```

```{eval-rst}
.. autofunction:: python_lbm.era5.prepare_era5_basic
```

```{eval-rst}
.. autofunction:: python_lbm.era5.write_pattern
```

```{eval-rst}
.. autofunction:: python_lbm.era5.write_provenance
```

## 相关页面

- [强迫数据选择与准备](../../user-guide/forcing.md)
- [文件格式](../formats.md)
- [模型与结果](model.md)
- [重网格](regrid.md)
- [验证范围与证据](../../science/validation.md)
- [参数参考](../parameters.md)
