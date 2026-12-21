# 气压层三维加热数据

如果加热率的垂直坐标是 1000、850、500 hPa 等气压值，就从这里开始。示例用一组三维加热率演示如何插值到模式层并运行一次短试验，也给出只转换、不积分的检查办法。你可以把示例数据换成自己的 NetCDF 变量或带坐标的数组。

把已有的背景文件放在脚本所在目录（本例写为 `ncepwin.t42l20`）；若还没有背景文件，也可把 `model.basic_state(file=...)` 改为 `model.basic_state(source="NCEP", months=(12, 1, 2))` 直接使用配套气候资料（见{ref}`准备基本态 <build-background>`）。

## 输入要求

加热场应为静态三维数组，维度为气压、纬度和经度。气压坐标必须有限、为正且从大到小严格递减。坐标需带单位，温度倾向需声明单位。该接口不从时间维中选时次或求平均，因此应在运行前完成时间处理。

温度倾向可声明为 `K s-1`；若数据使用 `K/day`，设置 `unit_policy="convert"`。使用高层接口时，地面气压默认从所选基本态读取，也可以显式传入 `surface_pressure`；手动传入地面气压时，还需提供相应的压力单位和网格信息。

本例需要 `xarray` 和 `netCDF4`（两者均随默认安装提供）。

## 建立一个可运行输入

示例把气压层数据放在 T42 目标网格上，单位使用 `K/day`。源气压范围应覆盖模式各列的目标压力范围；转换不做垂直外推。

```python
import numpy as np
import xarray as xr
from python_lbm import TARGET_LAT, TARGET_LON

levels = np.array([1100., 1000., 850., 500., 200., 100., 50., 10., 1.])
lat = np.asarray(TARGET_LAT, dtype=float)
lon = np.asarray(TARGET_LON, dtype=float)
profile = 3.0 * np.exp(-((levels - 500.0) / 350.0) ** 2)
values = np.broadcast_to(profile[:, None, None], (len(levels), 64, 128))

heating = xr.DataArray(
    values,
    dims=("pressure", "lat", "lon"),
    coords={
        "pressure": ("pressure", levels, {"units": "hPa"}),
        "lat": ("lat", lat, {"units": "degrees_north"}),
        "lon": ("lon", lon, {"units": "degrees_east"}),
    },
    attrs={"units": "K/day"},
)
```

检查 `heating.dims`、`heating.shape`、气压层顺序和 `heating.attrs["units"]`。真实资料应保留数据来源、符号约定和时间平均方法，避免把不同物理定义的温度倾向混为一类。

## 转换并积分

最常见的做法是把带坐标的 xarray `DataArray` 交给 `LBM.heating()`，将转换接入完整工作流。

```python
from python_lbm import LBM

model = LBM(workdir="scratch/pressure-heating")
model.basic_state(file="ncepwin.t42l20")
model.heating(
    data=heating,
    vertical="pressure",
    unit_policy="convert",
)
model.configure(days=1)

result = model.run()
print(result.manifest["status"])
print(result.to_netcdf())
```

在脚本所在目录运行。`unit_policy="convert"` 允许将兼容单位换算为规范单位。若要求输入单位已经是 `K s-1`，可使用严格单位策略。

转换将气压层加热插值到固定的 `classic_sig20` 垂直层表，在对数气压坐标中线性计算，不做外推或守恒缩放。输入气压层必须覆盖目标压力范围。若传入 NumPy 数组，应一并提供坐标及其单位信息。转换约定和高级选项见[参数参考](../reference/parameters.md)。

## 只转换，不积分

想先检查插值后的加热场或保存强迫文件、稍后再积分时，直接用底层函数。`pressure_heating()` 返回可检查的强迫数据对象，`convert_pressure_heating()` 写出 GRD 和记录转换设置的 JSON 文件。

```python
from python_lbm.pressure_heating import pressure_heating, convert_pressure_heating

dataset = pressure_heating(
    heating,
    basic_state="path/to/basic-state.gt3",
    unit_policy="convert",
)
report = convert_pressure_heating(
    heating,
    "forcing.grd",
    basic_state="path/to/basic-state.gt3",
    unit_policy="convert",
)
```

两者都从 `basic_state` 指向的背景文件读取地面气压。若手动传入 `surface_pressure`，还需提供相应的压力单位和网格信息。低层入口默认使用严格单位策略且不重网格；需要转换单位或处理非 T42 全球网格时，应显式设置相应选项。字段和选项见[参数参考](../reference/parameters.md)。

## 检查转换结果

状态应为 `succeeded`。工作目录中的 `forcing.grd` 是积分使用的经典强迫文件，同目录的 `forcing.grd.provenance.json` 记录输入来源和转换设置。积分输出目录中的 `prediction.nc` 包含气压层扰动响应。

```python
import json
from pathlib import Path

work = Path("scratch/pressure-heating")
provenance = json.loads(
    (work / "forcing.grd.provenance.json").read_text(encoding="utf-8")
)
print(provenance["user_metadata"]["pressure_heating"]["target_sigma"])
```

如果输入层没有覆盖转换目标压力，程序会拒绝转换。遇到该错误时应先核对数据的气压范围和地面气压，不要用外推结果代替缺失的垂直信息。

## 排查

| 现象 | 检查项 |
|---|---|
| 单位不兼容 | 检查温度倾向单位，并确认是否需要 `unit_policy="convert"` |
| 维度或坐标错误 | 确认输入静态、维度次序清楚，气压坐标递减且单位已声明 |
| 目标压力超出输入范围 | 扩展输入气压层范围或检查地面气压来源；转换不会外推 |
| 网格不匹配 | 核对 T42 目标坐标；确认源网格全球覆盖后再启用重网格 |

## 下一步

如果数据已位于模式的 20 个 σ 层，改用[σ 层多变量强迫（NetCDF）](netcdf-forcing.md)。比较不同热源位置时，见[受控对比试验：改变热源纬度](first-experiment.md)。

强迫入口的选择依据见[强迫数据选择与准备](../user-guide/forcing.md)，完整字段和限制见[参数参考](../reference/parameters.md)。
