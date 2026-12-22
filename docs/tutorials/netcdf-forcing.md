# σ 层多变量强迫（NetCDF）

如果你的 NetCDF 文件垂直坐标已经是模式使用的 20 个 σ 层，直接使用 `model.forcing(source=..., sigma_convention=...)` 即可接入完整试验。如果垂直坐标是 `850`、`500` hPa 等气压值，请改用[气压层三维加热数据](pressure-heating.md)。

## 最简写法（已有 NetCDF 文件）

```python
from python_lbm import LBM

model = LBM(workdir="scratch/netcdf-forcing/run")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.forcing(source="steady.nc", sigma_convention="model_formula")
result = model.run(days=1)

print(result.manifest["status"])
print(result.to_netcdf())
```

若已有背景文件，把 `model.basic_state(...)` 改为 `model.basic_state(file="ncepwin.t42l20")` 即可。

## 输入字段要求

| 变量 | 形状 | 物理量 | 单位 |
|---|---|---|---|
| `v` | `(sigma, lat, lon)` | 涡度倾向 | `s-2` |
| `d` | `(sigma, lat, lon)` | 散度倾向 | `s-2` |
| `t` | `(sigma, lat, lon)` | 温度倾向 | `K s-1` |
| `p` | `(lat, lon)` | 对数地面气压倾向 | `s-1` |

每个变量都应声明单位，纬度和经度应提供可核验坐标，输入不应带时间维、缺测值或 NaN。`p` 是**对数地面气压倾向**，不是地面气压本身。如果输入使用另一组 20 层 σ 值，请明确指定对应的 `sigma_convention`，两种层表不能只通过重命名坐标互换。

## 没有现成文件？生成一个最小示例

20 层 σ 值来自内置垂直层表 `SIG`（即 `model_formula` 约定，数值见[方程与垂直坐标](../science/equations.md)）：

```python
from pathlib import Path
import numpy as np
import xarray as xr
from python_lbm import TARGET_LAT, TARGET_LON
from python_lbm.vertical import SIG

work = Path("scratch/netcdf-forcing")
work.mkdir(parents=True, exist_ok=True)
shape = (20, 64, 128)

ds = xr.Dataset(
    {
        "v": (("sigma", "lat", "lon"), np.zeros(shape, dtype="f4"), {"units": "s-2"}),
        "d": (("sigma", "lat", "lon"), np.zeros(shape, dtype="f4"), {"units": "s-2"}),
        "t": (("sigma", "lat", "lon"),
              np.broadcast_to(np.arange(20, dtype="f4")[:, None, None] * 1e-9, shape).copy(),
              {"units": "K s-1"}),
        "p": (("lat", "lon"), np.zeros((64, 128), dtype="f4"), {"units": "s-1"}),
    },
    coords={
        "sigma": ("sigma", np.asarray(SIG, dtype=float), {"units": "1"}),
        "lat": ("lat", np.asarray(TARGET_LAT, dtype=float), {"units": "degrees_north"}),
        "lon": ("lon", np.asarray(TARGET_LON, dtype=float), {"units": "degrees_east"}),
    },
)
ds.to_netcdf(work / "steady.nc")
```

生成 `steady.nc` 后，直接按上面“最简写法”运行即可。该场只用于测试数据路径，不代表某个具体大气过程。

## 进阶：只检查或转换，不积分

仅在需要提前校验变量与坐标、或单独生成 `.grd` 供多次试验复用时使用：

```python
from python_lbm.sigma_forcing import inspect_forcing, convert_forcing

report = inspect_forcing("steady.nc")
print(report["valid"], report["coordinates"]["sigma_convention"])

result = convert_forcing("steady.nc", "forcing.grd")
print(result["output"], result["provenance_path"])
```

转换后会生成 `forcing.grd` 和 `forcing.grd.provenance.json`（其中 `vertical.sigma_convention` 记录垂直层约定）。强迫入口的选择依据见[强迫数据选择与准备](../user-guide/forcing.md)，变量布局与文件格式见[文件格式参考](../reference/formats.md)，完整字段见[参数参考](../reference/parameters.md)。
