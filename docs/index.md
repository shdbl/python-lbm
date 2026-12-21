# python-lbm 用户手册

python-lbm 是面向 64 位 Windows（Python 3.9–3.12）的线性斜压模式 Python 库。你可以用它设置热源，计算大气环流的响应，再用 xarray 读取结果。Linux / macOS 暂未官方支持或验证。

## 你用过原版 Fortran LBM 吗？

::::{container} lbm-paths

:::{container} lbm-start

**没用过**

跟着教程运行自带脚本，看看热源从赤道移到北纬 20° 后，气温怎样变化。无需准备资料或写代码。

[画出第一张图 →](getting-started/first-map.md)

:::

:::{container} lbm-start

**用过**

对照原版参数，用 Python 跑一次 30 天的加热试验，再比较两版的环流响应图和数值误差。

[从原版 LBM 到 python-lbm →](tutorials/from-zero-lbm.md)

:::
::::

[Windows 安装](getting-started/installation.md) · [实战示例集](examples/index.md) · [Python API](reference/api/index.md)

## 按任务直达

| 你的情况 | 从这里开始 |
|---|---|
| 还没装环境 | [Windows 安装](getting-started/installation.md) |
| 零数据、想用理想背景快速画出第一张图 | [第一次运行（`first_map.py`）](getting-started/first-map.md) |
| 没有数据，想直接跑 1 天真实冬季大气试验 | [快速开始（`quickstart.py`）](getting-started/quickstart.md) |
| 已有原版 `ncepwin.t42l20` 等文件，想对照迁移 | [从原版 LBM 到 python-lbm（`winter.py` / `replay.py`）](tutorials/from-zero-lbm.md) |
| 记不清旧试验目录里哪个文件是基本态或强迫 | {ref}`从运行脚本找出需要的文件 <find-inputs>` |
| 遇到报错或画图异常 | [常见报错与排错](user-guide/faq.md) |
| 想亲手改一遍试验设置 | [准备背景态](examples/background.md) · [生成强迫](examples/forcing.md) · [使用自己的资料](examples/data.md) · [积分与输出](examples/run.md) · [分析结果](examples/results.md) · [管理多组试验](examples/batch.md) · [综合实例](examples/combined.md) |
| 已有三维加热率 | 气压层数据用[气压层三维加热数据](tutorials/pressure-heating.md)，σ 层数据用[σ 层多变量强迫（NetCDF）](tutorials/netcdf-forcing.md) |
| 想比较赤道和北纬 20° 加热对高空环流的影响 | [受控对比试验](tutorials/first-experiment.md) · [比较试验与物理诊断](examples/comparisons.md) |
| 想查参数、文件格式、命令行或写配置文件 | [参数参考](reference/parameters.md) · [文件格式](reference/formats.md) · [命令行](reference/cli.md) · [YAML 配置与批处理](how-to/run-t42l20.md) |

`python_lbm` 随包安装配套数据包 `python-lbm-data`（Windows 发行包也在 `data/` 目录提供副本），含自制的 NCEP 1958–1997 气候态、地面气压和地形，在任意目录都能生成真实季节背景。[配套数据与分发说明](getting-started/data-distribution.md) · [与原版的误差对比](science/bundled-data.md)

## 与原版 Fortran 的精度对照

![E01 A 第 30 天的 200 hPa 位势高度扰动，左列原版 Fortran，右列 python-lbm，共用色标。](_static/case-a-z200.png)

独立对照个例 **E01 A** 第 30 天的 200 hPa 位势高度扰动场，相对 L2 误差为 **3.06 × 10⁻⁸%**。这个数值只对应图中这一层的日平均场。

{ref}`查看四组场的完整对照图 <day30-maps>` · {ref}`查看各变量误差 <day30-fields>` · [更多试验的误差统计](science/reproduction-accuracy.md) · [自制数据与原版的误差](science/bundled-data.md)

## 安装与快速检查

使用 Windows 64 位 Python 3.9–3.12。在 PowerShell 中运行下面的安装命令：

```powershell
python -m pip install python-lbm
```

安装完成后可运行下面的命令检查版本、网格与配套数据：

```powershell
python -c "import python_lbm as lbm, xarray; print(lbm.__version__, lbm.TARGET_LAT.size, lbm.TARGET_LON.size)"
python -m python_lbm data verify
```

[安装遇到问题？](getting-started/installation.md)

## 支持范围与耗时

当前版本支持 T42L20 CLASSIC 干模式时间积分。其他分辨率、直接矩阵求解、完整湿物理和随时间任意变化的强迫暂不支持。旧脚本中的设置需要{ref}`逐项转成 Python 参数 <find-inputs>`。详见[已知限制](science/known-limitations.md)。

在 Intel Core Ultra 9 185H 上，一次 30 天、1772 步的试验使用 8 线程加速约需 49 秒。实际耗时随电脑和积分步数变化。[查看计算方式和线程设置](how-to/use-cpp-backend.md)

python-lbm 是依据 Watanabe & Kimoto（2000）线性斜压模式框架开发的独立实现，与原版的程序对应关系见[动力方程](science/equations.md)和[原版过程索引](science/fortran-map.md)。项目代码采用 {download}`MIT 许可证 <../LICENSE>`，第三方组件及配套数据适用各自的许可与使用条款。

```{toctree}
:hidden:
:maxdepth: 2
:caption: 快速上手

getting-started/installation
第一次用 LBM <getting-started/first-map>
getting-started/quickstart
从原版 LBM 到 python-lbm <tutorials/from-zero-lbm>
user-guide/concepts
getting-started/data-distribution
getting-started/project-structure
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: 实战示例集

examples/index
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: 专题使用指南

user-guide/forcing
tutorials/pressure-heating
tutorials/netcdf-forcing
tutorials/first-experiment
user-guide/calendar-and-time
user-guide/history-and-output
how-to/use-cpp-backend
how-to/run-t42l20
user-guide/faq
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
:caption: 技术参考与项目信息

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
