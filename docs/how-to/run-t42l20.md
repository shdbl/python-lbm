# YAML 配置与多任务批处理

想让同事复现实验，或过几个月再跑一次，可以把文件路径和积分设置写在一个配置文件里。下面以 YAML 为例。如果还没有背景和加热文件，先看[从原版 LBM 到 python-lbm](../tutorials/from-zero-lbm.md)。

## 从 Python 脚本导出

如果你已经在 Python 里设置好试验，在调用 `model.run()` **之前**保存设置。下面两行接在[完整脚本](../tutorials/from-zero-lbm.md)的 `model.configure(...)` 后面。保存只写参数，原始输入资料仍要单独保留。

```python
model.save_config("experiments/winter.yaml")
restored = LBM.from_config("experiments/winter.yaml")
```

选择 `restored.run()` 或原脚本的 `model.run()` 其中一种。同一组路径不能重复写入。换电脑时检查导出的绝对路径。手工编写时可按下面的例子使用相对路径。

## 手工写一份配置

把 `ncepwin.t42l20` 和 `f.t42.grd` 放在工作目录中。在这里新建 `experiments` 文件夹，把下列设置保存为 `experiments/my-run.yaml`。路径中的 `../` 表示从配置文件所在目录返回上一级。

```yaml
integrate:
  name: one-day-example
  out: ../scratch/one-day-example
  basic_state: ../ncepwin.t42l20
  steady: ../f.t42.grd
  days: 1
  fast: false
  time_step:
    delt: 40
    tunit: MIN
    intcal: 120
```

回到包含 `experiments` 文件夹的工作目录运行。

```powershell
python -m python_lbm run experiments/my-run.yaml
```

配置文件中的相对路径相对于 `my-run.yaml` 所在目录解析。`out` 必须是新路径，程序不会覆盖已有输出。没有项目数据时，替换 `basic_state` 和 `steady` 为自己的文件路径。

完成后，在 `scratch/one-day-example` 中查看 `manifest.json` 和 `prediction.nc`。

## 对照 Python 参数

| Python 写法 | YAML 中的位置 |
|---|---|
| `model.basic_state(file=...)` | `integrate.basic_state` |
| `model.forcing(file=...)` | `integrate.steady` |
| `model.configure(days=...)` | `integrate.days` |
| `model.configure(time_step={...})` | `integrate.time_step` |
| `model.configure(dissipation={...})` | `integrate.dissipation` |

如果希望指定 C++ 和线程数，把以下两行放到已有的 `integrate` 下，与 `days` 对齐。不要再创建第二个 `integrate`。

```yaml
  backend: cpp
  threads: 4
```

## 续跑或分阶段执行

如果同一试验中途停止且已经保存每日进度，保持输入和设置不变，执行 `python -m python_lbm run experiments/my-run.yaml --resume`。只续算积分时将 `run` 换为 `integrate`。续跑条件和重启文件的区别见[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)。

## 并行运行两组试验

只需在 Python 中循环改变少量参数时，用[受控对比试验：改变热源纬度](../tutorials/first-experiment.md)中的循环写法即可；下面的清单适合同时调度多个作业。

将上面的单日配置保存为 `experiments/control.yaml` 和 `experiments/shifted-lat.yaml`。分别把 `out` 改成 `../scratch/control` 和 `../scratch/shifted-lat`，再按需修改第二组的输入。将下面的清单保存为 `experiments/batch.yaml`。

```yaml
schema_version: 1
name: two-cases
stage: run
jobs:
  - name: control
    config: control.yaml
  - name: shifted-lat
    config: shifted-lat.yaml
report: batch-report.json
max_workers: 2
```

将清单和配置放在同一目录，并检查每份配置中的输出路径互不重叠。清单的相对路径按清单文件所在目录解析。

```powershell
python -m python_lbm.batch experiments/batch.yaml
```

`max_workers` 控制同时运行的作业数。可选的 `memory_limit_bytes` 和 `memory_per_job_bytes` 供调度器估算并发占用，不构成操作系统内存上限。批处理命令、字段和退出码见[命令行参考](../reference/cli.md)。

## 查看批处理结果

批次结束后查看 `report` 指定的 JSON 文件。关注总体 `status` 和每个作业的 `status`、`returncode`、`manifest` 与错误信息。

```python
import json
from pathlib import Path

report = json.loads(Path("experiments/batch-report.json").read_text(encoding="utf-8"))
print(report["status"])
for job in report["jobs"]:
    print(job["name"], job["status"], job.get("error"))
```

批处理失败时，其他作业可能已经完成。按报告中的 manifest 路径逐个检查，不要只根据命令退出码判断哪些结果可用。单个作业的结果检查见[受控对比试验：改变热源纬度](../tutorials/first-experiment.md)中的“检查单次运行”。

## 文件格式与校验规则

试验配置是 JSON 或 YAML 对象。扩展名 `.yaml`/`.yml` 按 YAML 解析，其他扩展名按 JSON 解析。文件按 UTF-8 读取（允许 UTF-8 BOM）。

配置顶层只允许：

```text
schema_version  basic  forcing  integrate  postprocess  redistribute
```

`schema_version` 省略时为 1；显式给出时必须为整数 1。未知的顶层段、段内字段、非布尔布尔值、非有限数、重复的 JSON 键或非字符串 YAML 键都会被拒绝。YAML 使用安全加载器，未加引号的时间戳按字符串处理，不转换为日期对象。YAML 支持需要安装 PyYAML。

相对路径按配置文件所在目录解析；Python API 直接传映射时按当前工作目录解析，或用 `base_dir` 指定。路径解析、配置校验和 JSON Schema 约束在创建任何输出目录或文件前完成。校验错误的字段路径形如 `integrate.time_step.delt`，并带有 RFC 6901 JSON Pointer。结构约束见 `python_lbm/experiment.schema.json`；跨字段规则见 [参数参考](../reference/parameters.md)。

参数限制见[参数参考](../reference/parameters.md)。分阶段命令和退出码见[命令行参考](../reference/cli.md)。
