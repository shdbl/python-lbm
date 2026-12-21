# 气压层输出（`python_lbm.pressure`）

`python_lbm.pressure` 实现 `gt2gr`/`spintp` 气压层转换、旁路元数据和 GRD 导出。高层试验通过 `LBM.output(...)` 配置这些选项；本模块的 `export` 面向直接调用。

```{eval-rst}
.. automodule:: python_lbm.pressure
   :no-members:
```

## 公共对象

| 对象 | 说明 |
| --- | --- |
| `Pressure(ps, levels=LEVELS, interpolation='spline', boundary='gt2gr', bcrit=-1.0)` | 气压层转换器；`convert(data)` 返回转换后的场 |
| `export(folder, days=30, *, opl=True, fact=None, filename='result.grd', pressure_levels_hpa=None, pressure_interpolation=None, pressure_boundary=None, pressure_bcrit=None, pressure_coordinate_name=None)` | 从逐日输出写出气压层 GRD，并按需写旁路元数据 |
| `metadata_required(pressure_levels_hpa=None, pressure_boundary='gt2gr', pressure_coordinate_name=None, pressure_interpolation='spline')` | 判断 GRD 是否需要旁路元数据 |
| `normalize_coordinate_name(value)` | 校验可选的 HPLEV 风格坐标标签（去除首尾空白后 1–16 个可打印 ASCII） |

`pressure_levels_hpa` 按 hPa 严格递减、最多 100 层，且要求 `opl=True`。`pressure_interpolation` 为 `linear` 或 `spline`；`pressure_boundary` 为 `gt2gr`（默认）或 `spintp`；`pressure_bcrit` 只与 `spintp` 同用。`pressure_coordinate_name` 只写入旁路 JSON 与 NetCDF 全局属性，不改 `lev` 维度名。

```{eval-rst}
.. autoclass:: python_lbm.pressure.Pressure
   :members:
   :undoc-members:
   :show-inheritance:
```

```{eval-rst}
.. autofunction:: python_lbm.pressure.export
```

```{eval-rst}
.. autofunction:: python_lbm.pressure.metadata_required
```

```{eval-rst}
.. autofunction:: python_lbm.pressure.normalize_coordinate_name
```

## 相关页面

- [模型与结果](model.md)
- [外部历史导出](external.md)
- [NetCDF 导出](netcdf.md)
- [文件格式](../formats.md)
- [参数参考](../parameters.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
