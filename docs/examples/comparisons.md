# 比较试验与物理诊断

**你想用 LBM 回答什么问题？** 从下表选一行就可以开始。每组试验会自动生成相同的理想大气，不需要下载气象资料。

| 想弄清的问题 | 怎么做 | 运行选项 |
|---|---|---|
| {ref}`为什么设了 2 K/day，模式里却找不到这个值？ <peak>` | 核对网格上的加热峰值和层次 | `daily` |
| {ref}`没有热源也会出现扰动吗？ <control>` | 保留相同的背景和初值，关闭强迫 | `control` |
| {ref}`热源加倍，响应也加倍吗？ <double>` | 比较两次积分的整层温度场 | `double` |
| {ref}`把热源移出赤道会怎样？ <north>` | 改纬度，区分峰值变化和位置变化 | `north` |
| {ref}`热源升高后，中层还会明显增温吗？ <high>` | 改垂直峰值，比较中层温度与高空风 | `high` |
| {ref}`有一张二维加热率图，如何给它指定高度？ <map>` | 换到模式网格，指定垂直分布 | `map` |
| {ref}`加热和冷却能分开计算吗？ <superposition>` | 拆成两次积分，再逐格相加检验 | `sum` |
| {ref}`已有各气压层加热率，还要假设垂直分布吗？ <pressure>` | 用带气压坐标的三维资料 | `pressure` |
| [响应还在增强吗？](diagnose.md) | 跟踪三天的温度、风和上升运动 | `daily` |

## 怎样运行

安装好 [python-lbm](../getting-started/installation.md) 后，进入 Windows 包的 `examples` 文件夹，或单独保存 {download}`experiments.py <../tutorials/examples/experiments.py>`。在脚本所在目录打开终端。例如，检验加热和冷却能否分开计算，只需运行

```console
python experiments.py sum
```

把 `sum` 换成表中的选项即可单独做另一项试验。想一次完成这套对照示例的九组积分，运行 `python experiments.py all`。每次都会新建一个 `LBM_…` 文件夹，终端第一行给出位置。每组输出保存在各自的子目录里。

第一次接触 LBM，想先看空间分布？从[第一张响应图](../getting-started/first-map.md)开始。手里已有资料时，可直接参考[背景态生成](background.md)、[模式 σ 层强迫](../tutorials/netcdf-forcing.md)或[原版试验文件](../reference/original-workflow.md)。

```{toctree}
:hidden:

compare
inputs
diagnose
```
