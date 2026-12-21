# 试验配置加载与执行（`python_lbm.experiment`）

`python_lbm.experiment` 读取试验配置、解析输入路径，并把配置交给与命令行相同的 `run_stage` 工作流。相对路径相对配置文件所在目录解析；映射输入使用 `base_dir`，缺省为当前工作目录。

```{eval-rst}
.. automodule:: python_lbm.experiment
   :no-members:
```

## 公共对象

| 对象 | 说明 |
| --- | --- |
| `Experiment` | 规范化配置映射；保留 `declared`、`source_path`、`base_dir`、`format` |
| `read_config(path, *, config_format=None)` | 读取一个试验配置，不解析其中的路径 |
| `load_experiment(source, *, base_dir=None, stage=None)` | 校验并规范化路径或映射；`stage` 额外检查该阶段必需字段 |
| `run_experiment(experiment_or_path, stage='run', *, base_dir=None, command=None, resume=False)` | 执行单个阶段并返回 manifest；默认 `stage='run'` |

`Experiment` 的 `format` 表示配置来源。`run_experiment` 支持 `stage` 值 `basic`、`forcing`、`integrate`、`postprocess`、`redistribute`、`run`。`resume=True` 校验配置、输入和产物哈希后复用或续跑。

```{eval-rst}
.. autoclass:: python_lbm.experiment.Experiment
   :no-members:
   :show-inheritance:
```

```{eval-rst}
.. autofunction:: python_lbm.experiment.read_config
```

```{eval-rst}
.. autofunction:: python_lbm.experiment.load_experiment
```

```{eval-rst}
.. autofunction:: python_lbm.experiment.run_experiment
```

## 相关页面

- [YAML 配置与多任务批处理](../../how-to/run-t42l20.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
- [CLI 参考](../cli.md)
- [配置校验](config.md)
- [阶段工作流](workflow.md)
- [底层积分入口](run.md)
- [从原版 LBM 到 python-lbm](../../tutorials/from-zero-lbm.md)
