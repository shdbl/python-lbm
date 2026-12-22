# 配置校验与配置值对象（`python_lbm.config`）

`python_lbm.config` 定义试验配置校验、结构化错误 `ConfigError`，以及底层 `python_lbm.run.run` 使用的配置值对象 `TimeStep` 与 `Dissipation`。配置字段表见 [参数参考](../parameters.md)；JSON Schema 位于 `python_lbm/experiment.schema.json`。

```{eval-rst}
.. automodule:: python_lbm.config
   :no-members:
```

## 公共对象

| 对象 | 说明 |
| --- | --- |
| `ConfigError` | 配置路径或字段组合错误；属性包括 `path`、`pointer`、`source`、`expected`、`actual` |
| `validate_config(config, stage=None)` | 在创建输出或触碰文件前校验所有已出现的配置段；返回原映射 |
| `TimeStep` | 冻结的步长配置：`delt=40`、`tunit='MIN'`、`inistp=2`、`intcal=120`、`dtmin=1`、`dtlcm=60`、`safer=0.8` |
| `Dissipation` | 冻结的耗散/滤波/NMDCOR/ORAYCL 配置；默认 `order=4`、`tefold_days=0.5`、`tfil=0.05`，NMDCOR 与风依赖 Rayleigh 开关默认关闭 |

`ConfigError` 的 `path` 使用点号路径（例如 `integrate.time_step.delt`），`pointer` 为 RFC 6901 JSON Pointer；`str(exc)` 包含来源文件、路径和原因。`validate_config` 只校验，不解析或改写路径。`TimeStep` 和 `Dissipation` 已导出到顶层 `python_lbm`，可直接传给 `model.configure(...)`，也提供 `.to_dict()` 方法转换为字典。`TimeStep.seconds(length)` 把长度换算为秒；`Dissipation.nmdcor_enabled` 在 `otpdif`、`oqpdif`、`ofrich` 任一开启时为 `True`。耗散字段的完整说明见 [参数参考](../parameters.md)。

```{eval-rst}
.. autoclass:: python_lbm.config.ConfigError
   :no-members:
   :show-inheritance:
```

```{eval-rst}
.. autofunction:: python_lbm.config.validate_config
```

```{eval-rst}
.. autoclass:: python_lbm.config.TimeStep
   :members:
   :undoc-members:
```

```{eval-rst}
.. autoclass:: python_lbm.config.Dissipation
   :members:
   :undoc-members:
```

## 相关页面

- [试验配置加载](experiment.md)
- [参数参考](../parameters.md)
- [底层积分入口](run.md)
- [YAML 配置与多任务批处理](../../how-to/run-t42l20.md)
- [核心概念](../../user-guide/concepts.md)
