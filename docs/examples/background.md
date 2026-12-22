# 准备与修改背景态

对应原版 LBM 的 **`ncepsbs`** 步骤。背景态描述加热前的大气风、温度、湿度和地面气压。

随包已自带 `python-lbm-data`（NCEP 1958–1997 月气候态、地面气压和地形），在任意目录都能直接生成季节背景，**不需要先找外部 `.t42l20` 文件**。资料来源见[配套数据与分发说明](../getting-started/data-distribution.md)，误差见[配套数据验证](../science/bundled-data.md)。

## 最简写法

```python
from python_lbm import LBM

model = LBM(workdir="runs/winter")
model.basic_state(source="NCEP", months=(12, 1, 2))
```

如果只生成背景态文件而不立即积分，再加一行 `model.prepare_basic()`；要直接跑完试验，继续接 `model.heating(...)` 和 `model.run()` 即可。

## 常见来源怎么选

![背景态入口选择决策树：自带 NCEP、已有 Gtool 文件、自备 ERA40 与 ERA5](../_static/background-decision.svg)

| 你手头的资料 | 写法 |
|---|---|
| 没有外部资料（推荐默认） | `model.basic_state(source="NCEP", months=(12, 1, 2))` |
| 已有原版 `.t42l20` / `basic.gt3` 文件 | `model.basic_state(file="winter.t42l20")` |
| 自备 ERA40 气候态 | `model.basic_state(source="ERA40", months=(12, 1, 2), cecm="era40.t42.grd", calt="grz.t42")` |
| 自备 ERA5 月平均 NetCDF | 见下文“进阶：从 ERA5 生成背景态” |

## 可选参数（`source="NCEP"` / `"ERA40"`）

以下参数仅在需要改动默认行为时传入；`file=` 模式不能与这些参数混用。

| 参数 | 默认值 | 说明 |
|---|---|---|
| `months` | `(12, 1, 2)` | 连续月份元组（1–12），如夏季 `(6, 7, 8)`；也可改用原版 `kmo`、`navg` |
| `zonal_mean`（或 `ozm`） | `False` | 设为 `True` 时生成纬向平均背景 |
| `osw` | `False` | 减去纬向平均，只保留纬向非对称部分 |
| `onh` / `osh` | `False` | 分别用北半球/南半球镜像构造对称背景 |
| `ousez` | `True` | 仅 NCEP：`True` 由位势高度和地形推算地面气压；`False` 读取独立地面气压文件 `cncep2` |
| `cncep` / `calt` / `cncep2` | 自动定位 `python-lbm-data` | 替换成自己的或原版 NCEP 气候态、地形、独立地面气压文件路径 |
| `smooth_degree` | `42` | 谱截断阶数 1–42；设为 `None` 跳过谱平滑 |
| `cbs0` | `<workdir>/basic.gt3` | 输出基本态 Gtool 文件路径 |

完整约束见{ref}`参数参考 → basic <basic-parameters>`。

---

## 常用示例

### 01 使用已有背景文件

```python
from python_lbm import LBM

model = LBM(workdir="runs/winter")
model.basic_state(file="winter.t42l20")
```

### 02 从自带 NCEP 月平均场生成冬季背景

```python
from python_lbm import LBM

model = LBM(workdir="runs/winter")
model.basic_state(source="NCEP", months=(12, 1, 2))
print(model.prepare_basic())
```

如果改用配套的独立地面气压场（不从地形推算）：

```python
model = LBM(workdir="runs/winter-direct-ps")
model.basic_state(source="NCEP", months=(12, 1, 2), ousez=False)
print(model.prepare_basic())
```

### 03 更换季节

只需修改 `months`，并使用新的 `workdir`。

```python
model = LBM(workdir="runs/summer")
model.basic_state(source="NCEP", months=(6, 7, 8))
print(model.prepare_basic())
```

### 04 生成纬向平均背景

```python
model = LBM(workdir="runs/zonal")
model.basic_state(source="NCEP", months=(12, 1, 2), zonal_mean=True)
print(model.prepare_basic())
```

### 05 使用 ERA40 背景资料

ERA40 文件需由用户自行准备：

```python
model = LBM(workdir="runs/era40")
model.basic_state(
    source="ERA40", months=(12, 1, 2),
    cecm="era40.t42.grd", calt="grz.t42",
)
print(model.prepare_basic())
```

---

## 查看、修改与转换已有背景场

### 06 查看背景场的变量和坐标

```python
from python_lbm import read_basic

basic = read_basic("winter.t42l20")
print(basic.to_xarray())
```

风、温度和比湿按 `(sigma, lat, lon)` 排列；地面气压 `ps` 按 `(lat, lon)` 排列。

### 07 画高空纬向平均西风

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

![NCEP 冬季基本态 σ = 0.23 层纬向平均纬向风随纬度分布](../_static/example-basic-zonal-u.png)

### 08 修改背景场并保存（完整独立示例）

下面只增强正的纬向风分量（西风）20%，保存新文件并校验。单独缩放风场不保证背景态动力平衡，实际研究中请自行检查物理合理性。

```python
import numpy as np
from python_lbm import read_basic, write_basic_gtool, validate_basic

basic = read_basic("winter.t42l20")
u = basic.fields["u"]
basic.fields["u"] = np.where(u > 0, u * 1.2, u)
write_basic_gtool(basic, "winter-stronger-westerly.t42l20")
validate_basic("winter-stronger-westerly.t42l20")
```

其他常见修改写法（放在 `read_basic` 与 `write_basic_gtool` 之间）：
- 去掉经向风：`basic.fields["v"][:] = 0`
- 在 20°N 至 40°N 整体升温 1 K：`mask = (basic.coordinates.lat >= 20) & (basic.coordinates.lat <= 40); basic.fields["t"][:, mask, :] += 1`
- 在 σ ≈ 0.25 层增强纬向风 5 m/s：`k = abs(basic.coordinates.sigma - 0.25).argmin(); basic.fields["u"][k] += 5`

### 09 转换背景文件格式（Gtool ↔ NetCDF）

```python
from python_lbm import convert_basic

convert_basic("winter.t42l20", "winter.nc", output_format="netcdf")
# 反向转换：
# convert_basic("winter.nc", "winter-copy.t42l20", output_format="gtool")
```

更多格式选项见[基本态文件 API](../reference/api/basic-io.md)。

---

## 进阶：从 ERA5 或理想无风场构造背景（底层辅助）

> 日常试验不需要使用以下底层模块；仅在手头只有 ERA5 月平均资料，或需要构造教学用无风背景时使用。

### 10 从 ERA5 月平均 NetCDF 生成背景态

输入需包含已按目标月份平均的风、温度、湿度、位势、地面气压和地形，并明确单位。没有现成文件时，可下载 {download}`backgrounds.py <../tutorials/examples/backgrounds.py>`，运行 `python backgrounds.py era5` 生成模拟资料。

```python
import xarray as xr
from python_lbm import prepare_era5_basic
from python_lbm.make_basic import save  # 底层保存函数

with xr.open_dataset("era5-winter-mean.nc") as ds:
    fields = {name: ds[name] for name in ("u", "v", "t", "z", "q", "ps")}
    basic, record = prepare_era5_basic(
        fields, levels=ds.level.values,
        terrain=ds.terrain, ps_source="direct",
    )
save(basic, cbs0="era5-winter.t42l20")
```

若只有海平面气压 `slp`，将字段中的 `ps` 换成 `slp`，并设置 `ps_source="slp"`。

### 11 创建理想无风背景（仅教学与格式检查）

```python
import numpy as np
from python_lbm.make_basic import SIG20, save  # 内部常量与保存函数

zero = np.zeros((20, 64, 128))
temperature = np.maximum(215, 288 * SIG20[:, None, None] ** 0.18)
save({"GAU": zero, "GAV": zero, "GAQ": zero,
      "GAT": np.broadcast_to(temperature, zero.shape).copy(),
      "GAPS": np.full((1, 64, 128), 1000.)},
     cbs0="still.t42l20")
```

需要用参数化脚本批量生成多个季节背景时，可下载 {download}`climate.py <../tutorials/examples/climate.py>`。
