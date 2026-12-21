# 底层积分入口（`python_lbm.run`）

`python_lbm.run.run` 直接执行一个积分并写出逐日状态、步长日志和重启文件。常规试验使用 [`LBM`](model.md) 或 [`run_experiment`](experiment.md)；直接调用 `run` 时可使用默认基本态/强迫输入或显式提供路径，并遵守独占输出规则。

## 公共函数

| 函数 | 说明 |
| --- | --- |
| `run(out, days=30, scale=1.0, fast=False, *, backend='auto', threads=None, options=TimeStep(), dissipation=Dissipation(), constants=None, basic_state=None, steady=None, ...)` | 执行积分阶段；参数与 `integrate` 配置段对应 |

`run` 的完整参数见下方签名。常用参数：

- `out`：输出目录；新目录才可写入，`resume=True` 时校验已有 manifest、输入和产物后继续。
- `days=30`：积分天数；也可用 `duration`、`duration_unit`、`start_date`、`end_date` 控制时间范围。
- `backend='auto'`：`python`、`cpp` 或 `auto`；`fast=False` 是默认值。
- `basic_state`、`steady`、`terrain`：基本态、强迫和地形输入路径。
- `options`、`dissipation`、`constants`：分别对应 `TimeStep`、`Dissipation` 与 NMPCON 常数配置。
- `history_files`、`history_defaults`、`restart_schedule`、`calendar`、`perpet`：历史采样、周期重启与日历策略配置。
- `checks`、`checks_all`、`monitor`、`checkpoint_every_days`：诊断与检查点设置。

```{eval-rst}
.. autofunction:: python_lbm.run.run
```

## 相关页面

- [模型与结果](model.md)
- [试验配置加载与执行](experiment.md)
- [配置对象](config.md)
- [计算后端与 C++ 多线程](../../how-to/use-cpp-backend.md)
- [积分时长、步长与日历](../../user-guide/calendar-and-time.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
- [参数参考](../parameters.md)
