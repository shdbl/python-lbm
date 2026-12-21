# 快速开始：一天的冬季加热试验

安装 python-lbm 后，不用准备气象资料。下面的脚本用配套数据包 `python-lbm-data` 中的 NCEP 月平均气候态和地形生成冬季基本态，在北纬 10°、东经 200° 加热一天，再读取风场的扰动响应。

## 运行试验

按[安装说明](installation.md)准备环境，把下面的代码保存为 `quickstart.py`（Windows 发行包根目录已带同名脚本）。

```python
from python_lbm import LBM

model = LBM(workdir="scratch/quickstart")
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
print("运行状态", result.manifest["status"])
print("NetCDF", result.to_netcdf())
```

运行脚本。

```powershell
python quickstart.py
```

`model.basic_state(source="NCEP", months=(12, 1, 2))` 读取 12、1、2 月平均气候态并推算冬季地面气压，省略 `cncep`、`calt` 时自动定位 `python-lbm-data` 中的月平均资料与地形。`amplitude` 单位为 K/day；`radius` 为经向、纬向半宽（度）；`sigma_peak=0.5` 将加热中心放在 σ = 0.5 附近。上面使用默认积分步长设置，与首页示例保持一致；跑多天长期积分时建议显式保留自适应调步（如 `time_step={"delt": 40, "tunit": "MIN", "inistp": 2, "intcal": 120}`），详情见[从原版 LBM 到 python-lbm](../tutorials/from-zero-lbm.md)和[强迫数据选择与准备](../user-guide/forcing.md)。

## 换成已有的基本态文件

手里已经有 `ncepwin.t42l20` 时，把脚本中 `model.basic_state(...)` 那一行换成：

```python
model.basic_state(file="ncepwin.t42l20")
```

把文件放在脚本所在目录，或写成绝对路径。相对路径按 Python 进程的当前目录解析。记不清文件名时，先看{ref}`如何从旧脚本找回输入文件 <find-inputs>`。

## 检查结果

状态应为 `succeeded`。默认 NetCDF 输出位于 `scratch/quickstart/integration/prediction.nc`，配有 `xarray` 和 `netCDF4` 时可直接检查变量和维度：

```powershell
python -c "import xarray as xr; ds=xr.open_dataset('scratch/quickstart/integration/prediction.nc', decode_timedelta=False); print(ds['u'].dims, ds['u'].shape); ds.close()"
```

纬向风 `u` 的形状应为 `(1, 20, 64, 128)`，分别对应一天、20 个气压层、64 个纬度和 128 个经度。输出变量是相对于基本态的扰动响应。地下气压层可能用 `-999` 表示缺测，分析前应屏蔽该值。

如果状态不是 `succeeded`，先查看输出目录中的 `stderr.log` 和 `manifest.json`。重复运行时请换一个新的 `workdir`。

### 顺手画一张 200 hPa 位势高度扰动图

如果已安装 `matplotlib`，可以直接把第 1 天的 200 hPa 位势高度扰动存成图片（`xarray` 默认会按 `_FillValue = -999` 自动将地下缺测转为 `NaN`）：

```python
import matplotlib.pyplot as plt
import xarray as xr

with xr.open_dataset("scratch/quickstart/integration/prediction.nc", decode_timedelta=False) as ds:
    z200 = ds["z"].sel(lev=200).isel(day=0)

    fig, ax = plt.subplots(figsize=(8, 4))
    z200.plot(ax=ax, cmap="RdBu_r", add_colorbar=True)
    ax.set_title("Day 1 200 hPa Z perturbation (m)")
    fig.savefig("scratch/quickstart/z200.png", dpi=150, bbox_inches="tight")
```

## 下一步

- [实战示例集](../examples/index.md)：逐个练习背景态、强迫、积分、结果分析和批处理。
- [受控对比试验：改变热源纬度](../tutorials/first-experiment.md)：控制变量，比较不同热源纬度的响应。
- [气压层三维加热数据](../tutorials/pressure-heating.md)与[σ 层多变量强迫（NetCDF）](../tutorials/netcdf-forcing.md)：用自己的三维资料生成强迫。
- [管理多组试验](../examples/batch.md)：用 Python 循环、YAML 和 JSON 批量运行。
