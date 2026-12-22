# 结果分析与输出

对应原版 LBM 的 **`gt2gr` + CDO 转 NetCDF** 步骤。`model.run()` 完成后，结果默认已整理为气压层 NetCDF，无需手动调用 `gt2gr`。

> **读结果前记住 2 件事**：
> 1. 所有变量都是**相对于基本态的扰动**（不是总场）。
> 2. 地下气压层在文件中标为 `-999` 缺测，`xarray` 打开时默认会按 `_FillValue` 自动转为 `NaN`（若直接读裸二进制/GRD，需自行屏蔽 `-999`）。

## 最简写法

```python
ds = result.to_xarray()
print(list(ds.data_vars))
print(ds["z"].dims, ds["z"].shape)  # (day, lev, lat, lon)
```

如需导出副本或重新打开已跑完的试验目录：

```python
from python_lbm import Result

result = Result.open("runs/case")
result.to_netcdf("runs/case-copy.nc")
ds = result.to_xarray()
```

## 控制输出层次（积分前通过 `model.output(...)` 设置）

默认输出 20 个标准气压层（`opl=True`）。想改变输出层次，在 `model.run()` **之前**调用 `model.output(...)`：

| 需求 | 写法 |
|---|---|
| 只输出指定气压层（如 850、500、200 hPa） | `model.output(pressure_levels_hpa=[850, 500, 200])` |
| 输出模式原生 σ 层 | `model.output(opl=False)` |
| 一次积分同时输出气压层和 σ 层 | 见{ref}`双层次输出综合例 <dual-output>` |

---

## 常用 xarray 分析与绘图示例

以下例子默认已经执行 `ds = result.to_xarray()`；画图需安装 `matplotlib`。

### 01 查看变量、维度与单位

```python
print(list(ds.data_vars))
print(ds["t"].dims, ds["t"].shape, ds["t"].attrs.get("units"))
print(ds.lev.values)
```

上面 5 天冬季赤道加热试验（`lon=150, lat=0, radius=(30, 15), amplitude=2`）的实际输出如下：

```text
['psi', 'chi', 'u', 'v', 'w', 't', 'z', 'p']
('day', 'lev', 'lat', 'lon') (5, 20, 64, 128) K
[1000.  950.  900.  850.  700.  600.  500.  400.  300.  250.
  200.  150.  100.   70.   50.   30.   20.   10.    7.    5.]
```

### 02 选择特定气压层与日期

```python
z200 = ds["z"].sel(lev=200)          # 自定义压力层时先看 ds.lev.values
last_day = ds["t"].isel(day=-1)      # 选择最后一天（day=9 表示第 10 天）
mean_t = ds["t"].isel(day=slice(-5, None)).mean("day")  # 最后五天平均
```

### 03 选择区域并求纬度加权平均

模式纬度**由北向南**排列，因此 `slice(30, 0)` 表示赤道到北纬 30°：

```python
import numpy as np

region = ds["z"].sel(lat=slice(30, 0), lon=slice(100, 180))
weights = np.cos(np.deg2rad(region.lat))
average = region.weighted(weights).mean(("lat", "lon"))
```

### 04 画 200 hPa 位势高度与风矢量

```python
import matplotlib.pyplot as plt

z = ds["z"].sel(lev=200).isel(day=-1)
u = ds["u"].sel(lev=200).isel(day=-1)
v = ds["v"].sel(lev=200).isel(day=-1)

fig, ax = plt.subplots(figsize=(8.2, 3.8))
z.plot.contourf(ax=ax, levels=15, cmap="RdBu_r")
ax.quiver(ds.lon[::4], ds.lat[::2], u.values[::2, ::4], v.values[::2, ::4])
plt.show()
```

![第 5 天 200 hPa 位势高度与风场扰动示例图](../_static/result-z200-wind.png)

### 05 画经向垂直剖面

```python
section = ds["t"].isel(day=-1).sel(lon=150, method="nearest")
section.plot.contourf(y="lev", yincrease=False, levels=15, cmap="RdBu_r")
```

![第 5 天 150°E 经向垂直温度扰动剖面图](../_static/result-t-section.png)

### 06 查看逐日演变（至少两天）

```python
peak = ds["t"].sel(lev=500).max(("lat", "lon"))
peak.plot(marker="o")
```

![第 1 至 5 天 500 hPa 最大温度扰动逐日演变图](../_static/result-t500-evolution.png)

更多文件用途（`dayNN.npz`、`result.grd`、`manifest.json`、`steps.csv`）与断点续跑条件见[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)。完整多步脚本见[综合实例](combined.md)，对照试验见[比较试验与物理诊断](comparisons.md)。
