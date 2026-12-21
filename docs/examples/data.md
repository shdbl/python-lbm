# 使用自己的资料生成强迫

先确认资料是二维加热率、气压层加热率，还是模式 σ 层强迫。资料需要提供正确变量名、坐标和单位。先新建模式对象。生成多组强迫时使用不同目录。

```python
from python_lbm import LBM

model = LBM(workdir="runs/my-heating")
```

## 28 用二维 NumPy 数组表示热源

这里直接使用 T42 的 64×128 模式网格，纬度从北到南排列，经度从 0°E 向东排列。

```python
import numpy as np

q = np.zeros((64, 128))
q[25:35, 50:65] = 2  # K/day
model.real_heating(q, units="K/day", assume_target=True)
model.prepare_forcing()
```

## 29 给 xarray 加热场加上坐标和单位

```python
import xarray as xr
from python_lbm import TARGET_LAT, TARGET_LON

q = xr.DataArray(
    q, dims=("lat", "lon"),
    coords={"lat": ("lat", TARGET_LAT, {"units": "degrees_north"}),
            "lon": ("lon", TARGET_LON, {"units": "degrees_east"})},
    attrs={"units": "K/day"},
)
```

这里沿用第 28 个例子的数组，换成自备资料时使用相应的经纬度。

## 30 从 NetCDF 读取二维加热场

```python
model.real_heating("heating.nc", variable="Q")
```

文件里的 `Q` 应含经纬度坐标，单位为 K/day。模式网格转换会自动进行。

## 31 直接传入 DataArray

若 `q` 已包含坐标和单位，可以直接传入：

```python
model.real_heating(q)
```

## 32 保存水平插值结果

```python
from python_lbm import prepare_heating, write_pattern

pattern, provenance = prepare_heating(q)
write_pattern("heating-on-T42.grd", pattern, provenance)
```

这会保存一个 64×128 的二维场，用于检查或复用水平分布。它还不是积分使用的三维强迫文件。

## 33 给二维场加上垂直廓线

```python
model.real_heating(q, kvpr=2, vcnt=0.5, vdil=17)
```

这会采用中心在 σ = 0.5 附近的高斯垂直分布。

## 34 使用各气压层的三维加热资料

```python
import xarray as xr

model.basic_state(file="winter.t42l20")
with xr.open_dataset("pressure-heating.nc") as ds:
    model.heating(data=ds["Q"].load(), vertical="pressure")
```

`Q` 的维度应为 `(pressure, lat, lon)`，气压单位为 hPa。先选一个时次或对时间求平均，再转换到模式 σ 层。

## 35 检查数据坐标和单位

打开气压层资料后（如 `ds = xr.open_dataset("pressure-heating.nc")`）运行。

```python
print(ds["Q"].dims)
print(ds["Q"].pressure.values)
print(ds["Q"].attrs["units"])
```

## 36 使用已有的 σ 层多变量强迫

变量 `v`、`d`、`t`、`p` 分别代表涡度、散度、温度和对数地面气压倾向。

```python
model.forcing(source="tendencies.nc", sigma_convention="model_formula")
```

涡度和散度单位为 s⁻²，温度倾向为 K/s，地面气压倾向为 s⁻¹。

## 37 只施加涡度强迫

在输入文件里让 `v` 为目标场，其它强迫变量设为零。

```python
model.forcing(source="vorticity-only.nc", sigma_convention="model_formula")
```

## 38 只施加散度强迫

```python
model.forcing(source="divergence-only.nc", sigma_convention="model_formula")
```

这个文件只在 `d` 中放入散度倾向。若要看如何用 Python 构造含涡度、散度等变量的 σ 层资料，可以下载 {download}`forcings.py <../tutorials/examples/forcings.py>`。

## 39 同时施加多种强迫

把多个变量放在同一个输入文件里。没有作用的变量置零。

```python
model.forcing(source="combined-tendencies.nc",
              sigma_convention="model_formula")
```

## 40 直接使用原版强迫文件

```python
model.forcing(file="f.t42.grd", case=1)
```

## 叠加多个热源

在同一个模式网格上，把两个二维加热场直接相加。负加热率表示冷却，因此也能构造加热与冷却偶极子。

```python
import numpy as np
from python_lbm import TARGET_LAT, TARGET_LON

lon, lat = np.meshgrid(TARGET_LON, TARGET_LAT)
west = 2 * np.exp(-((lon - 150) / 20)**2 - (lat / 12)**2)
east = -2 * np.exp(-((lon - 210) / 20)**2 - (lat / 12)**2)
model.real_heating(west + east, units="K/day", assume_target=True)
```

以上强迫可以接入[完整试验](combined.md)。更多输入要求见[σ 层多变量强迫](../tutorials/netcdf-forcing.md)。
