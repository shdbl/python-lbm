# 阶段工作流（`python_lbm.workflow`）

`python_lbm.workflow.run_stage` 校验配置、解析路径、独占创建输出，并按阶段执行工作流。`python_lbm.experiment.run_experiment` 与 `python -m python_lbm STAGE CONFIG` 都调用该函数。

```{eval-rst}
.. automodule:: python_lbm.workflow
   :no-members:
```

## 公共函数

| 函数 | 说明 |
| --- | --- |
| `run_stage(stage, config, base, *, config_path=None, command=None, declared_config=None, config_format=None, resume=False)` | 校验并执行单个阶段，返回 manifest 映射 |

`stage` 可用的阶段名为 `basic`、`forcing`、`integrate`、`postprocess`、`redistribute`、`run`。`base` 是相对路径的解析基准，通常为配置文件所在目录。`resume=True` 时校验配置规范哈希、输入与产物哈希；`resume=False` 时输出目录必须不存在，否则报错。

新输出目录的 manifest 在打开任何产物前写入 `running` 状态；失败时更新为 `failed`，并记录已产生的部分产物。阶段 manifest 记录输入、输出、配置声明与规范化哈希。

```{eval-rst}
.. autofunction:: python_lbm.workflow.run_stage
```

## 相关页面

- [试验配置加载与执行](experiment.md)
- [模型与结果](model.md)
- [底层积分入口](run.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
- [项目结构](../../getting-started/project-structure.md)
- [CLI 参考](../cli.md)
