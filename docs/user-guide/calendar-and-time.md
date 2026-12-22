# 积分时长、步长与日历

例如连续算 30 天、每步 40 分钟，前者是积分时长，后者是时间步长。分别用 `days` 和 `time_step` 设置。需要让输出日期对应实际年月日时，再看下面的日历设置。

## 设置积分时长

最简单的方式是指定正整数 `days`。默认起始日期为模型日历中的 `[0, 1, 1, 0, 0, 0]`。在已经指定背景和强迫的脚本里，下面的设置表示算 5 天，常规步长为 40 分钟，允许自动调步。

```python
model.configure(days=5, time_step={"delt": 40, "tunit": "MIN", "intcal": 120})
```

`delt` 和 `tunit` 指定常规积分步长。`intcal` 控制自动步长检查间隔。若需要固定步长，应显式设为 `0`。默认的 `intcal` 非零，会按间隔检查并调整步长。

![自适应时间步长（intcal=120）与固定步长（intcal=0）对比示意图](../_static/adaptive-timestep.svg)

也可以用 `start_date`、`end_date` 或 `duration` 指定时间跨度，但积分时长必须是正整数天，且与 `days` 保持一致；如果两者冲突，运行前会直接报错。

## 默认日期路径

省略 `integrate.calendar` 和 `integrate.perpet` 时，运行使用默认的 Proleptic Gregorian 日期路径。若试验不需要模拟原版 NMCALN 的特殊日历语义，保持这一路径最简单。

输出的模型日、Gtool 时间标签和 NetCDF 日期解释取决于所选日期路径。分析多个试验时，应核对各自的起始日期、持续时间和输出时间坐标。

## 显式日历策略

显式加入 `integrate.calendar`，即使其内容为空对象，或设置非空 `integrate.perpet`，会启用与原版 NMCALN/NMTIME.PERPET 对应的日历策略。该模式适用于需要复现特定日历或永续日期的试验。

策略模式有额外限制。非标准时钟比例、永续模式与部分月/年跨度组合，以及策略日历下的 NetCDF 后处理，并非当前工作流支持的通用路径。具体字段和拒绝条件见[参数参考](../reference/parameters.md)与[已知限制](../science/known-limitations.md)。

不要只为了填写 `start_date` 而启用 `calendar`。需要旧版日历行为时，先确认目标日期规则、持续时间单位、历史采样和重启周期是否相容，再运行短测试。

## 时间步长与输出频率

积分时间步长和结果采样频率是两种设置。`time_step.delt` 决定积分步长，`intcal` 决定自动步长检查；`history_files` 的 `tintv` 和 `tavrg` 决定单独 Gtool 历史流的输出间隔和平均窗口。修改采样频率不会自动改变积分步长。

每日 `dayNN.npz` 保存积分历史状态。独立历史流、日历标签和重启时间相位有各自规则，详情见[输出文件、历史记录与断点续跑](history-and-output.md)。
