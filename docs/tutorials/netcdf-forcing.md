# σ 层多变量强迫（NetCDF）

先查看 NetCDF 文件的垂直坐标。如果数据已经位于模式使用的 20 个 σ 层，可以按本页生成积分需要的 `.grd` 文件，并选择直接积分或只转换、不积分。如果列出的是 850、500 hPa 等气压值，请改用[气压层三维加热数据](pressure-heating.md)。

把已有的背景文件放在脚本所在目录（本例写为 `ncepwin.t42l20`）；若还没有背景文件，也可把 `model.basic_state(file=...)` 改为 `model.basic_state(source="NCEP", months=(12, 1, 2))` 直接使用配套气候资料（见{ref}`准备基本态 <build-background>`）。

示例使用 xarray 创建 NetCDF 数据集。安装包默认包含 xarray 依赖。

## 输入字段

最小 CLASSIC 强迫包括以下四个变量。

| 变量 | 形状 | 物理量 | 单位 |
|---|---|---|---|
| `v` | `(sigma, lat, lon)` | 涡度倾向 | `s-2` |
| `d` | `(sigma, lat, lon)` | 散度倾向 | `s-2` |
| `t` | `(sigma, lat, lon)` | 温度倾向 | `K s-1` |
| `p` | `(lat, lon)` | 对数地面气压倾向 | `s-1` |

三维字段使用 20 层 σ 坐标。每个变量都应声明单位，纬度和经度应提供可核验坐标。输入不应带时间维、缺测值或未处理的 NaN。`p` 是对数地面气压倾向，不是地面气压本身。

## 创建最小示例

以下代码生成静态 T42 网格数据。20 层 σ 值来自内置垂直层表 `SIG`（即 `model_formula` 约定，具体数值见[方程与垂直坐标](../science/equations.md)）。

```python
from pathlib import Path

import numpy as np
import xarray as xr
from python_lbm import TARGET_LAT, TARGET_LON
from python_lbm.vertical import SIG  # 内置 20 层 σ 坐标（model_formula）

work = Path("scratch/netcdf-forcing")
work.mkdir(parents=True, exist_ok=True)
lat = np.asarray(TARGET_LAT, dtype=float)
lon = np.asarray(TARGET_LON, dtype=float)
sigma = np.asarray(SIG, dtype=float)
shape = (20, 64, 128)

ds = xr.Dataset(
    {
        "v": (("sigma", "lat", "lon"), np.zeros(shape, dtype="f4"),
              {"units": "s-2"}),
        "d": (("sigma", "lat", "lon"), np.zeros(shape, dtype="f4"),
              {"units": "s-2"}),
        "t": (("sigma", "lat", "lon"),
              np.broadcast_to(np.arange(20, dtype="f4")[:, None, None] * 1e-9, shape).copy(),
              {"units": "K s-1"}),
        "p": (("lat", "lon"), np.zeros((64, 128), dtype="f4"),
              {"units": "s-1"}),
    },
    coords={
        "sigma": ("sigma", sigma, {"units": "1"}),
        "lat": ("lat", lat, {"units": "degrees_north"}),
        "lon": ("lon", lon, {"units": "degrees_east"}),
    },
)

source = work / "steady.nc"
ds.to_netcdf(source)
```

该场只用于测试数据路径和文件写出，不代表某个大气过程。

## 转换并运行

```python
from python_lbm import LBM

model = LBM(workdir="scratch/netcdf-forcing/run")
model.basic_state(file="ncepwin.t42l20")
model.forcing(source=str(source), sigma_convention="model_formula")
model.configure(days=1)

result = model.run()
print(result.manifest["status"])
print(result.to_netcdf())
```

在脚本所在目录运行。转换器会检查字段、维度、单位、网格和 σ 层约定，再生成工作目录下的 `forcing.grd` 和记录数据来源及转换步骤的 JSON 文件。运行输出写入积分目录。

## 只转换，不积分

想先查看变量和坐标、保存强迫文件，或稍后再积分时，使用独立转换接口。它输出积分可读取的 `forcing.grd` 和记录来源、网格、单位的 `forcing.grd.provenance.json`，不运行积分。

```python
from python_lbm.sigma_forcing import inspect_forcing, convert_forcing

report = inspect_forcing("steady.nc")
print(report["valid"], report["coordinates"]["sigma_convention"])

result = convert_forcing("steady.nc", "forcing.grd")
print(result["output"], result["provenance_path"])
```

`inspect_forcing()` 只返回校验报告，不写文件；`convert_forcing()` 写出强迫文件和 provenance。需要把转换接入一次完整试验时，使用 `LBM.forcing(source=...)`，见上文“转换并运行”。命令行入口和选项见[命令行参考](../reference/cli.md)与[参数参考](../reference/parameters.md)。

## 检查结果

检查运行状态，并确认转换记录中的垂直层约定与输入一致。

```python
import json
from pathlib import Path

provenance = json.loads(
    Path("scratch/netcdf-forcing/run/forcing.grd.provenance.json")
    .read_text(encoding="utf-8")
)
print(provenance["vertical"]["sigma_convention"])
```

本例会打印 `model_formula`，表示采用模式公式计算的 20 个垂直层。如果输入使用另一组 20 层 σ 值，应明确指定相应约定。两种层表不能只通过重命名坐标互换。非 T42 全球规则网格需要显式开启重网格。单位换算也必须显式启用。

## 下一步

强迫入口的选择依据见[强迫数据选择与准备](../user-guide/forcing.md)，变量布局与文件格式见[文件格式参考](../reference/formats.md)，完整字段见[参数参考](../reference/parameters.md)。
