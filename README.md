# python-lbm

**面向大气科学研究的 Python/C++ 线性斜压模式（Linear Baroclinic Model，LBM）。**

python-lbm 基于 Watanabe & Kimoto（2000）的 T42L20 CLASSIC 干线性斜压模式框架，可用于研究给定基本态下大气环流对加热、冷却等定常强迫的响应。通过统一的 Python 接口即可完成基本态准备、强迫生成、数值积分及结果分析。

**在线手册：<https://python-lbm.shdbl.eu.org/>**

[用户手册](https://python-lbm.shdbl.eu.org/) · [快速开始](https://python-lbm.shdbl.eu.org/getting-started/quickstart.html) · [实战示例](https://python-lbm.shdbl.eu.org/examples/index.html) · [API 参考](https://python-lbm.shdbl.eu.org/reference/api/index.html) · [数值验证](https://python-lbm.shdbl.eu.org/science/reproduction-accuracy.html) · [GitHub 仓库](https://github.com/shdbl/python-lbm)

![原版fortran LBM 与 python-lbm 的第 30 天 200 hPa 位势高度扰动对比](docs/_static/case-a-z200.png)

*两版模式使用相同的 NCEP 冬季基本态、地形和定常强迫，积分 30 天。上图为第 30 天日平均 200 hPa 位势高度扰动（m），两版模式的计算结果高度一致。*

## 主要功能

- **Python 科研接口**：通过 `LBM` 对象统一管理试验，不需要安装 Fortran 编译器。
- **C++ 原生加速**：支持 Python 与 C++ 计算后端及多线程积分。
- **T42L20 干动力模式**：使用 128 × 64 Gaussian 网格和 20 个 σ 层。
- **灵活的输入方式**：支持理想化强迫、原版 Gtool 文件以及符合要求的 NetCDF/xarray 数据。
- **配套气候数据**：内置由 NOAA 原始资料独立生成的 1958–1997 年 NCEP/NCAR 月平均气候态、地面气压和 ETOPO5 地形。
- **可复现试验流程**：支持配置保存、输入来源记录、分阶段运行、批量试验及符合条件的断点续跑。
- **科研结果输出**：支持经典 GRD、NetCDF 格式及 xarray 数据分析接口。

## 安装

支持 64 位 Windows（Python 3.9–3.12），可直接通过 pip 安装。

```bash
pip install python-lbm
```

安装后即可运行试验，所需的 Python 依赖、NCEP 气候态和地形资料会自动安装。无需另行安装原版 Fortran LBM 或下载配套气象资料。

[详细安装说明](https://python-lbm.shdbl.eu.org/getting-started/installation.html)

## 快速开始

下面使用配套 NCEP 冬季气候态，在东经 200°、北纬 10° 处施加强度为 8 K/day 的加热，积分一天。

```python
from python_lbm import LBM

model = LBM(workdir="winter_heating")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(
    lon=200,
    lat=10,
    radius=(30, 15),
    amplitude=8,
    sigma_peak=0.5,
    vdil=17,
)
model.configure(days=1)

result = model.run()
ds = result.to_xarray()
print(ds.sizes)
```

输出包含 1 天、20 个气压层、64 个纬度和 128 个经度上的扰动气象场，可进一步使用 xarray 进行绘图、统计和诊断分析。每个新试验应使用独立的工作目录。

## 实战示例

| 研究需求 | 使用指南 |
| --- | --- |
| 使用自己的基本态或强迫资料 | [自备气象资料](https://python-lbm.shdbl.eu.org/examples/data.html) |
| 改变热源位置、强度和垂直分布 | [生成强迫](https://python-lbm.shdbl.eu.org/examples/forcing.html) |
| 分析气温、风场和位势高度响应 | [结果分析](https://python-lbm.shdbl.eu.org/examples/results.html) |
| 开展敏感性试验和批量计算 | [批量试验](https://python-lbm.shdbl.eu.org/examples/batch.html) |
| 迁移已有的原版 Fortran LBM 试验 | [原版迁移指南](https://python-lbm.shdbl.eu.org/tutorials/from-zero-lbm.html) |

## 数值验证

使用相同输入和参数，已将 Python/C++ 实现与原版 Fortran LBM 的背景态生成、强迫生成、10–30 天完整积分、重启文件及气压层输出进行对照。

四组完整试验的对照结果表明，在已验证的配置下，两版模式计算出的气象场高度一致。各项误差统计及适用范围见以下验证文档。

- [原版算法数值一致性验证](https://python-lbm.shdbl.eu.org/science/reproduction-accuracy.html)
- [自制气候数据与原版配套资料的比较](https://python-lbm.shdbl.eu.org/science/bundled-data.html)
- [验证范围与证据](https://python-lbm.shdbl.eu.org/science/validation.html)

## 模型适用范围

当前版本支持固定基本态、定常强迫下的 T42L20 CLASSIC 干模式时间积分。其他空间分辨率、直接矩阵求解、完整湿物理过程和任意时间变化强迫暂未支持。设计科研试验前请阅读[已知限制](https://python-lbm.shdbl.eu.org/science/known-limitations.html)。

## 文档与开发

完整的使用教程、示例、API 说明和科学验证均可在[用户手册](https://python-lbm.shdbl.eu.org/)中查阅。源码构建和测试见[开发指南](https://python-lbm.shdbl.eu.org/contributing/development.html)。部分原版历史回归测试需要自行准备相应的参考数据。

## 引用与致谢

模式框架的原始参考文献为：

Watanabe, M., & Kimoto, M. (2000). Atmosphere-ocean thermal coupling in the North Atlantic: A positive feedback. *Quarterly Journal of the Royal Meteorological Society*, 126, 3343–3369. [DOI: 10.1002/qj.49712657017](https://doi.org/10.1002/qj.49712657017)

原版 LBM 的获取方式和相关文档见[原版模式官网](https://ccsr.aori.u-tokyo.ac.jp/~lbm/sub/lbm.html)。项目配套气候数据来源于 NOAA NCEP/NCAR Reanalysis 1 和 ETOPO5，具体数据来源、处理方法及引用见[配套数据说明](packaging/data/README.md)。

## 许可证

本项目代码采用 [MIT 许可证](LICENSE)。第三方组件的许可信息见 [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)，配套数据的来源和使用条款见[配套数据说明](packaging/data/README.md)。
