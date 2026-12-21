# NetCDF 导出（`python_lbm.netcdf`）

`python_lbm.netcdf` 把逐日状态与时间坐标导出为自包含 NetCDF。高层试验通常通过 `LBM.output(netcdf=True, nc_name='prediction.nc')` 触发；本模块的 `export` 用于直接调用。

```{eval-rst}
.. automodule:: python_lbm.netcdf
   :no-members:
```

## 公共函数

| 函数 | 说明 |
| --- | --- |
| `export(folder, days=30, *, opl=True, fact=None, filename='result.grd', nc_name='prediction.nc', pressure_levels_hpa=None, pressure_interpolation=None, pressure_boundary=None, pressure_bcrit=None, pressure_coordinate_name=None, calendar=None, perpet=None)` | 从逐日结果导出 NetCDF；压力层选项与 `pressure` 模块共用 |

默认使用 20 个标准气压层、`spline` 插值和 `gt2gr` 边界；自定义气压层、插值、边界或坐标名时，NetCDF 使用实际层坐标并核对旁路元数据。启用原版日历策略（`calendar`/`perpet`）时，当前实现拒绝 NetCDF 后处理。

```{eval-rst}
.. autofunction:: python_lbm.netcdf.export
```

## 相关页面

- [气压层输出](pressure.md)
- [外部历史导出](external.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
- [文件格式](../formats.md)
- [参数参考](../parameters.md)
- [模型与结果](model.md)
