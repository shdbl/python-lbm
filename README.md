# python-lbm

**面向大气科学研究的 Python/C++ 线性斜压模式（Linear Baroclinic Model，LBM）。**

[![PyPI](https://img.shields.io/pypi/v/python-lbm.svg)](https://pypi.org/project/python-lbm/)
[![Python](https://img.shields.io/badge/python-3.9%E2%80%933.12-blue.svg)](https://python-lbm.shdbl.eu.org/getting-started/installation.html)
[![Platform](https://img.shields.io/badge/platform-Windows%20x64-0078D6.svg)](https://python-lbm.shdbl.eu.org/getting-started/installation.html)
[![Docs](https://img.shields.io/badge/docs-online-00675f.svg)](https://python-lbm.shdbl.eu.org/)
[![CI](https://github.com/shdbl/python-lbm/actions/workflows/ci.yml/badge.svg)](https://github.com/shdbl/python-lbm/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

基于 Watanabe & Kimoto（2000）的 T42L20 CLASSIC 干线性斜压模式框架，**同时提供统一的 Python 脚本接口与本地交互式三维模拟控制台**，完成**生成背景态 → 生成强迫 → 运行模式 → 后处理**四步流程，无需安装 Fortran 编译器。

[用户手册](https://python-lbm.shdbl.eu.org/) · [一页速查卡](https://python-lbm.shdbl.eu.org/user-guide/cheatsheet.html) · [快速开始](https://python-lbm.shdbl.eu.org/getting-started/quickstart.html) · [API 参考](https://python-lbm.shdbl.eu.org/reference/api/index.html) · [数值验证](https://python-lbm.shdbl.eu.org/science/reproduction-accuracy.html)

![原版 Fortran LBM 与 python-lbm 的第 30 天 200 hPa 位势高度扰动对比](docs/_static/case-a-z200.png)

*使用相同的 NCEP 冬季基本态、地形和定常强迫积分 30 天。上图为第 30 天日平均 200 hPa 位势高度扰动（m），相对 L2 误差为 3.06 × 10⁻⁸%。*

## 主要特性

- **双工作流（Python 脚本 + 交互式控制台）**：既支持 `LBM` Python API 做科研脚本与批处理，也自带离线本地 Web 三维模拟控制台（`python-lbm studio` 一行启动），支持地图选点、垂直廓线实时预览、多气压层球面可视化与试验档案管理。
- **C++ 多线程加速 + 高精度复现**：默认开启自适应调步，与原版 Fortran LBM 的 30 天 200 hPa 位势高度扰动误差在 3.06 × 10⁻⁸% 量级。
- **内置配套气候数据**：安装时自动带上由 NOAA 原始资料独立重建的 1958–1997 年 NCEP/NCAR 月平均气候态、地面气压和 ETOPO5 地形。
- **多种强迫与背景输入**：支持理想热源、二维加热场、三维气压层加热、σ 层多变量强迫及原版 Gtool/GRD 文件。
- **科研友好输出**：直接导出 NetCDF / xarray 与经典 GRD，自动记录配置和输入来源，支持分步运行、批处理与断点续跑。

## 安装

支持 64 位 Windows（Python 3.9–3.12）：

```bash
pip install python-lbm
```

安装后即可直接运行试验，无需另行下载气候态或地形资料。详见[详细安装说明](https://python-lbm.shdbl.eu.org/getting-started/installation.html)。

## 快速开始

下面使用配套 NCEP 冬季气候态，在东经 200°、北纬 10° 处施加 8 K/day 的局地加热并积分 1 天（其余参数全部使用默认值）：

```python
from python_lbm import LBM

model = LBM(workdir="winter_heating")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8)
result = model.run(days=1)

ds = result.to_xarray()
print(ds.sizes)  # {'day': 1, 'lev': 20, 'lat': 64, 'lon': 128}
```

输出为相对于基本态的气象场扰动（包含 `psi`、`chi`、`u`、`v`、`w`、`t`、`z`、`p`），可直接用 `xarray` 分析和绘图。每次新试验请使用独立的工作目录。

## python-lbm 模拟控制台

除了编写 Python 脚本外，`python-lbm` 还内置了本地离线交互式三维模拟控制台。安装后一行命令即可启动并自动打开浏览器：

```bash
python-lbm studio
```

也可在源码目录双击 [python-lbm.cmd](python-lbm.cmd)，或执行 `python -m python_lbm.studio --open --example`（首次运行会在空的 `studio-runs/` 中生成 15 天西太平洋加热示例）。页面离线运行，支持球面地图选点、垂直廓线实时预览、200/500/850 hPa 等多气压层切换、试验档案管理与 NetCDF 导出；已有命令行试验也可通过 `--watch` 只读接入逐日结果。

![python-lbm 交互式模拟控制台界面](docs/_static/studio-home.png)

[控制台使用说明](docs/studio.md)

## 与原版 Fortran LBM 的四步对应

| 原版步骤 | 对应原版程序 | `python-lbm` 写法 |
| --- | --- | --- |
| ① 生成背景态 | `ncepsbs` | `model.basic_state(...)` |
| ② 生成强迫 | `mkfrcng` | `model.heating(...)` / `model.real_heating(...)` / `model.forcing(...)` |
| ③ 运行模式 | `tintgr` | `model.run(days=30)`（可配合 `model.configure(...)`） |
| ④ 后处理 | `gt2gr` + CDO | `result.to_xarray()` / `result.to_netcdf()` |

## 文档导航

| 板块 | 链接 |
| --- | --- |
| **一页速查卡（Cheat Sheet）** | [常用写法、默认值与单位速查](https://python-lbm.shdbl.eu.org/user-guide/cheatsheet.html) |
| **① 生成背景态** | [准备与修改背景态](https://python-lbm.shdbl.eu.org/examples/background.html) |
| **② 生成强迫** | [理想热源强迫](https://python-lbm.shdbl.eu.org/examples/forcing.html) · [自备资料强迫](https://python-lbm.shdbl.eu.org/examples/data.html) · [气压层三维加热](https://python-lbm.shdbl.eu.org/tutorials/pressure-heating.html) |
| **③ 运行模式** | [积分设置与运行](https://python-lbm.shdbl.eu.org/examples/run.html) · [批量试验](https://python-lbm.shdbl.eu.org/examples/batch.html) |
| **④ 后处理** | [结果分析与输出](https://python-lbm.shdbl.eu.org/examples/results.html) · [综合实例](https://python-lbm.shdbl.eu.org/examples/combined.html) |
| **原版迁移** | [从原版 LBM 到 python-lbm](https://python-lbm.shdbl.eu.org/tutorials/from-zero-lbm.html) |

## 数值验证与适用范围

已将背景态生成、强迫生成、10–30 天完整积分、重启文件及气压层输出与原版 Fortran LBM 逐项对照，详细误差统计见：[算法数值一致性验证](https://python-lbm.shdbl.eu.org/science/reproduction-accuracy.html) · [自制气候数据对比](https://python-lbm.shdbl.eu.org/science/bundled-data.html) · [验证范围与证据](https://python-lbm.shdbl.eu.org/science/validation.html)。

当前版本支持固定基本态、定常强迫下的 T42L20 CLASSIC 干模式时间积分；其他分辨率、直接矩阵求解、完整湿物理和随时间任意变化的强迫暂未支持，详见[已知限制](https://python-lbm.shdbl.eu.org/science/known-limitations.html)。

## 引用与许可证

模式框架的原始参考文献：

Watanabe, M., & Kimoto, M. (2000). Atmosphere-ocean thermal coupling in the North Atlantic: A positive feedback. *Quarterly Journal of the Royal Meteorological Society*, 126, 3343–3369. [DOI: 10.1002/qj.49712657017](https://doi.org/10.1002/qj.49712657017)

原版 LBM 获取方式见[原版模式官网](https://ccsr.aori.u-tokyo.ac.jp/~lbm/sub/lbm.html)。配套气候数据来源于 NOAA NCEP/NCAR Reanalysis 1 和 ETOPO5，来源与处理说明见[配套数据说明](packaging/data/README.md)。

本项目代码采用 [MIT 许可证](LICENSE)，第三方组件许可信息见 [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)。
