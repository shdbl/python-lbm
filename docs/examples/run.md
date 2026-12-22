# 积分设置与运行

对应原版 LBM 的 **`tintgr`** 步骤。设置好背景态和强迫后，直接调用 `model.run()` 即可完成积分和后处理。

> **默认配置已对齐原版常用设定**：`days=30`、40 分钟常规步长与 **`intcal=120` 自适应调步**、标准线性阻尼与四阶水平扩散（最短波衰减 0.5 天）、零初始扰动、`backend="auto"`（原生扩展可用时自动启用 C++ 加速）。**不修改某项时无需显式传入。**

## 最简写法

```python
from python_lbm import LBM

model = LBM(workdir="runs/case")
model.basic_state(source="NCEP", months=(12, 1, 2))
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
result = model.run(days=10)
```

`days` 既可以直接传给 `model.run(days=10)`，也可以用 `model.configure(days=10)` 提前设置。每次新试验请使用不同的 `workdir`（输出目录不覆盖）。

## 常用可选参数（`model.configure(...)`）

| 参数 | 默认值 | 说明 |
|---|---|---|
| `days` | `30` | 积分完整天数（正整数） |
| `time_step` | `{"delt": 40, "tunit": "MIN", "inistp": 2, "intcal": 120}` | 常规步长、启动折半步数与自适应检查间隔；设 `intcal=0` 改为固定步长 |
| `dissipation` | 标准 20 层阻尼与四阶扩散 | 阻尼（`ddragv`/`ddragd`/`ddragt`）、水平/垂直扩散（单位天，地面到模式顶） |
| `initial` | `None`（零扰动） | 初始扰动 GRD 文件路径 |
| `scale` | `1.0` | 强迫整体倍率 |
| `backend` | `"auto"` | `"auto"` / `"python"` / `"cpp"` |
| `threads` | 自动 | C++ 后端线程数（正整数或 `None`） |
| `force_end_day` | `None` | 在指定模型日停止施加定常强迫 |
| `checks` / `monitor` | `False` | 范围检查 / 在 `steps.csv` 每步记录扰动最大风速 |

完整字段见{ref}`参数参考 → integrate <integration-parameters>`。

---

## 常用运行示例

### 01 延长或指定积分天数

```python
result = model.run(days=30)
# 或者先配置再运行：
# model.configure(days=10)
# result = model.run()
```

### 02 设置固定时间步长

默认已启用 `intcal=120` 自适应调步。仅在做固定步长对照时，显式将 `intcal` 设为 `0`。推荐直接传入 `TimeStep` 对象（编辑器会自动补全参数名；同样兼容字典写法）：

```python
from python_lbm import TimeStep

model.configure(time_step=TimeStep(delt=20, tunit="MIN", intcal=0))
# 等价的字典写法：
# model.configure(time_step={"delt": 20, "tunit": "MIN", "intcal": 0})
```

### 03 设置线性阻尼时间

数组按模式层从低（近地面）到高（模式顶）共 20 个元素，单位为天：

![20 层数组排列方向与默认线性阻尼廓线](../_static/damping-profile.svg)

```python
from python_lbm import Dissipation

damping = [1, 1, 1, 5, 15] + [30] * 13 + [1, 1]
model.configure(dissipation=Dissipation(
    ddragv=damping, ddragd=damping, ddragt=damping,
))
# 也兼容字典写法：
# model.configure(dissipation={"ddragv": damping, "ddragd": damping, "ddragt": damping})
```

### 04 设置初始扰动

已有初始扰动 GRD 文件时：

```python
model.configure(initial="initial.grd")
```

### 05 运行无强迫对照

```python
model.forcing(enabled=False)
```

### 06 缩放已有强迫

```python
model.forcing(file="heating.grd")
model.configure(scale=0.5)
```

### 07 指定计算后端与线程数

```python
model.configure(threads=4, backend="auto")
```

更多性能与线程说明见[计算后端与 C++ 多线程](../how-to/use-cpp-backend.md)。

### 08 运行前检查与查看进度

直接 `print(model)` 会打印四步配置摘要；需要更详细的计划字典时用 `model.inspect()`：

```python
print(model)
model.validate()
# 运行中查看已完成天数：
print(model.status()["progress"]["completed_days"])
```

`model.run()` 运行期间会按天打印进度行，例如：

```text
Day   1/5 | steps=   38 | t=  86400s | max|u|=  0.78 m/s |  1.38s
```

### 09 从中断处续跑

保持原来的 `workdir`、输入和参数不变，将 `model.run()` 改为：

```python
result = model.run(resume=True)
```

若之前分阶段执行，则改用 `model.integrate(resume=True)`。续跑前置条件见[输出文件与断点续跑](../user-guide/history-and-output.md)。

---

## 进阶：分阶段手动运行

只有需要在各步骤之间检查中间文件时，才把 `model.run()` 拆成四步调用：

```python
model.prepare_basic()
model.prepare_forcing()
model.integrate()
model.postprocess()
```

分步积分的完整脚本可下载 {download}`stages.py <../tutorials/examples/stages.py>`。

- **选择输出气压层 / σ 层**：见[④ 后处理与分析结果](results.md)（集中在该页介绍）。
- **批量运行多组试验**：见[管理多组试验](batch.md)和[YAML 配置与批处理](../how-to/run-t42l20.md)。
- **积分日期与日历**：见[积分时长、步长与日历](../user-guide/calendar-and-time.md)。
