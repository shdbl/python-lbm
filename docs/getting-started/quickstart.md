# 快速开始：一天的冬季加热试验

安装 python-lbm 后，不用准备气象资料。下面的脚本用随包自带的 `python-lbm-data`（NCEP 月平均气候态和地形）生成冬季基本态，在北纬 10°、东经 200° 加热一天，再读取风场扰动响应。

## 运行试验

按[安装说明](installation.md)准备环境，把下面的代码保存为 `quickstart.py`（Windows 发行包根目录已带同名脚本）。

```python
from python_lbm import LBM

model = LBM(workdir="scratch/quickstart")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8)
result = model.run(days=1)

print("运行状态", result.manifest["status"])
print("NetCDF", result.to_netcdf())
```

运行脚本：

```powershell
python quickstart.py
```

这里省略了所有等于默认值的参数：
- `model.basic_state(source="NCEP", months=(12, 1, 2))` 自动定位 `python-lbm-data` 中的月平均气候态与地形，并推算冬季地面气压。
- `model.heating(...)` 默认 `sigma_peak=0.5, vdil=17`；`amplitude` 单位为 K/day，`radius` 为经向、纬向半宽（度）。
- `model.run(days=1)` 默认使用 40 分钟常规步长与 `intcal=120` 自适应调步，以及标准阻尼和水平/垂直扩散，**跑多天积分时也不需要手写 `time_step` 字典**。只有需要修改这些默认值时才通过 `model.configure(...)` 传入（详见[运行模式](../examples/run.md)）。

## 换成已有的基本态文件

手里已经有 `ncepwin.t42l20` 时，把脚本中 `model.basic_state(...)` 那一行换成：

```python
model.basic_state(file="ncepwin.t42l20")
```

把文件放在脚本所在目录，或写成绝对路径。记不清旧试验目录里哪个文件是基本态时，先看{ref}`如何从旧脚本找回输入文件 <find-inputs>`。

## 检查结果

状态应为 `succeeded`。默认 NetCDF 输出位于 `scratch/quickstart/integration/prediction.nc`。直接用 `result.to_xarray()`（或 `xr.open_dataset(...)`）查看变量和维度：

```powershell
python -c "import xarray as xr; ds=xr.open_dataset('scratch/quickstart/integration/prediction.nc', decode_timedelta=False); print(ds['u'].dims, ds['u'].shape); ds.close()"
```

纬向风 `u` 的形状应为 `(1, 20, 64, 128)`，分别对应一天、20 个气压层、64 个纬度和 128 个经度。输出变量是相对于基本态的扰动响应。地下气压层在文件中用 `-999` 表示缺测，`xarray` 打开时会按 `_FillValue` 自动转为 `NaN`。

如果状态不是 `succeeded`，先查看输出目录中的 `stderr.log` 和 `manifest.json`。重复运行时请换一个新的 `workdir`。

### 顺手画一张 200 hPa 位势高度扰动图

如果已安装 `matplotlib`，可以直接把第 1 天的 200 hPa 位势高度扰动存成图片：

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

- [① 生成背景态](../examples/background.md)：更换季节、做纬向平均、使用自有 ERA40/ERA5 或修改背景场。
- [② 生成强迫](../examples/forcing.md)：改变热源位置、强度和垂直形状；用自己的资料见[使用自己的资料生成强迫](../examples/data.md)。
- [③ 运行模式](../examples/run.md)：调整步长、阻尼、初值、线程、断点续跑和批处理。
- [④ 后处理与分析结果](../examples/results.md)：选择输出气压层/σ 层、区域平均、垂直剖面和画图。
