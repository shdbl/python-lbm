# 分析试验结果

以下例子从 `result = model.run()` 返回值开始。先按第 53 例读取 `ds`。默认安装包含 xarray。画图还需要 matplotlib。如果在普通 .py 文件里运行绘图片段，可在末尾添加 `import matplotlib.pyplot as plt` 和 `plt.show()` 来显示图像。

## 53 读取 NetCDF 结果

```python
ds = result.to_xarray()
```

## 54 查看变量和维度

```python
print(list(ds.data_vars))
print(ds["t"].dims, ds["t"].attrs.get("units"))
```

## 55 选择 200 hPa 位势高度

```python
z200 = ds["z"].sel(lev=200)
```

使用自定义压力层时，先看 `ds.lev.values`。

## 56 选择某一天

如果积分了十天或更长，可用 `ds["t"].isel(day=9)` 选择第 10 天。下面选择最后一天。

```python
last_day = ds["t"].isel(day=-1)
```

## 57 计算最后五天平均

需要至少五天的积分结果。

```python
mean_t = ds["t"].isel(day=slice(-5, None)).mean("day")
```

## 58 选择一个区域

模式纬度由北向南排列。下面选择北纬 30° 到赤道、东经 100° 到 180°。

```python
region = ds["z"].sel(lat=slice(30, 0), lon=slice(100, 180))
```

## 59 求纬度加权的区域平均

接在第 58 个例子后运行。

```python
import numpy as np

weights = np.cos(np.deg2rad(region.lat))
average = region.weighted(weights).mean(("lat", "lon"))
```

## 60 画位势高度与风矢量

```python
import matplotlib.pyplot as plt

z = ds["z"].sel(lev=200).isel(day=-1)
u = ds["u"].sel(lev=200).isel(day=-1)
v = ds["v"].sel(lev=200).isel(day=-1)
fig, ax = plt.subplots()
z.plot.contourf(ax=ax, levels=15)
ax.quiver(ds.lon[::4], ds.lat[::2],
          u.values[::2, ::4], v.values[::2, ::4])
plt.show()
```

## 61 画经向垂直剖面

```python
section = ds["t"].isel(day=-1).sel(lon=180, method="nearest")
section.plot(y="lev", yincrease=False)
```

## 62 查看逐日变化

使用至少两天的积分结果。

```python
peak = ds["t"].sel(lev=500).max(("lat", "lon"))
peak.plot()
```

## 63 选择输出气压层

积分前指定想保留的层次。

```python
model.output(pressure_levels_hpa=[850, 500, 200])
```

## 64 输出 σ 层结果

```python
model.output(opl=False)
```

## 65 重新打开已有结果

```python
from python_lbm import Result

result = Result.open("runs/case")
ds = result.to_xarray()
```

## 66 复制 NetCDF 结果

```python
result.to_netcdf("runs/case-copy.nc")
```

双层次输出见{ref}`双层次输出综合例 <dual-output>`。
