# 自备资料强迫

对应原版 LBM 的 **`mkfrcng`** 步骤。先看你手里的数据是哪一种形态，**每种都只需要一行调用**，不需要先手动转成 `.grd` 文件：

| 数据形态 | 最简写法 | 详细教程 |
|---|---|---|
| 二维加热率 NetCDF（含经纬度、K/day） | `model.real_heating("heating.nc", variable="Q")` | 本页 |
| 二维加热率 NumPy / xarray | `model.real_heating(q, ...)` | 本页 |
| 三维气压层加热率（`(pressure, lat, lon)`，hPa） | `model.heating(data=ds["Q"], vertical="pressure")` | [气压层三维加热数据](../tutorials/pressure-heating.md) |
| 三维 σ 层多变量强迫（`v`/`d`/`t`/`p`） | `model.forcing(source="tendencies.nc", sigma_convention="model_formula")` | [σ 层多变量强迫](../tutorials/netcdf-forcing.md) |
| 已有原版 `.grd` 强迫文件 | `model.forcing(file="f.t42.grd", case=1)` | 本页 |

```python
from python_lbm import LBM

model = LBM(workdir="runs/my-heating")
model.basic_state(source="NCEP", months=(12, 1, 2))
```

下面的示例都可以直接接在上面几行之后运行（每组新强迫请换新的 `workdir`）。

---

## 二维加热场（`model.real_heating`）

### 01 从 NetCDF 读取二维加热场

文件里的 `Q` 应包含经纬度坐标，单位为 K/day。水平重网格会自动完成：

```python
model.real_heating("heating.nc", variable="Q")
```

### 02 直接传入 xarray `DataArray`

若 `q` 已带 `lat`、`lon` 坐标和 `units` 属性，可以直接传入：

```python
model.real_heating(q)
```

### 03 用二维 NumPy 数组（已在 T42 网格上）

T42 网格形状为 `(64, 128)`，纬度从北到南排列，经度从 `0°E` 向东排列：

```python
import numpy as np

q = np.zeros((64, 128))
q[25:35, 50:65] = 2  # K/day
model.real_heating(q, units="K/day", assume_target=True)
```

需要手动给 NumPy 数组补充经纬度坐标和单位时，用 `xr.DataArray`：

```python
import xarray as xr
from python_lbm import TARGET_LAT, TARGET_LON

q_da = xr.DataArray(
    q, dims=("lat", "lon"),
    coords={"lat": ("lat", TARGET_LAT, {"units": "degrees_north"}),
            "lon": ("lon", TARGET_LON, {"units": "degrees_east"})},
    attrs={"units": "K/day"},
)
```

### 04 自定义垂直廓线或叠加多个热源

```python
# 给二维场加上高斯垂直廓线（峰值 σ = 0.5，宽度 vdil = 17）
model.real_heating(q, units="K/day", assume_target=True, kvpr=2, vcnt=0.5, vdil=17)
```

叠加多个热源（或加热冷却偶极子），直接把同网格上的二维场相加即可：

```python
import numpy as np
from python_lbm import TARGET_LAT, TARGET_LON

lon, lat = np.meshgrid(TARGET_LON, TARGET_LAT)
west = 2 * np.exp(-((lon - 150) / 20)**2 - (lat / 12)**2)
east = -2 * np.exp(-((lon - 210) / 20)**2 - (lat / 12)**2)
model.real_heating(west + east, units="K/day", assume_target=True)
```

![叠加后的二维加热-冷却偶极子强迫分布（含海岸线）](../_static/example-forcing-dipole.png)

---

## 三维气压层加热资料

输入变量维度应为 `(pressure, lat, lon)`，气压单位 hPa（需先选定时次或做时间平均）。`LBM.heating(data=..., vertical="pressure")` 默认会进行单位换算（`unit_policy="convert"`）和水平重网格（`regrid=True`），地面气压默认取自当前基本态：

```python
import xarray as xr

with xr.open_dataset("pressure-heating.nc") as ds:
    model.heating(data=ds["Q"].load(), vertical="pressure")
```

不放心坐标和单位时，先打印确认：

```python
print(ds["Q"].dims, ds["Q"].pressure.values, ds["Q"].attrs.get("units"))
```

完整说明和排查见[气压层三维加热数据](../tutorials/pressure-heating.md)。

---

## 三维 σ 层多变量强迫 / 已有 GRD

变量 `v`、`d`、`t`、`p` 分别代表涡度倾向（`s-2`）、散度倾向（`s-2`）、温度倾向（`K s-1`）和对数地面气压倾向（`s-1`）。只施加其中一种强迫（如涡度或散度）时，把其余变量置零即可：

```python
# 从 NetCDF 读取（支持同时或单独施加 v、d、t、p）
model.forcing(source="tendencies.nc", sigma_convention="model_formula")

# 直接使用原版 GRD 强迫文件
model.forcing(file="f.t42.grd", case=1)
```

若想用 Python 构造含涡度、散度等变量的 σ 层 NetCDF 样例，可下载 {download}`forcings.py <../tutorials/examples/forcings.py>`。完整说明见[σ 层多变量强迫（NetCDF）](../tutorials/netcdf-forcing.md)。

---

## 进阶：只保存水平插值结果（不积分）

仅在需要单独检查或复用插值后的 64×128 二维水平场时使用：

```python
from python_lbm import prepare_heating, write_pattern

pattern, provenance = prepare_heating(q_da)
write_pattern("heating-on-T42.grd", pattern, provenance)
```

注意这保存的是**二维水平分布**，不是积分使用的三维强迫文件。
