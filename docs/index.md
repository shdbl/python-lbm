# python-lbm 用户手册

python-lbm 是面向 64 位 Windows（Python 3.9–3.12）的线性斜压模式（LBM）Python 库。无需安装 Fortran 编译器，也不用手动准备气候资料，直接用 Python 即可完成**生成背景态 → 生成强迫 → 运行模式 → 后处理**四步流程。Linux / macOS 暂未官方支持或验证。

## 你用过原版 Fortran LBM 吗？

::::{container} lbm-paths

:::{container} lbm-start

**没用过**

跟着教程运行自带脚本，看看热源从赤道移到北纬 20° 后气温怎样变化。无需准备资料或写代码。

[画出第一张图 →](getting-started/first-map.md)

:::

:::{container} lbm-start

**用过**

对照原版参数，用 Python 跑一次 30 天加热试验，再比较两版的环流响应图和数值误差。

[从原版 LBM 到 python-lbm →](tutorials/from-zero-lbm.md)

:::
::::

## 最简示例（日常只需要这几行）

安装后随包自带 `python-lbm-data`（NCEP 1958–1997 月气候态、地面气压和地形）。在任意目录运行下面这段代码即可完成一次冬季加热试验：

```python
from python_lbm import LBM

model = LBM(workdir="runs/winter_heating")
model.basic_state(source="NCEP", months=(12, 1, 2))              # ① 生成背景态
model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8)     # ② 生成强迫
result = model.run(days=30)                                      # ③ 运行模式（已默认自适应调步与标准阻尼）
ds = result.to_xarray()                                          # ④ 后处理（返回扰动响应 Dataset）
```

> 默认已启用 `intcal=120` 自适应步长、标准阻尼/扩散、`sigma_peak=0.5, vdil=17` 和气压层 NetCDF 输出。**只有在你想改动某项设置时，才需要显式传入对应参数。**

## 按 LBM 四步流程查阅

![python-lbm 四步工作流：生成背景态 → 生成强迫 → 运行模式 → 后处理](_static/lbm-workflow.svg)

整个手册按原版 LBM 的四个步骤组织，每个板块都先给出**最简推荐写法**，再列出不同输入源和**可选参数**。日常查用法也可以直接打开[一页速查卡（Cheat Sheet）](user-guide/cheatsheet.md)。

### ① 生成背景态（对应原版 `ncepsbs`）

使用 `model.basic_state(...)` 准备风、温度、湿度和地面气压背景场。

| 你想做什么 | 从这里开始 |
|---|---|
| 用自带 NCEP 气候态、切换季节或做纬向平均 | [生成背景态（含可选参数）](examples/background.md) |
| 使用已有的 `ncepwin.t42l20`、ERA40 或自备 ERA5 资料 | [生成背景态 → 其他来源](examples/background.md) |
| 检查、修改并保存背景场，或转换 Gtool / NetCDF 格式 | [生成背景态 → 查看与修改](examples/background.md) |

### ② 生成强迫（对应原版 `mkfrcng`）

先按数据形态选一个入口，大多数场景只需一行调用：

| 强迫类型 | 推荐入口 | 详情 |
|---|---|---|
| 理想化局地加热 / 冷却 | `model.heating(lon=..., lat=..., radius=..., amplitude=...)` | [生成强迫（含可选参数）](examples/forcing.md) |
| 自备二维加热场（NumPy / xarray / NetCDF） | `model.real_heating(...)` | [使用自己的资料生成强迫](examples/data.md) |
| 自备气压层三维加热数据 | `model.heating(data=..., vertical="pressure")` | [气压层三维加热数据](tutorials/pressure-heating.md) |
| 自备 σ 层多变量强迫或已有 GRD | `model.forcing(source=...)` / `model.forcing(file=...)` | [σ 层多变量强迫](tutorials/netcdf-forcing.md) · [强迫入口选择](user-guide/forcing.md) |

### ③ 运行模式（对应原版 `tintgr`）

默认配置已对齐原版常用设定（30 天、40 分钟常规步长、`intcal=120` 自适应调步、标准阻尼与扩散、`backend="auto"`）。

| 你想做什么 | 从这里开始 |
|---|---|
| 设置积分天数、时间步长、阻尼、初值、无强迫对照 | [运行模式（含可选参数）](examples/run.md) |
| 了解 C++ 多线程加速与耗时 | [计算后端与 C++ 多线程](how-to/use-cpp-backend.md) |
| 使用 YAML/JSON 配置或并行跑多组试验 | [管理多组试验](examples/batch.md) · [YAML 配置与批处理](how-to/run-t42l20.md) |
| 理解积分日期、日历与断点续跑 | [积分时长与日历](user-guide/calendar-and-time.md) · [输出文件与断点续跑](user-guide/history-and-output.md) |

### ④ 后处理（对应原版 `gt2gr`）

积分结果默认保存为气压层 NetCDF（变量是**相对基本态的扰动**，地下缺测为 `-999`，xarray 打开时会自动转为 `NaN`）。

| 你想做什么 | 从这里开始 |
|---|---|
| 选择输出气压层、σ 层或双层次输出 | [后处理与分析结果](examples/results.md) |
| 用 xarray 选变量/区域/时段、求平均和画图 | [后处理与分析结果](examples/results.md) |
| 查看完整多步脚本 | [综合实例](examples/combined.md) |
| 对比不同试验并做物理诊断 | [受控对比试验](tutorials/first-experiment.md) · [比较试验与物理诊断](examples/comparisons.md) |

---

## 安装与快速检查

使用 Windows 64 位 Python 3.9–3.12。在 PowerShell 中运行：

```powershell
python -m pip install python-lbm
```

可选运行以下命令检查版本、网格与配套数据：

```powershell
python -c "import python_lbm as lbm, xarray; print(lbm.__version__, lbm.TARGET_LAT.size, lbm.TARGET_LON.size)"
python -m python_lbm data verify
```

[详细安装说明与离线 ZIP 安装](getting-started/installation.md) · [配套数据与分发说明](getting-started/data-distribution.md) · [常见报错与排错](user-guide/faq.md)

## 与原版 Fortran 的精度对照

![NCEP 冬季基本态定常加热试验第 30 天的 200 hPa 位势高度扰动，左列原版 Fortran，右列 python-lbm，共用色标。](_static/case-a-z200.png)

在 NCEP 冬季基本态定常加热 30 天对照试验中，第 30 天 200 hPa 位势高度扰动场的相对 L2 误差为 **3.06 × 10⁻⁸%**（仅对应图中这一层的日平均场）。

{ref}`查看四组场的完整对照图 <day30-maps>` · {ref}`查看各变量误差 <day30-fields>` · [更多试验的误差统计](science/reproduction-accuracy.md) · [自制数据与原版的误差](science/bundled-data.md)

## 支持范围与耗时

当前版本支持 T42L20 CLASSIC 干模式时间积分。其他分辨率、直接矩阵求解、完整湿物理和随时间任意变化的强迫暂未支持。详见[已知限制](science/known-limitations.md)。

在 Intel Core Ultra 9 185H 上，一次 30 天、1772 步的试验使用 8 线程加速约需 49 秒，实际耗时随电脑和积分步数变化。[查看计算方式和线程设置](how-to/use-cpp-backend.md)

python-lbm 是依据 Watanabe & Kimoto（2000）线性斜压模式框架开发的独立实现，与原版的程序对应关系见[动力方程](science/equations.md)和[原版过程索引](science/fortran-map.md)。项目代码采用 {download}`MIT 许可证 <../LICENSE>`，第三方组件及配套数据适用各自的许可与使用条款。

```{toctree}
:hidden:
:maxdepth: 2
:caption: 快速上手

getting-started/installation
第一次用 LBM <getting-started/first-map>
getting-started/quickstart
studio
从原版 LBM 到 python-lbm <tutorials/from-zero-lbm>
user-guide/cheatsheet
user-guide/concepts
getting-started/data-distribution
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: ① 生成背景态

examples/background
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: ② 生成强迫

examples/forcing
examples/data
tutorials/pressure-heating
tutorials/netcdf-forcing
user-guide/forcing
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: ③ 运行模式

examples/run
how-to/use-cpp-backend
user-guide/calendar-and-time
examples/batch
how-to/run-t42l20
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: ④ 后处理与分析

examples/results
examples/combined
examples/comparisons
tutorials/first-experiment
user-guide/history-and-output
examples/index
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: 科学原理与验证

science/equations
science/fortran-map
science/validation
science/reproduction-accuracy
science/bundled-data
science/known-limitations
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: 技术参考与排错

user-guide/faq
getting-started/project-structure
reference/parameters
reference/formats
reference/cli
reference/api/index
reference/original-workflow
tutorials/original-workflow-source
glossary
release-notes
contributing/development
```
