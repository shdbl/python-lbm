# 计算后端与 C++ 多线程

先检查电脑能否加载 C++ 模块，再查看这次试验实际用了哪种计算方式并设置线程数。这里把负责积分的 Python 或 C++ 程序称为计算后端。切换后端会影响能否续跑，见[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)。

## 检查扩展

```powershell
python -m python_lbm native check
```

查看 `HAS_NATIVE`。如果为 `False`，默认 `backend="auto"` 会使用 Python 后端。预编译 Windows wheel 已包含扩展。请先检查 CPU 支持和安装位置，详见[安装](../getting-started/installation.md)。

## 选择后端和线程数

Python API 使用 `LBM.configure()` 设置 `backend` 和 `threads`。示例中的基本态和强迫路径是占位路径，应换成前面步骤已有的输入文件。

```python
from python_lbm import LBM

model = LBM(workdir="runs/cpp-case")
model.basic_state(file="data/ncepwin.t42l20")
model.forcing(file="data/heating.grd")
model.configure(days=30, backend="cpp", threads=4)
result = model.run()
print(result.manifest["status"])
```

`backend` 可以是 `auto`、`python` 或 `cpp`。未指定时使用 `auto`。`threads` 只控制 C++ 后端；也可以通过 `PYTHON_LBM_NUM_THREADS` 环境变量设置线程数。

| 设置 | 行为 |
|---|---|
| `model.configure(backend="auto")` | 原生扩展可用时使用 C++，否则回退到 Python |
| `model.configure(backend="python")` | 使用 Python 实现 |
| `model.configure(backend="cpp")` | 要求可用的 C++ 原生扩展，不可用时报告错误 |

若 C++ 扩展不可用，显式选择 `cpp` 会报错。选择 `auto` 时会回退到 Python，适合需要在不同机器上运行的配置。

## 跨后端比较与 fast 选项

对同一配置进行跨后端比较时，保持基本态、强迫、时间步和后处理设置不变。结果应按模型变量和科学判据比较，不要仅凭运行时间或文件生成判断两条路径等价。后端验证范围见[验证](../science/validation.md)；后端切换不会让未验证的参数组合自动获得验证。

`fast` 选项会改变部分诊断的计算时机，适合需要减少运行开销的场景。先用相同配置比较普通路径和 `fast` 路径的输出，再将其用于正式试验。

## 确认实际后端

查看积分输出目录中的 `run.json`，检查实际使用的后端和线程数。也可以先检查 `manifest.json` 的运行状态，再查看日志定位异常。

```python
import json
from pathlib import Path

run = json.loads(Path("runs/cpp-case/integration/run.json").read_text(encoding="utf-8"))
print(run["backend"], run["threads"])
```

复核时按下面的顺序检查：

1. 确认日志和 `run.json` 中的实际后端与线程设置。
2. 检查 `manifest.json` 的状态和输入记录。
3. 对正式科学结果另行执行适用的物理检查和独立对照。

Python 与 C++ 的可比性证据和适用范围见[验证说明](../science/validation.md)。续跑已有积分的规则见[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)。
