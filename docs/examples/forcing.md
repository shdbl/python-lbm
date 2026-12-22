# 理想热源强迫

对应原版 LBM 的 **`mkfrcng`** 步骤。先按你手头的数据类型选一个入口，大多数试验只需要**一行调用**：

![强迫入口选择流程图：理想热源、二维加热场、气压层三维加热、σ 层多变量强迫与已有 GRD](../_static/forcing-decision.svg)

| 强迫类型 | 推荐入口 | 说明 |
|---|---|---|
| **理想局地加热 / 冷却**（最常用） | `model.heating(lon=..., lat=..., radius=..., amplitude=...)` | 本页介绍 |
| 自备二维加热场（NumPy / xarray / NetCDF） | `model.real_heating(...)` | 见[使用自己的资料生成强迫](data.md) |
| 自备气压层三维加热数据 | `model.heating(data=..., vertical="pressure")` | 见[气压层三维加热数据](../tutorials/pressure-heating.md) |
| 自备 σ 层多变量强迫或已有 GRD | `model.forcing(source=...)` / `model.forcing(file=...)` | 见[σ 层多变量强迫](../tutorials/netcdf-forcing.md) |
| 纬向带状、正弦/均匀/自定义垂直廓线 | `model.forcing(khpr=..., kvpr=...)` | 本页末尾“进阶” |

## 最简写法

```python
from python_lbm import LBM

model = LBM(workdir="runs/heating")
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
```

- 位置以东经、北纬表示；加热强度 `amplitude` 单位为 **K/day**（负值表示冷却）。
- 默认垂直分布为高斯廓线，峰值在 `sigma_peak=0.5`，厚度参数 `vdil=17`。
- 如果只生成强迫文件而不立即积分，再调用 `model.prepare_forcing()`；否则直接接 `model.basic_state(...)` 和 `model.run()` 即可。

## 可选参数（`model.heating(...)`）

![理想热源水平与垂直参数图解：lon、lat、radius、amplitude、sigma_peak 与 vdil](../_static/heating-anatomy.svg)

| 参数 | 默认值 | 说明 |
|---|---|---|
| `lon` / `lat` | 必填 | 热源中心经度、纬度（度） |
| `radius` | 必填 | `(经向半宽, 纬向半宽)` 或单个数值表示等宽（度） |
| `amplitude` | 必填 | 加热率峰值（K/day）；负值表示冷源 |
| `sigma_peak` | `0.5` | 加热峰值所在的 σ 层（越小越高，如 `0.3` 高于 `0.5`） |
| `vdil` | `17` | 垂直宽度参数（增大 `vdil` 会让加热层更窄） |
| `out` | `<workdir>/forcing.grd` | 输出强迫 GRD 文件路径 |

完整强迫字段见{ref}`参数参考 → forcing <forcing-parameters>`。

---

## 常见修改示例

以下每段都接在 `model = LBM(workdir="runs/heating")` 之后（每组新强迫请换一个 `workdir`）。

### 01 局地热源（基准）

```python
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
```

### 02 移动热源位置

```python
model.heating(lon=180, lat=20, radius=(30, 15), amplitude=2)
```

### 03 改变水平范围

```python
model.heating(lon=150, lat=0, radius=(45, 20), amplitude=2)
```

### 04 改变强度 / 改为冷源

```python
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=5)   # 增强到 5 K/day
# model.heating(lon=150, lat=0, radius=(30, 15), amplitude=-2)  # 冷源 -2 K/day
```

![不同位置、范围、强度、符号和带状分布生成的水平加热率](../_static/example-forcing-shapes.png)

图中为 σ ≈ 0.45 层加热率，所有面板共用同一个色标。

### 05 改变加热中心高度

σ 越小，高度越高。下面把峰值从 `0.5` 移到 `0.3`：

```python
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2, sigma_peak=0.3)
```

### 06 改变加热层厚度

增大 `vdil` 会让垂直分布更窄：

```python
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2, sigma_peak=0.5, vdil=25)
```

### 07 只生成强迫文件（不积分）

```python
from python_lbm import LBM

model = LBM(workdir="runs/heat-only")
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
path = model.prepare_forcing()
print(path)
```

---

## 进阶：原版 `khpr` / `kvpr` 强迫分布

仅在需要纬向带状强迫、正弦/均匀/自定义 20 层垂直廓线，或复现原版 `SETPAR` 设置时使用 `model.forcing(...)`。

### 08 纬向带状强迫（`khpr=2`）

在北纬 10° 附近形成纬向带，`ydil` 控制南北宽度，垂直方向用正弦分布（`kvpr=1`）：

```python
model.forcing(khpr=2, ycnt=10, ydil=5, kvpr=1, vamp=2)
```

### 09 正弦 / 均匀垂直廓线（`kvpr=1` / `3`）

```python
# 正弦垂直廓线
model.forcing(khpr=1, xcnt=150, ycnt=0, xdil=30, ydil=15, kvpr=1, vamp=2)

# 各层相同加热率
model.forcing(khpr=1, xcnt=150, ycnt=0, xdil=30, ydil=15, kvpr=3, vamp=2)
```

### 10 自定义 20 层垂直廓线（`kvpr=5`）

系数从近地面到模式顶排列（共 20 个元素）：

```python
profile = [0, 0, 0, 0, 1, 2, 3, 2, 1] + [0] * 11
model.forcing(khpr=1, xcnt=150, ycnt=0, xdil=30, ydil=15, kvpr=5, azmannual=profile)
```

![不同垂直加热廓线](../_static/example-forcing-profiles.png)

图中为加热最强水平格点处的垂直廓线，纵轴为 σ，模式顶在上。
