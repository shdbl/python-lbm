# 从原版 LBM 到 python-lbm

用过原版 Fortran LBM 的话，下面这张 4 步对应表能让你直接上手：输入文件和物理设置完全相通，只是把 `SETPAR`、csh 和 `gt2gr` 换成了同一个 `LBM` 对象。完整逐字段映射见[原版脚本字段映射](../reference/original-workflow.md)。

| 原版操作 | python-lbm |
|---|---|
| `ncepsbs` 读 `SETPAR` 的 `&nmncp`、`&nmbs`，生成基本态 | `model.basic_state(...)` |
| `mkfrcng` 读 `&nmfin`、`&nmvar`、`&nmhpr`、`&nmvpr`，生成强迫 | `model.heating(...)` 或 `model.forcing(...)` |
| `tintgr` 读 csh 写入的 `SYSIN`，积分 | `model.configure(...)` 与 `model.run()` |
| `gt2gr` 加 CDO 转格点 NetCDF | `result.to_netcdf()`、`result.to_xarray()` |

(day30-maps)=
## 先看精度

用同一套背景、地形和强迫重算 NCEP 冬季基本态定常加热 30 天对照试验（共 1772 步），第 30 天四个日平均场的相对 L2 误差在 **3.06 × 10⁻⁸%** 到 **6.63 × 10⁻⁷%** 之间。左列原版 Fortran，右列 python-lbm。

![第 30 天的位势高度、流函数、纬向风和经向风扰动。左列原版 Fortran，右列 python-lbm。](../_static/case-a-day30.png)

{ref}`查看各变量误差 <day30-fields>` · [误差计算方法](../science/reproduction-accuracy.md)

## 日常最简写法

**默认情况下，`python-lbm` 已经把常用的 30 天积分配置设好了**（`intcal=120` 自适应调步、40 分钟常规步长、标准阻尼与扩散、`sigma_peak=0.5, vdil=17`）。日常写脚本只需要这几行，**不需要**把所有默认参数抄一遍：

```python
from python_lbm import LBM

model = LBM(workdir="runs/winter")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8)
result = model.run(days=30)

ds = result.to_xarray()
print(ds["z"].shape)  # (30, 20, 64, 128)
```

## 完整逐项对照示例（`winter.py`）

如果你想逐项核对原版 `SETPAR` 与 csh 中的每个参数（或要复现某次改过阻尼/扩散的旧试验），可以参考下面的 `winter.py`（安装后在发行包根目录运行 `python examples/winter.py`，或{download}`单独下载 winter.py <examples/winter.py>`）。

> **提示**：下面脚本特意把许多**等于默认值**的参数（如 `ousez=True`、`time_step`、`dissipation`、`steady_enabled=True`）也显式写出来了，**只用于方便与原版 `SETPAR` 逐行对照**。平时自己写试验，只需按上面的最简写法保留你真正改动过的参数。

```{literalinclude} examples/winter.py
:language: python
```

## 高频对照速查

| 原版（`SETPAR`、`SYSIN`、csh） | python-lbm | 是否需要显式写 |
|---|---|---|
| `ncepsbs` 与 `&nmncp`：`cncep`、`calt`、`kmo=12, navg=3` | `model.basic_state(source="NCEP", months=(12, 1, 2))` | 省略 `cncep`/`calt` 自动用自带数据 |
| `BSFILE` 已有基本态 | `model.basic_state(file="ncepwin.t42l20")` | 仅使用已有文件时 |
| `xcnt=200., ycnt=10.`、`khpr=1, xdil=30., ydil=15.` | `lon=200, lat=10, radius=(30, 15)` | 必填 |
| `kvpr=2, vcnt=0.5, vdil=17.`、`otmp=t, hamp=1., vamp=8.` | `amplitude=8`（默认 `sigma_peak=0.5, vdil=17`） | 仅修改垂直分布时传 `sigma_peak`/`vdil` |
| `cfg='shared/heating.grd'`；已有 `SFRC` 文件 | `out="shared/heating.grd"`；`model.forcing(file="f.t42.grd", case=1)` | 仅指定输出路径或已有强迫时 |
| `end=0,1,31,0,0,0`（`TEND=31`） | `days=30` | 默认就是 30 |
| `delt=40, tunit='MIN', inistp=2, intcal=120` | `time_step={"delt": 40, "tunit": "MIN", "inistp": 2, "intcal": 120}` | 默认已如此，改步长才写 |
| `ddrag*`、`vdif*`、`&nmhdif` | `dissipation={...}`，数组从地面排到模式顶，单位天 | 改阻尼/扩散才写 |
| `ofrc=t, nsfcs=1`、`oper=f` | `steady_enabled=True, steady_case=1`；省略 `initial` 从零扰动开始 | 默认已如此 |
| 原版结果经 `gt2gr` 与 CDO 转成 NetCDF | `result.to_netcdf()`、`result.to_xarray()` | 直接调用 |

需要逐行核对原文时，可下载本例对应的 {download}`SETPAR <examples/SETPAR>` 与 {download}`winter.csh <examples/winter.csh>`，或查看[原版运行脚本与 SETPAR 全文](original-workflow-source.md)。阻尼数组、`fsend` 等完整细节见[原版脚本字段映射](../reference/original-workflow.md)。

(find-inputs)=
## 从旧脚本找出输入文件

打开原版 `.csh` 脚本，按用途搜索下面的变量。路径以 `$LNHOME`、`$FDIR` 开头时，先看脚本开头的目录设置；保留 `SYSIN` 时优先按其中的实际路径核对。

| 想找什么 | 在脚本中搜 | 在 Python 中怎么用 |
|---|---|---|
| 基本态（背景风、温度、气压） | `BSFILE` | `model.basic_state(file=...)` |
| 定常强迫（积分期间持续的加热） | `SFRC` | `model.forcing(file=..., case=1)` |
| 初始扰动（只在开始时加入） | `FRC`（是否读取取决于 `oper`） | `model.configure(initial=...)` |

(build-background)=
## 第一步，准备基本态

`model.basic_state(source="NCEP", months=(12, 1, 2))` 用 12–2 月气候资料和地形生成冬季基本态；省略 `cncep`、`calt` 时自动定位 `python-lbm-data`。要用原版月资料或现成基本态文件时，显式传入 `cncep="..."`、`calt="..."` 或直接 `file="ncepwin.t42l20"`。注意 `cbs0` 才是积分读取的基本态，原版 `cbs` 只是格点副本，不能互换。

(build-heating)=
## 第二步，设置热源

`model.heating()` 把原版水平分布（`&nmhpr`）和垂直廓线（`&nmvpr`）合并为一次调用，并自动把 K/day 换算成 K/s。已有现成强迫文件时直接用 `model.forcing(file="f.t42.grd", case=1)`。

(replay-day1)=
## 已有原版输入文件：先跑一天

已有原版 `ncepwin.t42l20` 和 `f.t42.grd` 时，把它们放到当前目录（或改写路径），先跑一天核对流程与输出形状：

```python
from python_lbm import LBM

replay = LBM(workdir="runs/replay-day1")
replay.basic_state(file="ncepwin.t42l20")
replay.forcing(file="f.t42.grd", case=1)
day1_result = replay.run(days=1)

ds = day1_result.to_xarray()
print(ds["u"].dims, ds["u"].shape)
```

默认日平均 `u` 形状为 `(1, 20, 64, 128)`（日、气压层、纬度、经度）。注意这里使用默认阻尼且无初始扰动；如果要逐项复现某次 30 天旧试验，再按上表对齐阻尼、扩散和初值设置。

## 老用户最容易踩的 3 个坑

1. **加热单位**：`amplitude` 与理想热源接口的单位是 K/day，写入温度倾向 GRD 时换算成 K/s。已有的 GRD 文件不要再次除以 86400。
2. **积分时长**：原版 `TEND=31` 从 1 月 1 日零时算到 31 日零时，对应 `days=30`，不是 `days=31`。
3. **自适应步长**：默认 `intcal=120`（每 120 个模式分钟检查一次步长）。除非在做固定步长对照，否则不要把 `intcal` 改成 `0`，否则 40 分钟固定步长可能发散。实际步长记录在 `steps.csv`。

更多差异按[原版脚本字段映射](../reference/original-workflow.md)逐项核对。
