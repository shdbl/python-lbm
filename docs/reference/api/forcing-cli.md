# 强迫转换命令行入口（`python_lbm.forcing_cli`）

`python -m python_lbm sigma-forcing` 调用 `python_lbm.forcing_cli`。命令分为 `inspect`、`validate` 和 `convert`，输出 JSON；`convert` 默认写 GRD，`--to netcdf` 或 `--to nc` 写 NetCDF。

```{eval-rst}
.. automodule:: python_lbm.forcing_cli
   :no-members:
```

## 命令

| 命令 | 作用 |
| --- | --- |
| `python -m python_lbm sigma-forcing inspect INPUT [options]` | 返回可序列化诊断；允许未声明单位 |
| `python -m python_lbm sigma-forcing validate INPUT [options]` | 校验输入并返回报告；不写输出文件 |
| `python -m python_lbm sigma-forcing convert INPUT OUTPUT [options]` | 校验、规范化并写出；默认独占发布 |

公共选项：

| 选项 | 取值/默认 | 对应 API |
| --- | --- | --- |
| `--format` / `--from` | `auto`、`netcdf`、`grd` | `source_format` |
| `--layout` | `classic`（默认）、`classic_q` | `layout` |
| `--case` | 整数，默认 `1` | `case` |
| `--units` | JSON 对象 | `units` |
| `--metadata` | JSON 对象 | `metadata` |
| `--sigma-convention` | `model_formula`（默认）、`classic_sig20` | `sigma_convention` |
| `--unit-policy` | `strict`（默认）、`convert` | `unit_policy` |
| `--convert-units` | 等价于 `--unit-policy convert` | `unit_policy` |
| `--broadcast-q-2d` | 把二维 `q` 广播为常数 | `broadcast_2d={"q": "constant"}` |
| `--regrid` | 开启水平重网格 | `regrid` |
| `--method` | 默认 `bilinear` | `method` |
| `--json` | 压缩/错误 JSON 输出 | 输出格式 |

`convert` 额外接受 `--to grd|nc|netcdf`（默认 `grd`）与 `--dry-run`。退出码：成功为 `0`；用法/参数错误为 `2`；输入、字段或单位错误为 `3`；I/O 错误或输出已存在为 `4`。

```{eval-rst}
.. autofunction:: python_lbm.forcing_cli.main
```

## 相关页面

- [定常强迫转换 API](forcing-v1.md)
- [CLI 参考](../cli.md)
- [σ 层多变量强迫（NetCDF）](../../tutorials/netcdf-forcing.md)
- [文件格式](../formats.md)
