# 输出文件、历史记录与断点续跑

一次运行会写出积分状态、兼容 GRD 文件和可选的 NetCDF 结果。本页说明这些文件的用途、怎样读取日平均与更短时段的历史输出，以及积分中断后需要满足哪些条件才能接着算。只读结果时，先看“常见输出”和“检查运行状态”。

## 常见输出

![输出目录文件用途关系图：日常分析、原始快照、续跑 vs 归档、运行记录与排错](../_static/output-files-map.svg)

| 文件 | 作用 |
|---|---|
| `dayNN.npz` | 积分阶段的每日状态，包含配置选择的历史变量 |
| `prediction.nc` | 后处理生成的 NetCDF，便于常规科学分析 |
| `result.grd` | 经典 GRD 结果，变量和层布局见配套的 JSON 说明文件 |
| `manifest.json` | 阶段状态、输入输出记录和错误信息 |
| `run.json` | 积分器实际使用的参数，包括后端和线程数 |
| `steps.csv` | 积分步长和可选的风速监测记录 |
| `restart.npz` | 最终模式状态的 NPZ 重启快照 |
| `resume_state.npz` | 工作流内部用于中断续跑的检查点 |

`run` 会执行积分和后处理。若分阶段运行，单独执行 `integrate` 后还需调用 `postprocess` 才会生成常见结果文件。输出目录默认不覆盖已有内容。

## 读 NetCDF 响应

默认 NetCDF 中，三维扰动变量通常按 `day`、`lev`、`lat`、`lon` 排列，地面气压扰动 `p` 没有垂直维。变量是相对于基本态的扰动量。`-999` 是缺测标记，分析时应屏蔽，不能当作真实数值。

下面用 xarray 查看变量与维度。xarray 随安装包默认安装。

```python
import xarray as xr

with xr.open_dataset("scratch/quickstart/integration/prediction.nc", decode_timedelta=False) as ds:
    print(ds.data_vars)
    print(ds["u"].dims, ds["u"].shape)
```

NetCDF 输出依赖常规日期路径。显式日历策略下，当前后处理不生成 NetCDF。输出坐标、气压层和插值选项见[参数参考](../reference/parameters.md)。

## 每日 NPZ 与 Gtool 历史流

`dayNN.npz` 是积分器的每日状态记录，适合检查运行和构建日尺度诊断。`integrate.history` 选择其中保存的变量。

当需要独立的时间间隔、平均窗口、快照、空间选择或 Gtool 格式时，使用 `integrate.history_files`。每个配置条目对应一个变量流，时间采样与每日 NPZ 分开设置。启用 `history_files` 后不能使用每日检查点进行续跑；这一限制只针对续跑，不影响历史输出本身。字段定义、窗口语义和限制见[参数参考](../reference/parameters.md)。

Gtool 历史流用于特定兼容或采样工作流，不是读取默认分析结果的必要步骤。若仅需日尺度扰动场，使用 NetCDF 或每日 NPZ 即可。

## GRD 与元数据

`result.grd` 是二进制格式。应使用 `python_lbm.io.result()` 或保留同名 JSON 说明文件后按其布局读取。自定义变量、压力层或天数的 GRD 不一定符合默认布局，缺少这份说明时不要根据文件大小猜变量顺序。

强迫 GRD 的 `.provenance.json` 记录转换来源与设置。它与结果 GRD 的 JSON 说明文件用途不同。`manifest.json` 记录一次阶段运行及其输入输出。三类 JSON 都应视作程序生成的元数据，不要手工修改来修复结果读取问题。

## 断点续跑条件

![断点续跑还是换新目录重跑决策树](../_static/resume-decision.svg)

如果积分中断，先保留原工作目录、输入和配置。程序需要读取上一次按天保存的进度。下表说明哪些文件能用来继续同一次试验。

| 需求 | 使用方式 | 注意事项 |
|---|---|---|
| 中断后继续同一积分 | `resume=True` | 配置、输入和已生成的文件必须通过校验；需要按天保存的进度文件 |
| 保存最终状态供检查或归档 | `restart.npz` | 不能直接用这个文件开始任意新试验 |
| 定期写出双槽重启文件 | `restart_schedule` | 与内部断点续跑不同；启用后不写 `resume_state.npz` |

续跑会检查配置、输入文件、已完成日文件和步长日志。任何内容与原运行不符都会导致拒绝恢复。请保留程序自动写出的运行记录和进度文件；修改输入或参数后，换一个新输出目录重新计算。

续跑同一积分时，重新打开原来的 Python 脚本，保持原来的 `workdir`、输入和所有参数，把最后一行 `model.run()` 改为下面的调用：

```python
result = model.run(resume=True)
```

如果之前分阶段执行，且只希望接着积分，可以改用 `model.integrate(resume=True)`。运行前确认积分目录中已有 `resume_state.npz`。续跑还需要同时满足：

- `integrate.out` 指向原运行目录。
- 原配置、基本态、强迫和相关输入均未改变。
- `resume_state.npz` 及已完成日文件和 `steps.csv` 仍在原位置且未修改。
- 未启用 `history_files` 或 `restart_schedule`。这两种输出模式不写内部每日检查点。

如果进程在第一个检查点写出前就中断，无法从该目录恢复。保留旧目录作为故障记录，换新输出路径重新运行。更改积分时长、时间步、日历、后端或输入文件时，应使用新输出目录；已完成运行不能通过更改 `days` 在原地延长。

## 重启文件与续跑检查点

三类文件的用途不同：

- `restart.npz` 保存最终模式状态，由 `integrate.restart` 控制写出，可用于归档、状态检查或外部程序读取。
- `restart_schedule` 控制按固定间隔轮流写入的两个 Gtool 重启文件。
- `resume_state.npz` 是工作流内部的每日续跑检查点，需与原积分目录中的运行记录配合使用。

当前 `resume=True` 读取同一输出目录中的检查点，不会从 `restart.npz` 或 Gtool 重启文件开始一个新试验。保存重启文件也不能替代续跑检查点。

要使用周期历史输出和重启文件，应为每次运行选择独立输出目录。字段约束见[参数参考](../reference/parameters.md)，文件内容见[文件格式参考](../reference/formats.md)。

## 检查运行状态

先看输出目录中的 `manifest.json`。`status` 为 `succeeded` 表示该阶段完成；`failed` 时查看其中的错误摘要和 `stderr.log`。`run.json` 记录积分器使用的参数。日常复核按下面的顺序：

1. 查看 `manifest.json`，确认阶段状态为 `succeeded`。
2. 检查 NetCDF 变量、维度、单位和时间坐标是否符合预期。
3. 屏蔽缺测值，并查看场值范围和空间分布。
4. 确认结果确为扰动响应，并按研究问题选择科学诊断。
5. 对关键结论使用独立基准或适当的物理对照。运行成功本身不是科学验证。

文件字段定义见[文件格式参考](../reference/formats.md)。计算后端的切换与线程设置见[计算后端与 C++ 多线程](../how-to/use-cpp-backend.md)。
