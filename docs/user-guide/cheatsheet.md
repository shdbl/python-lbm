# 一页速查卡（Cheat Sheet）

把日常写 `python-lbm` 脚本最常用的四步写法、默认值和易错点压在一屏里。

## 四步最简模板

```python
from python_lbm import Dissipation, LBM, Result, TimeStep

model = LBM(workdir="runs/my-case")                              # 每次新试验换新目录
model.basic_state(source="NCEP", months=(12, 1, 2))              # ① 背景态（自带数据）
model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8)     # ② 强迫（K/day）
result = model.run(days=30)                                      # ③ 运行（已默认 intcal=120）
ds = result.to_xarray()                                          # ④ 后处理（扰动场）
```

## 常用方法速查

| 步骤 | 常用需求 | 一行写法 |
|---|---|---|
| ① 背景态 | 自带 NCEP 冬季/夏季 | `model.basic_state(source="NCEP", months=(12, 1, 2))` |
| ① 背景态 | 纬向平均背景 | 加 `zonal_mean=True` |
| ① 背景态 | 已有 `.t42l20` 文件 | `model.basic_state(file="ncepwin.t42l20")` |
| ② 强迫 | 理想热源 / 冷源 | `model.heating(lon=..., lat=..., radius=(30, 15), amplitude=8)` |
| ② 强迫 | 二维加热场 NetCDF | `model.real_heating("heating.nc", variable="Q")` |
| ② 强迫 | 气压层三维加热 | `model.heating(data=ds["Q"], vertical="pressure")` |
| ② 强迫 | σ 层多变量 NetCDF | `model.forcing(source="tend.nc", sigma_convention="model_formula")` |
| ② 强迫 | 已有 `.grd` / 无强迫对照 | `model.forcing(file="f.t42.grd", case=1)` / `model.forcing(enabled=False)` |
| ③ 运行 | 改天数 / 改线程 | `model.run(days=10)` / `model.configure(threads=4)` |
| ③ 运行 | 固定步长（覆盖默认） | `model.configure(time_step=TimeStep(delt=20, intcal=0))` |
| ③ 运行 | 修改阻尼/扩散 | `model.configure(dissipation=Dissipation(...))` |
| ③ 运行 | 打印配置摘要 | `print(model)` |
| ③ 运行 | 断点续跑 | `model.run(resume=True)` |
| ④ 输出 | 指定气压层 / 原生 σ 层 | `model.output(pressure_levels_hpa=[850, 500, 200])` / `model.output(opl=False)` |
| ④ 输出 | 重新打开已有试验 | `Result.open("runs/my-case").to_xarray()` |

## 默认值一览（不改就不用写）

| 项 | 默认值 |
|---|---|
| 垂直分布（`model.heating`） | 高斯廓线：`sigma_peak=0.5`, `vdil=17` |
| 积分时长与步长 | `days=30`, `delt=40 MIN`, `inistp=2`, **`intcal=120`**（自适应调步） |
| 阻尼与扩散 | 标准 20 层线性阻尼 + 四阶水平扩散（0.5 天）+ 垂直扩散 1000 天 |
| 计算后端与输出 | `backend="auto"`（优先 C++）、`opl=True`（20 个标准气压层）、`netcdf=True` |

## 单位与 3 个高频注意点

- **加热率单位**：`model.heating(amplitude=...)` 用 **`K/day`**，写入 GRD 时自动换算为 `K/s`；已有 `.grd` 不要重复除以 `86400`。
- **输出结果是扰动场**：`u`、`v`、`t`、`z`、`p` 均表示相对于基本态的变化，不是总场；地下缺测为 `-999`（`xarray` 自动转为 `NaN`）。
- **纬度顺序由北向南**：选赤道到北纬 30° 请写 `ds["z"].sel(lat=slice(30, 0))`。
