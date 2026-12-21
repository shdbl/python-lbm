# 气压层加热转换（`python_lbm.pressure_heating`）

`python_lbm.pressure_heating` 把气压层三维温度倾向（K s-1 或显式可转换单位）转换到 CLASSIC SIG20，返回 `ForcingDataset` 或写出单个经典 GRD 及其 sidecar。

```{eval-rst}
.. automodule:: python_lbm.pressure_heating
   :no-members:
```

## 公共函数

| 函数 | 说明 |
| --- | --- |
| `pressure_heating(source, *, surface_pressure=None, terrain=None, ps_source=None, metadata=None, basic_state=None, basic_selection=None, units=None, pressure_levels=None, pressure_units=None, variable=None, ps_units=None, terrain_units=None, lat=None, lon=None, lat_units=None, lon_units=None, assume_target=False, unit_policy='strict', regrid=False, vertical_method='log-linear')` | 返回 SIG20 上的稳态温度倾向 `ForcingDataset` |
| `convert_pressure_heating(source, destination, **options)` | 使用与 `pressure_heating` 相同的配置写出 GRD/sidecar |

- `source` 的数组轴为 `(pressure, lat, lon)`；DataArray 使用自身坐标与单位，NumPy 输入须显式提供单位与坐标，或声明 `assume_target=True`。
- `surface_pressure` 与 `ps_units` 适用于手动压力输入；手动 `ps` 使用 hPa 或显式声明可转换单位。省略 `surface_pressure` 时，从 `basic_state` 指向的 Gtool 文件读取 GAPS（无需 `ps_units`），并记录文件、选择与压力数组哈希；`basic_selection` 可传 `start_date`、`init_window`、`calendar`、`perpet` 等选择字段。
- `terrain` 可省略；提供时为米。`metadata` 可省略；默认 `sign="positive_heating"`，也接受 `sign="positive_cooling"`。
- 低层默认 `unit_policy="strict"`、`regrid=False`；`LBM.heating(data=..., vertical="pressure")` 将默认值设为 `unit_policy="convert"`、`regrid=True`。
- 垂直插值固定为 `log-linear`；所有列严格拒绝压力范围外的输入；目标为 `classic_sig20`；计算采用 float64，GRD 写出为 float32。

```{eval-rst}
.. autofunction:: python_lbm.pressure_heating.pressure_heating
```

```{eval-rst}
.. autofunction:: python_lbm.pressure_heating.convert_pressure_heating
```

## 相关页面

- [定常强迫转换](forcing-v1.md)
- [模型与结果](model.md)
- [气压层三维加热数据](../../tutorials/pressure-heating.md)
- [强迫数据选择与准备](../../user-guide/forcing.md)
- [参数参考](../parameters.md)
- [方程与数值离散](../../science/equations.md)
