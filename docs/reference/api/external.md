# 外部历史流导出（`python_lbm.external`）

`python_lbm.external` 把独立提供的 Gtool 历史流按 `gt2gr` 语义导出为 GRD 和旁路元数据；外部源显式使用 `basic_state`，本试验生成的 Gtool 历史优先使用实际积分快照。

```{eval-rst}
.. automodule:: python_lbm.external
   :no-members:
```

## 公共函数

| 函数 | 说明 |
| --- | --- |
| `export(folder, sources, *, opl=True, fact=None, filename='result.grd', basic_state=None, pressure_levels_hpa=None, pressure_interpolation=None, pressure_boundary=None, pressure_bcrit=None, pressure_coordinate_name=None, calendar=None, perpet=None, prefer_snapshot=False)` | 从外部 Gtool 历史源写出 GRD；`prefer_snapshot=True` 时优先使用 `folder/basic_pressure.npy` |

`sources` 是输出变量名到 Gtool 历史文件路径的映射；`postprocess.sources` 在工作流中解析为该参数。压力层选项与 [`python_lbm.pressure`](pressure.md) 共用约束。`prefer_snapshot` 只影响本试验生成历史与显式基本态并存时的压力来源选择。

```{eval-rst}
.. autofunction:: python_lbm.external.export
```

## 相关页面

- [气压层输出](pressure.md)
- [NetCDF 导出](netcdf.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
- [文件格式](../formats.md)
- [模型与结果](model.md)
