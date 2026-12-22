# 气压层三维加热数据

如果你的加热率 NetCDF 文件垂直坐标是 `1000`、`850`、`500` hPa 等气压值，直接使用 `model.heating(data=..., vertical="pressure")` 即可接入完整试验。

## 最简写法（已有 NetCDF 文件）

`LBM.heating(data=..., vertical="pressure")` 默认使用当前试验基本态的地面气压、自动换算兼容单位（`unit_policy="convert"`）并允许水平重网格（`regrid=True`）：

```python
import xarray as xr
from python_lbm import LBM

with xr.open_dataset("pressure-heating.nc") as ds:
    heating = ds["Q"].load()

model = LBM(workdir="scratch/pressure-heating")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(data=heating, vertical="pressure")
result = model.run(days=1)

print(result.manifest["status"])
print(result.to_netcdf())
```

若已有背景文件，把 `model.basic_state(...)` 改为 `model.basic_state(file="ncepwin.t42l20")` 即可。

## 输入要求

- 加热场为**静态三维数组**（无时间维；如有时间维请先在外部选定时次或求平均），维度为 `(pressure, lat, lon)`。
- 气压坐标必须有限、为正、从大到小严格递减，并声明单位（如 `hPa`）。
- 温度倾向声明单位（如 `K/day` 或 `K s-1`）；要求严格单位时可显式设 `unit_policy="strict"`。
- 源气压层必须覆盖模式各列的目标压力范围；转换在对数气压坐标上线性插值，**不做垂直外推**。

## 没有现成文件？生成一个可运行的模拟输入

```python
import numpy as np
import xarray as xr
from python_lbm import TARGET_LAT, TARGET_LON

levels = np.array([1100., 1000., 850., 500., 200., 100., 50., 10., 1.])
profile = 3.0 * np.exp(-((levels - 500.0) / 350.0) ** 2)
values = np.broadcast_to(profile[:, None, None], (len(levels), 64, 128))

heating = xr.DataArray(
    values,
    dims=("pressure", "lat", "lon"),
    coords={
        "pressure": ("pressure", levels, {"units": "hPa"}),
        "lat": ("lat", np.asarray(TARGET_LAT, dtype=float), {"units": "degrees_north"}),
        "lon": ("lon", np.asarray(TARGET_LON, dtype=float), {"units": "degrees_east"}),
    },
    attrs={"units": "K/day"},
)
```

生成 `heating` 后，直接传给上面“最简写法”里的 `model.heating(data=heating, vertical="pressure")` 即可运行。

## 进阶：只转换，不积分

仅在想单独检查插值后的强迫场、或提前把 `.grd` 存盘供多次试验复用时使用底层函数。注意底层函数默认使用严格单位策略（`unit_policy="strict"`）且不自动重网格，使用 `K/day` 时需显式传 `unit_policy="convert"`：

```python
from python_lbm.pressure_heating import pressure_heating, convert_pressure_heating

dataset = pressure_heating(
    heating,
    basic_state="path/to/basic-state.gt3",
    unit_policy="convert",
)
report = convert_pressure_heating(
    heating,
    "forcing.grd",
    basic_state="path/to/basic-state.gt3",
    unit_policy="convert",
)
```

## 检查转换记录与排查

运行完成后，工作目录会生成 `forcing.grd` 和记录来源与转换设置的 `forcing.grd.provenance.json`。

| 现象 | 检查项 |
|---|---|
| 单位不兼容 | 检查温度倾向单位（`K/day` 或 `K s-1`）及 `unit_policy` |
| 维度或坐标错误 | 确认输入静态无时间维，气压坐标严格递减且单位已声明 |
| 目标压力超出输入范围 | 扩展输入气压层范围或检查地面气压来源；转换不会外推 |
| 网格不匹配 | 核对目标经纬度坐标；确认源网格全球覆盖后再启用重网格 |

如果数据已位于模式的 20 个 σ 层，改用[σ 层多变量强迫（NetCDF）](netcdf-forcing.md)。强迫入口的选择依据见[强迫数据选择与准备](../user-guide/forcing.md)，完整字段和限制见[参数参考](../reference/parameters.md)。
