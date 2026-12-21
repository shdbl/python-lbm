# 受控对比试验：改变热源纬度

把热源从赤道移到北纬 20°，第 5 天 200 hPa 位势高度如何变化？本例保持背景大气、加热强度和积分参数不变，只改热源纬度，并在后半段演示用 Python 循环批量扫描纬度及检查结果。

## 准备

把现成背景文件 `ncepwin.t42l20` 放在当前目录（文件名不同时修改下方的 `file=` 路径）。还没有现成背景文件时，直接把 `model.basic_state(file="ncepwin.t42l20")` 改为 `model.basic_state(source="NCEP", months=(12, 1, 2))`（自动使用内置 `python-lbm-data`），或查看{ref}`怎样从旧脚本找到它 <find-inputs>`。

下面脚本会创建 `scratch/exp-equator` 和 `scratch/exp-north`。运行前确认这两个目录尚不存在。

## 运行一组受控比较

保存为 `compare_heating.py`，然后在背景文件所在目录运行。

```python
from python_lbm import LBM, Result


def run_case(workdir, latitude) -> Result:
    model = LBM(workdir=workdir)
    model.basic_state(file="ncepwin.t42l20")
    model.heating(
        lon=200,
        lat=latitude,
        radius=(30, 15),
        amplitude=5,
        sigma_peak=0.5,
        vdil=17,
    )
    model.configure(
        days=5,
        time_step={"delt": 40, "tunit": "MIN", "intcal": 120},
    )
    return model.run()


equatorial = run_case("scratch/exp-equator", latitude=0)
north = run_case("scratch/exp-north", latitude=20)

for name, result in (("equator", equatorial), ("north", north)):
    result: Result
    print(name, result.manifest["status"], result.to_netcdf())
```

```powershell
python compare_heating.py
```

两次运行应分别报告 `succeeded`。这段代码把试验设置直接写在 Python 函数中，便于读者看到每次运行改变了什么。要一次比较更多纬度，见下文“循环运行更多纬度”；若运行中断，可从[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)了解续跑条件。

## 读取并比较响应

结果文件位于各自的 `integration/prediction.nc`。下面读取第 5 天 200 hPa 的位势高度扰动，并计算两次运行的差值范围。

```python
import numpy as np
from netCDF4 import Dataset


def read_z(path):
    with Dataset(path) as ds:
        levels = ds["lev"][:]
        level_index = int(np.where(levels == 200)[0][0])
        field = ds["z"][4, level_index, :, :]
        return np.ma.masked_equal(field, -999.0)


equator = read_z("scratch/exp-equator/integration/prediction.nc")
north = read_z("scratch/exp-north/integration/prediction.nc")
difference = north - equator
print("北移强迫减赤道强迫的 z 响应范围:", difference.min(), difference.max(), "m")
```

`z` 是位势高度扰动，单位为米。这个差值回答的是“在此示例配置下，改变强迫纬度后，响应场如何变化”。它不能单独证明某种机制，也不应外推到其他基本态、强迫或积分时长。要评价科学结果，需要依据研究问题选取诊断量，并与独立基准或已有文献比较。

## 循环运行更多纬度

只改变热源纬度时，可以在 Python 循环中重复调用同一套 API。下面三组试验按顺序运行，各用一个新目录。

```python
from python_lbm import LBM

for lat in (0, 20, 40):
    model = LBM(workdir=f"runs/lat-{lat}")
    model.basic_state(file="ncepwin.t42l20")
    model.heating(lon=200, lat=lat, radius=(30, 15), amplitude=5)
    model.configure(days=1)
    result = model.run()
    print(lat, result.manifest["status"], result.to_netcdf())
```

增加纬度只需改动 `(0, 20, 40)`。如果同时改变加热强度，请在工作目录名中也加入强度，避免两组试验写入相同位置。需要同时调度多个作业时，参阅[YAML 配置与多任务批处理](../how-to/run-t42l20.md)。

## 检查单次运行

在循环中的 `model.run()` 之前，可以用 `model.inspect()["integration"]` 核对积分天数和步长，再调用 `model.validate()` 检查输入与新输出目录。运行后用 `model.status()["progress"]["completed_days"]` 查看已完成的天数。

下次打开 Python 时，无需重新运行模式。

```python
from python_lbm import Result

result = Result.open("runs/lat-0")
print(result.paths())
print(result.heating_report())
```

成功运行通常会产生 `dayNN.npz`、`result.grd` 和 `prediction.nc`。前者保留模式原生 σ 层日状态，后两者分别用于 GRD 兼容输出和气压层分析。变量维度、单位、缺测处理及 `manifest` 字段见[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)和[文件格式参考](../reference/formats.md)。

读取 NetCDF 时也可直接使用 `netCDF4` 或 `xarray`（两者均随安装包默认安装）。

```python
with result.open_xarray() as ds:
    print(ds["u"].dims, ds["u"].shape)
```

输出变量是相对于基本态的扰动。检查到有限数值或成功状态，只能说明程序完成了运行检查，不能替代研究所需的物理诊断和独立验证。

## 关键约定

- `basic_state` 指定线性化背景，`heating` 设置定常理想热强迫。
- `days` 控制积分时长。`time_step` 中的 `delt` 与 `tunit` 给出时间步，`intcal` 控制风速检查间隔。
- `amplitude` 使用 K/day。输出的 `u`、`v`、`t`、`z` 等是扰动场，不能直接当作完整大气状态。
- 默认结果 NetCDF 插值到标准气压层。目标气压大于当地地面气压时，该气压层位于地下，相应位置可能填入 `-999` 缺测值。

参数范围和默认值见[参数参考](../reference/parameters.md)，输出字段见[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)。如需从真实气压层加热或 NetCDF 强迫开始，转到[气压层三维加热数据](pressure-heating.md)或[σ 层多变量强迫（NetCDF）](netcdf-forcing.md)。
