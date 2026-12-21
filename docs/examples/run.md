# 积分与输出

先指定背景和强迫。每个设置例子都可以接在这几行之后，完成设置后再运行。每次新试验使用不同的工作目录。第 51、52 例使用正在运行或中断的原试验。默认积分配置为 30 天、40 分钟常规步长与 `intcal=120` 自适应调步（与 YAML/底层 `run()` 一致）。

```python
from python_lbm import LBM

model = LBM(workdir="runs/case")
model.basic_state(file="winter.t42l20")
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
```

## 41 运行一次试验

```python
model.configure(days=1)
result = model.run()
```

## 42 延长积分天数

```python
model.configure(days=10)
```

## 43 设置时间步长

固定 20 分钟时间步长时，把自动调步检查间隔设为 0。

```python
model.configure(time_step={"delt": 20, "tunit": "MIN", "intcal": 0})
```

## 44 设置阻尼时间

```python
damping = [1, 1, 1, 5, 15] + [30] * 13 + [1, 1]
model.configure(dissipation={
    "ddragv": damping, "ddragd": damping, "ddragt": damping,
})
```

这里沿模式层从低到高给出 20 个阻尼时间，单位为天。

## 45 设置初始扰动

已经有初始扰动文件时：

```python
model.configure(initial="initial.grd")
```

## 46 运行无强迫对照

```python
model.forcing(enabled=False)
```

## 47 缩放已有强迫

```python
model.forcing(file="heating.grd")
model.configure(scale=0.5)
```

## 48 设置线程数

```python
model.configure(threads=4, backend="auto")
```

## 49 分步骤运行

```python
model.prepare_basic()
model.prepare_forcing()
model.integrate()
model.postprocess()
```

已有背景文件会被复用。想一次跑完，使用 `model.run()`。

## 50 运行前检查

```python
print(model.inspect()["integration"]["days"])
model.validate()
```

## 51 查看积分进度

```python
print(model.status()["progress"]["completed_days"])
```

## 52 从中断处继续

```python
result = model.run(resume=True)
```

如果原试验通过 `model.run()` 启动，继续时使用原来的工作目录和设置。若之前分步运行，则使用 `model.integrate(resume=True)` 继续积分。详情见[断点续跑](../user-guide/history-and-output.md)。

## 选择输出层次

积分前指定输出层次，例如 850、500 和 200 hPa。

```python
model.output(pressure_levels_hpa=[850, 500, 200])
```

输出模式 σ 层：

```python
model.output(opl=False)
```

需要同时输出这两种层次时，见{ref}`双层次输出综合例 <dual-output>`。

更多设置见[积分日期与日历](../user-guide/calendar-and-time.md)和[历史与输出](../user-guide/history-and-output.md)。分步积分的完整脚本可下载 {download}`stages.py <../tutorials/examples/stages.py>`。
