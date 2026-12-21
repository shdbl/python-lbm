# 日历策略（`python_lbm.calendar_policy`）

`python_lbm.calendar_policy` 实现原版 NMCALN 与 NMTIME.PERPET 的日历/时钟策略。配置同时省略 `integrate.calendar` 和 `integrate.perpet` 时，工作流保留旧的 Proleptic Gregorian/cftime 路径；显式给出 `calendar`（即使为 `{}`）或非空 `perpet` 时启用本模块。

```{eval-rst}
.. automodule:: python_lbm.calendar_policy
   :no-members:
```

## 公共对象

| 对象 | 说明 |
| --- | --- |
| `policy_from_integration(section)` | 从 `integrate` 配置段返回有效 `CalendarPolicy`，未启用策略时返回 `None` |
| `CalendarPolicy` | 不可变、已完成 NMTIME.PERPET 优先级合并的有效策略 |
| `CalendarState` | 可变的 CPERPO/CPERPT 状态，用于复现存档调用序列 |

`CalendarPolicy` 的 `integration_seconds` 保持 SETPAR 的 pre-CPERPT 快照；`CalendarState.integration_seconds` 与 `CalendarState.effective_policy.integration_seconds` 使用当前 CPERPO/CPERPT 状态。`interval_due` 实现原版 OINTVL 的重复时间提前返回、原点门控与 MON/YEAR 公式。`History` 的到期判断使用 `bucket(phase, ...)` 比较加显式 START/END guard，不直接调用 `interval_due`。

```{eval-rst}
.. autofunction:: python_lbm.calendar_policy.policy_from_integration
```

```{eval-rst}
.. autoclass:: python_lbm.calendar_policy.CalendarPolicy
   :members:
   :undoc-members:
   :show-inheritance:
```

```{eval-rst}
.. autoclass:: python_lbm.calendar_policy.CalendarState
   :members:
   :undoc-members:
   :show-inheritance:
```

## 相关页面

- [日历与时间](../../user-guide/calendar-and-time.md)
- [从原版 LBM 到 python-lbm](../../tutorials/from-zero-lbm.md)
- [参数参考](../parameters.md)
- [原版 Fortran 映射](../../science/fortran-map.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
