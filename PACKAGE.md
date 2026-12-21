# python-lbm

面向大气科学研究的 Python/C++ 线性斜压模式（LBM）。基于 Watanabe & Kimoto（2000）的 T42L20 CLASSIC 干动力框架，用于给定基本态下的定常强迫响应试验。

## 安装

支持 64 位 Windows 的 CPython 3.9–3.12。

```powershell
python -m pip install python-lbm
python -m python_lbm native check
```

C++ 加速需要 AVX2 和 FMA3；无法加载原生扩展时，自动后端使用 Python。安装时会自动安装 `python-lbm-data` 配套包及所需依赖。

## 快速开始

```python
from python_lbm import LBM

model = LBM(workdir="experiment_01")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8, sigma_peak=0.5, vdil=17)
model.configure(days=1)
result = model.run()
print(result.to_xarray())
```

配套数据包括独立重建的 1958–1997 年 NCEP/NCAR 月平均气候态、地面气压和 ETOPO5 地形。也可以通过 `model.basic_state(file="ncepwin.t42l20")` 使用已有的 T42L20 Gtool/NetCDF 基本态。支持 GRD、NetCDF 和 xarray 结果输出。

当前版本支持固定基本态、定常强迫下的 T42L20 CLASSIC 干模式时间积分，直接矩阵求解和完整湿物理暂未支持。

## 许可证

项目代码采用 MIT 许可证，第三方组件和配套数据的来源及使用条款见发行包内的许可与数据说明。
