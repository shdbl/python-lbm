# 批处理（`python_lbm.batch`）

`python_lbm.batch` 读取批次规格、校验作业输出隔离，并按内存预算并行运行多个试验。每个作业的日志、manifest 和失败信息保留在各自输出目录；批次报告写在 `report` 路径。命令行 `python -m python_lbm.batch SPEC` 等价。

```{eval-rst}
.. automodule:: python_lbm.batch
   :no-members:
```

## 公共函数

| 函数 | 说明 |
| --- | --- |
| `load_batch(source, *, base_dir=None)` | 读取并校验配置文件路径或 Python 字典的批次规格 |
| `run_batch(source, *, base_dir=None, report_path=None, max_workers=None, memory_limit_bytes=None, memory_per_job_bytes=None, blas_threads=None)` | 运行批次中的全部作业，返回写出的报告 |

批次规格字段：

| 字段 | 默认/取值 | 说明 |
| --- | --- | --- |
| `schema_version` | `1`，可选 | 批次规格版本 |
| `name` | 必填 | 批次名称 |
| `stage` | `'run'` | 可为 `basic`、`forcing`、`integrate`、`postprocess`、`redistribute`、`run` |
| `jobs` | 必填列表 | 每项含 `name`、`config`，可选 `stage`、`memory_bytes` |
| `max_workers` | `min(4, cpu_count)` | 并发作业数 |
| `memory_per_job_bytes` | `256 MiB` | 每个作业的内存预算 |
| `memory_limit_bytes` | `2 GiB` | 批次总内存预算 |
| `blas_threads` | `1` | 子进程 BLAS 线程数 |
| `report` | 必填 | 批次报告路径 |

同一批次中作业的输出目录、日志以及报告/日志目录不得相同或互相嵌套。配置、输入或输出冲突在启动前记录，不覆盖已有文件。

```{eval-rst}
.. autofunction:: python_lbm.batch.load_batch
```

```{eval-rst}
.. autofunction:: python_lbm.batch.run_batch
```

## 相关页面

- [YAML 配置与多任务批处理](../../how-to/run-t42l20.md)
- [输出文件、历史记录与断点续跑](../../user-guide/history-and-output.md)
- [试验配置加载与执行](experiment.md)
- [配置对象](config.md)
- [CLI 参考](../cli.md)
- [项目结构](../../getting-started/project-structure.md)
