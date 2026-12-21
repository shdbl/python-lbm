# 准备背景态

背景态描述加热前的大气风、温度、湿度和地面气压。`python_lbm` 随包自动安装配套数据包 `python-lbm-data`（并在 Windows 发行包 `data/` 目录提供镜像副本），其中包含独立生成的 NCEP 月气候场、地面气压和地形，可在任意工作目录下直接运行下面的 NCEP 示例。资料来源见[配套数据与分发说明](../getting-started/data-distribution.md)，误差见[配套数据验证](../science/bundled-data.md)。以下例子使用 Python；先运行 `from python_lbm import LBM`，每次生成文件请使用新目录。没有资料时，可以先[运行自带的理想背景试验](../getting-started/first-map.md)。

## 01 使用已有背景文件

```python
from python_lbm import LBM

model = LBM(workdir="runs/winter")
model.basic_state(file="winter.t42l20")
```

## 02 从 NCEP 月平均场生成冬季背景

```python
model = LBM(workdir="winter")
model.basic_state(source="NCEP", months=(12, 1, 2))
print(model.prepare_basic())
```

月份表示连续三个月。使用 `source="NCEP"` 时若省略 `cncep`/`calt`，模式会自动从配套数据包 `python-lbm-data`（或当前目录 `data/`）读取 `ncep.clim.y58-97.t42.grd` 和地形 `grz.t42` 来推算地面气压。如需替换成原版或自备文件，只需显式传入 `cncep="..."`、`calt="..."`。NOAA PSL 提供 [NCEP/NCAR Reanalysis 1 原始数据](https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html)，原始数据需先处理为模式所需格式。若使用配套独立地面气压文件（对应 `ncep.clim.y58-97.ps.t42.grd`），可将背景设置改为：

```python
model = LBM(workdir="winter-direct-ps")
model.basic_state(source="NCEP", months=(12, 1, 2), ousez=False)
print(model.prepare_basic())
```

此方式使用起始月份的独立地面气压场（省略 `cncep`/`cncep2` 时同样自动从配套数据定位；也可显式传入文件路径）。

## 03 更换季节

重新选择月份，并使用新工作目录保存结果。

```python
model = LBM(workdir="summer")
model.basic_state(source="NCEP", months=(6, 7, 8))
print(model.prepare_basic())
```

## 04 生成纬向平均背景

```python
model = LBM(workdir="zonal")
model.basic_state(
    source="NCEP", months=(12, 1, 2),
    zonal_mean=True,
)
print(model.prepare_basic())
```



## 05 使用 ERA40 背景资料

```python
model = LBM(workdir="runs/era40")
model.basic_state(
    source="ERA40", months=(12, 1, 2),
    cecm="era40.t42.grd", calt="grz.t42",
)
print(model.prepare_basic())
```

ERA40 需要用户自己的 ERA40 气候场。发行包提供 NCEP 资料与地形，ERA40 文件可由用户自行指定。

## 06 从自己的 ERA5 资料生成背景态

先使用 xarray 打开已按目标月份平均的资料。输入需要有风、温度、湿度、位势、地面气压和地形，并明确变量单位。如果暂时没有 ERA5 资料，可下载 {download}`backgrounds.py <../tutorials/examples/backgrounds.py>`，运行 `python backgrounds.py era5` 生成一份模拟资料。

```python
import xarray as xr
from python_lbm import prepare_era5_basic
from python_lbm.make_basic import save  # 内部保存辅助，也可由 convert_basic 转换

with xr.open_dataset("era5-winter-mean.nc") as ds:
    fields = {name: ds[name] for name in ("u", "v", "t", "z", "q", "ps")}
    basic, record = prepare_era5_basic(
        fields, levels=ds.level.values,
        terrain=ds.terrain, ps_source="direct",
    )
save(basic, cbs0="era5-winter.t42l20")
```

这里的 `ps` 是地面气压，单位 Pa。若只有海平面气压 `slp`，将字段列表中的 `ps` 换成 `slp`，并选择 `ps_source="slp"`。

## 07 创建理想无风背景

适合教学和格式检查，不代表真实气候态（使用内部常量 `python_lbm.make_basic.SIG20` 与 `save`；标准气候态请用第 02 例的 `model.basic_state()`）。

```python
import numpy as np
from python_lbm.make_basic import SIG20, save

zero = np.zeros((20, 64, 128))
temperature = np.maximum(215, 288 * SIG20[:, None, None] ** 0.18)
save({"GAU": zero, "GAV": zero, "GAQ": zero,
      "GAT": np.broadcast_to(temperature, zero.shape).copy(),
      "GAPS": np.full((1, 64, 128), 1000.)},
     cbs0="still.t42l20")
```

## 08 查看背景场的变量和坐标

```python
from python_lbm import read_basic

basic = read_basic("winter.t42l20")
print(basic.to_xarray())
```

风、温度和比湿按 `(sigma, lat, lon)` 排列。地面气压 `ps` 按 `(lat, lon)` 排列。

## 09 查看高空纬向平均西风

```python
import matplotlib.pyplot as plt
from python_lbm import read_basic

basic = read_basic("winter.t42l20")
k = abs(basic.coordinates.sigma - 0.25).argmin()
plt.plot(basic.coordinates.lat, basic.fields["u"][k].mean(axis=1))
plt.xlabel("纬度")
plt.ylabel("纬向平均 u (m/s)")
plt.show()
```

画图需安装 matplotlib。

## 10 只增强背景西风 20%

正的 `u` 指向东，气象上称西风。下面只把正值放大 20%，负值和零保持原样。

```python
import numpy as np
from python_lbm import read_basic

basic = read_basic("winter.t42l20")
u = basic.fields["u"]
basic.fields["u"] = np.where(u > 0, 1.2 * u, u)
```

若写 `u *= 1.2`，东风和西风的绝对值都会增加 20%，风向不会翻转。

## 11 去掉经向风

接在第 10 个例子之后运行。

```python
basic.fields["v"][:] = 0
```

## 12 在 20°N 至 40°N 升温

接在第 10 个例子之后运行。

```python
lat = basic.coordinates.lat
mask = (lat >= 20) & (lat <= 40)
basic.fields["t"][:, mask, :] += 1
```

这会在所有高度增加 1 K。

## 13 改变某一 σ 层的背景风

接在第 10 个例子之后运行。

```python
sigma = basic.coordinates.sigma
k = abs(sigma - 0.25).argmin()
basic.fields["u"][k] += 5
```

## 14 保存修改后的背景态

接在第 10 至 13 个例子之后运行。

```python
from python_lbm import write_basic_gtool

write_basic_gtool(basic, "modified.t42l20")
```

## 15 转换背景文件格式

```python
from python_lbm import convert_basic

convert_basic("winter.t42l20", "winter.nc", output_format="netcdf")
```

反向转换时使用 `convert_basic("winter.nc", "winter-copy.t42l20", output_format="gtool")`。更多格式选项见[基本态文件 API](../reference/api/basic-io.md)。

## 把修改和保存串起来

```python
import numpy as np
from python_lbm import read_basic, write_basic_gtool, validate_basic

basic = read_basic("winter.t42l20")
u = basic.fields["u"]
basic.fields["u"] = np.where(u > 0, u * 1.2, u)
write_basic_gtool(basic, "winter-stronger-westerly.t42l20")
validate_basic("winter-stronger-westerly.t42l20")
```

这里只增强正的纬向风分量。单独缩放风场不保证背景态动力平衡。

需要用参数化脚本生成多个季节背景时，可下载 {download}`climate.py <../tutorials/examples/climate.py>`。
