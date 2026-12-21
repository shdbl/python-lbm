# 综合实例

前面的代码分别介绍背景态、强迫和结果。下面把常用操作组合起来。真实资料例子需要把路径改成自己的文件。每段都可以独立运行，使用新的工作目录。画图需安装 matplotlib。在普通 .py 脚本末尾添加 `import matplotlib.pyplot as plt` 和 `plt.show()` 即可显示响应图。

(python-run)=
## 01 从背景态到响应图

没有真实背景态时，可按[准备背景态的第 07 例](background.md)生成理想背景文件，将下面的 `winter.t42l20` 换成 `still.t42l20`。

```python
from python_lbm import LBM

model = LBM(workdir="runs/heating")
model.basic_state(file="winter.t42l20")
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
model.configure(days=5)
result = model.run()

ds = result.to_xarray()
ds["z"].sel(lev=200).isel(day=-1).plot()
```

画图需要安装 matplotlib。

(generate-and-run)=
## 02 生成冬季背景，再设置热源

```python
from python_lbm import LBM

model = LBM(workdir="runs/generated-winter")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
model.configure(days=5)
result = model.run()
```

省略 `cncep`/`calt` 时，python-lbm 会自动从已安装的 `python-lbm-data`（或当前目录 `data/`）定位配套的 NCEP 气候态与地形并先准备背景态，再积分。如需使用自有文件，可显式传入 `cncep` 和 `calt`。

(seasonal)=
## 03 在冬季和夏季背景下使用同一热源

先按[季节背景例子](background.md)生成两份背景态。

```python
from python_lbm import LBM, Result

for season in ("winter", "summer"):
    model = LBM(workdir=f"runs/{season}")
    model.basic_state(file=f"{season}/basic.gt3")
    model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
    model.configure(days=10)
    model.run()

winter = Result.open("runs/winter").to_xarray()
summer = Result.open("runs/summer").to_xarray()
(summer.z - winter.z).sel(lev=200).isel(day=-1).plot()
```

## 04 比较热源位置

```python
from python_lbm import LBM

import xarray as xr

maps = []
for lat in (0, 10, 20):
    model = LBM(workdir=f"runs/lat-{lat}")
    model.basic_state(file="winter.t42l20")
    model.heating(lon=150, lat=lat, radius=(30, 15), amplitude=2)
    model.configure(days=5)
    ds = model.run().to_xarray()
    maps.append(ds.z.sel(lev=200).isel(day=-1))

xr.concat(maps, dim=xr.IndexVariable("latitude_test", [0, 10, 20])).plot(col="latitude_test")
```

## 05 比较加热中心高度

```python
from python_lbm import LBM

import xarray as xr

sections = []
for sigma in (0.3, 0.5, 0.7):
    model = LBM(workdir=f"runs/sigma-{sigma}")
    model.basic_state(file="winter.t42l20")
    model.heating(lon=150, lat=0, radius=(30, 15),
                  amplitude=2, sigma_peak=sigma)
    model.configure(days=5)
    ds = model.run().to_xarray()
    sections.append(ds.t.isel(day=-1).sel(lon=150, method="nearest"))

xr.concat(sections, dim=xr.IndexVariable("heating_height", [0.3, 0.5, 0.7])).plot(col="heating_height", y="lev", yincrease=False)
```

较小的 σ 对应较高的位置。

(background-edit)=
## 06 修改背景风后再积分

这里只增强向东的纬向风分量。负值保持原样。

```python
import numpy as np
from python_lbm import LBM, read_basic, write_basic_gtool

basic = read_basic("winter.t42l20")
u = basic.fields["u"]
basic.fields["u"] = np.where(u > 0, u * 1.2, u)
write_basic_gtool(basic, "modified.t42l20")

responses = []
for name, path in (("control", "winter.t42l20"), ("modified", "modified.t42l20")):
    model = LBM(workdir=f"runs/{name}")
    model.basic_state(file=path)
    model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
    model.configure(days=5)
    responses.append(model.run().to_xarray().z)

(responses[1] - responses[0]).sel(lev=200).isel(day=-1).plot()
```

单独缩放风场不保证背景态动力平衡，实际研究中应检查背景是否适合你的试验。

(own-data-run)=
## 07 用自己的气压层加热资料积分

```python
import xarray as xr
from python_lbm import LBM

with xr.open_dataset("pressure-heating.nc") as source:
    heating = source["Q"].load()

model = LBM(workdir="runs/measured-heating")
model.basic_state(file="winter.t42l20")
model.heating(data=heating, vertical="pressure")
model.configure(days=5)
result = model.run()
result.to_xarray().t.sel(lev=500).isel(day=-1).plot()
```

输入变量应有经纬度和气压坐标，单位为 K/day 和 hPa。

## 08 多区域加热贡献分解

用同一背景态分别施加两个区域热源与它们的总和，最后检验叠加关系。这里用理想的二维分布演示，也可以把自己的二维加热场按区域掩膜拆开。

```python
import numpy as np
from python_lbm import LBM, TARGET_LAT, TARGET_LON

lon, lat = np.meshgrid(TARGET_LON, TARGET_LAT)
west = 2 * np.exp(-((lon - 150) / 20)**2 - (lat / 12)**2)
east = 2 * np.exp(-((lon - 210) / 20)**2 - (lat / 12)**2)
responses = {}
for name, q in (("west", west), ("east", east), ("total", west + east)):
    model = LBM(workdir=f"runs/{name}")
    model.basic_state(file="winter.t42l20")
    model.real_heating(q, units="K/day", assume_target=True,
                       kvpr=3, vamp=1)
    model.configure(days=5)
    responses[name] = model.run().to_xarray().t.sel(lev=500)

residual = responses["total"] - responses["west"] - responses["east"]
print(float(abs(residual).max()))
residual.isel(day=-1).plot()
```

比较残差时三组应使用相同的背景、时间步长和垂直分布。残差单位是 K。

(dual-output)=
## 09 一次积分输出气压层和 σ 层

```python
from python_lbm import LBM

model = LBM(workdir="runs/two-levels")
model.basic_state(file="winter.t42l20")
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
model.configure(days=5)
model.output(groups=[
    {"opl": True, "pressure_levels_hpa": [850, 500, 200],
     "filename": "pressure.grd", "nc_name": "pressure.nc"},
    {"opl": False, "filename": "sigma.grd", "nc_name": "sigma.nc"},
])
result = model.run()
```

两份文件来自同一次积分，方便在气压层和模式原生 σ 层之间切换。

(batch-combined)=
## 10 用 YAML 管理多组试验

```python
from python_lbm import LBM

for name, lat in (("equator", 0), ("north", 20)):
    model = LBM(workdir=f"runs/{name}")
    model.basic_state(file="winter.t42l20")
    model.heating(lon=150, lat=lat, radius=(30, 15), amplitude=2)
    model.configure(days=5)
    model.save_config(f"{name}.yaml")
```

保存下面的批次清单为 `batch.yaml`。

```yaml
schema_version: 1
name: latitude
stage: run
max_workers: 2
report: batch-report.json
jobs:
  - name: equator
    config: equator.yaml
  - name: north
    config: north.yaml
```

```python
from python_lbm import run_batch, Result

report = run_batch("batch.yaml")
print(report["status"])
equator = Result.open("runs/equator").to_xarray()
north = Result.open("runs/north").to_xarray()
(north.z - equator.z).sel(lev=200).isel(day=-1).plot()
```

更多清单写法见[多组试验示例](batch.md)。

## 接下来

- [准备背景态](background.md)
- [生成和转换强迫](forcing.md)
- [分析 NetCDF 结果](results.md)
- [YAML 和 JSON 批处理](batch.md)
