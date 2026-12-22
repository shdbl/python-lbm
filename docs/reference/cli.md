# 命令行参考

`python_lbm` 提供主入口 `python -m python_lbm` 和几个独立模块入口。主入口可以运行试验、检查基本态和转换模式层强迫。批处理、历史校验和性能测量分别由单独模块调用。Windows 安装包同时提供 `python_lbm` 命令。

## 主入口

```text
python -m python_lbm {basic,forcing,integrate,postprocess,redistribute,run} CONFIG [--resume]
python -m python_lbm {inspect,validate} CONFIG [--stage run]
python -m python_lbm status CONFIG
python -m python_lbm basic-state {inspect,validate} INPUT [options]
python -m python_lbm basic-state convert INPUT OUTPUT [--to {netcdf,gtool}] [--dry-run] [options]
python -m python_lbm data {path [NAME],verify,info} [--json]
python -m python_lbm native check
```

| 参数 | 说明 |
|---|---|
| `stage` | `basic`、`forcing`、`integrate`、`postprocess`、`redistribute` 或 `run` |
| `CONFIG` | 试验配置文件路径；相对路径按当前工作目录解析，配置内的路径按配置文件目录解析 |
| `--resume` | 复用或继续与配置、输入和产物哈希一致的既有阶段；不满足校验时不覆盖已有文件 |

### basic-state 子命令选项

`inspect`、`validate`、`convert` 共用以下选项：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--source-format`, `--format`, `--from` | `auto` | 输入格式：`auto`、`netcdf`、`gtool` |
| `--unit-policy` | `strict` | `strict` 只接受规范单位；`convert` 执行声明支持的单位换算 |
| `--units` | 无 | JSON 对象，为变量显式声明单位 |
| `--metadata` | 无 | JSON 对象，附加到转换元数据 |
| `--sidecar` | 无 | 可选启用或指定 sidecar 元数据路径（省略路径值表示启用） |
| `--json` | 关闭 | 以紧凑 JSON 输出（错误同样以 JSON 写到 stderr） |

`convert` 另有 `--to`（`netcdf` 或 `gtool`，默认 `netcdf`）与 `--dry-run`（校验并返回写入计划但不写文件）。`basic-state` 成功时退出码为 0；用法/参数错误退出 2；校验/格式错误退出 3；I/O 或目标已存在错误退出 4。

### 运行前后检查

`inspect` 查看计划，`validate` 进一步检查输入和输出目录，二者均不积分。`--stage` 可指定下表中的试验步骤，默认检查完整流程。`status` 查询已有试验进度。`basic-state` 直接检查或转换基本态文件，转换前可以用 `--dry-run` 预览。`native` 独立运行，无需配置文件。

### 阶段

| 阶段 | 输入配置段 | 行为 | 主要产物 |
|---|---|---|---|
| `basic` | `basic` | 从 NCEP/ERA40 气候态生成 T42L20 基本态 | `basic.cbs0` 的 Gtool 文件；可选的 `cbs` 列文件和 `intermediates` NPZ |
| `forcing` | `forcing` | 生成理想化强迫，或运行 `forcing.conversion` | `forcing.out` GRD；转换时另有同名 `.provenance.json` |
| `integrate` | `integrate`（可选 `basic`/`forcing` 输入） | 只执行时间积分 | `out` 目录中的 `run.json`、`steps.csv`、`dayNN.npz`、`basic_pressure.npy`、`restart.npz` 等 |
| `postprocess` | `integrate` 与可选 `postprocess` | 读取积分目录的逐日状态或 Gtool 历史，导出 GRD/NetCDF | `result.grd`、`prediction.nc` 或 `postprocess` 配置的文件 |
| `redistribute` | `redistribute` | 重排已有 `AMATRIX` 列组 | `cfo` |
| `run` | 含 `integrate`；可含 `basic`、`forcing`、`postprocess` | 运行配置中存在的 `basic`、`forcing`，执行积分，然后自动执行后处理 | 子阶段产物；积分目录的 `manifest.json`、日志及后处理文件 |
| `native` | 无 | 交给 `python -m python_lbm native` 处理 | 见下文 |

`run` 按 `basic → forcing → integrate → postprocess` 执行；没有 `basic` 或 `forcing` 段时跳过对应前置阶段。没有 `postprocess` 段时仍按默认后处理设置导出，因此会生成结果 GRD 和 NetCDF。`integrate.constants` 的非默认值只在 `integrate` 阶段支持；`run`、`postprocess` 以及带非默认 `constants` 的 `basic`/`forcing` 阶段会在创建输出前报 `NotImplementedError`。

### 行为与退出码

- 成功时退出码为 0。主入口不把 manifest 打印到标准输出；结果记录在积分目录的 `manifest.json`，积分日志同时复制到 `stdout.log`、`stderr.log`。
- 参数错误或配置校验失败由 `argparse` 打印用法和错误，退出码为 2。
- `FileExistsError`、`FileNotFoundError`、`ValueError`、`NotImplementedError` 等运行期错误未被主入口包装，Python 打印 traceback，退出码为 1。
- 输出路径默认不会覆盖已有内容。重复运行请更换输出路径，或在校验通过时使用 `--resume`。`history_files`、`restart_schedule` 启用时不支持断点续跑。
- `native build`、`native wheel` 和 `python_lbm.verify` 是源码树工具；wheel 不包含构建所需源码、历史夹具或 `CHECKSUMS.md5`。

配置字段见 [参数参考](parameters.md)，输出文件格式见 [文件格式](formats.md)，分步与续跑示例见 [输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)。

## 转换模式层强迫（sigma-forcing）

`sigma-forcing` 是三维定常强迫转换的命令行入口，通过主模块转发：

```text
python -m python_lbm sigma-forcing inspect INPUT [options]
python -m python_lbm sigma-forcing validate INPUT [options]
python -m python_lbm sigma-forcing convert INPUT OUTPUT [options]
```

| 参数 | 默认值 | 说明 |
|---|---|---|
| `INPUT` | 必填 | NetCDF 或 GRD 输入文件路径 |
| `--format`, `--from` | `auto` | 输入格式：`auto`、`netcdf`、`grd` |
| `--layout` | `classic` | `classic`（`v20,d20,t20,p1`）或 `classic_q`（另含 `q20`） |
| `--case` | `1` | 多 case GRD 中的 1 起始个例号 |
| `--units` | 无 | JSON 对象，为字段声明单位 |
| `--metadata` | 无 | JSON 对象，附加到转换元数据 |
| `--sigma-convention` | `model_formula` | `model_formula` 或 `classic_sig20` |
| `--unit-policy` | `strict` | `strict` 只接受规范单位；`convert` 执行显式可换算单位 |
| `--convert-units` | 关闭 | 等同于 `--unit-policy convert` |
| `--broadcast-q-2d` | 关闭 | 允许二维 `q` 沿 σ 轴广播；写入 `classic` 布局时仍拒绝 `q` |
| `--regrid` | 关闭 | 开启水平重网格；默认只接受 T42 目标网格 |
| `--method` | `bilinear` | 水平重网格方法；当前支持 `bilinear` |
| `--json` | 关闭 | 报告以紧凑 JSON 输出；错误也以 JSON 写到标准错误 |

`convert` 另有：

| 参数 | 说明 |
|---|---|
| `OUTPUT` | 输出文件路径；父目录必须已存在，输出和 sidecar 均不得已存在；不提供覆盖选项 |
| `--to` | `grd`、`nc` 或 `netcdf`，默认 `grd` |
| `--dry-run` | 校验并返回将写入的文件信息；不创建输出或 sidecar |

成功时标准输出是一份 JSON 报告。`inspect` 和 `validate` 返回数据集与字段诊断；`convert` 返回写入报告，含 `output`、`provenance_path`、`sha256`、`size`、`layout`、`normalized_sha256` 和 `sidecar`（`--dry-run` 时 `would_write` 为 `true`、`dry_run` 为 `true`，不写文件）。GRD 转换默认同时写 `OUTPUT.provenance.json`。

失败时退出码为 2（用法错误）、3（其他转换错误）或 4（`E_IO`、`E_OUTPUT_EXISTS`）。不加 `--json` 时标准错误是 `CODE: message`；加 `--json` 时是带 `valid: false` 和 `errors` 的 JSON。`--dry-run` 仍检查目标父目录、已有输出和 sidecar；只是不实际写入。

`sigma-forcing` 的输入/输出字段、单位、σ 约定和 sidecar 内容见 [文件格式](formats.md)。压力层加热转换走 Python API `python_lbm.pressure_heating`，不在 `sigma-forcing` 子命令中。

## 配套数据检查（data）

`data` 由 `python -m python_lbm data` 直接处理，用于定位或校验随 `python-lbm-data` 安装（或位于当前目录 `data/`、环境变量 `PYTHON_LBM_DATA_DIR`）的配套示例数据。

```text
python -m python_lbm data path [NAME] [--verify]
python -m python_lbm data verify [--json]
python -m python_lbm data info [--json]
```

| 子命令 | 行为 | 退出码 |
|---|---|---|
| `path` | 打印配套数据目录或指定文件（如 `ncep.clim.y58-97.t42.grd`、`grz.t42`）的绝对路径；加 `--verify` 同时校验 SHA-256 | 成功 0；找不到或校验失败退出 1 |
| `verify` | 校验全部三份配套文件的字节大小与 SHA-256 | 全部通过 0；缺失或校验失败退出 1 |
| `info` | 打印配套数据目录、数据集说明及各文件大小与 SHA-256 | 成功 0；缺失退出 1 |

## native

`native` 由 `python -m python_lbm native` 直接处理。它只构建或检查原生扩展，不读取试验配置。

```text
python -m python_lbm native check
python -m python_lbm native build [--python X.Y]
python -m python_lbm native wheel [--python X.Y ...] [--out-dir DIST]
```

| 子命令 | 行为 | 退出码 |
|---|---|---|
| `check` | 打印当前 Python 版本、`HAS_NATIVE`、原生模块路径/版本/编译器、Zig 与 uv 路径、线程设置 | 0；模块存在但导入出错时也返回 0 并打印错误信息 |
| `build` | 为指定 Python 构建原生扩展，并把匹配的 `_core` 文件安装到源码树的 `python_lbm/` 和 `build/_inplace_wheel` 下 | 成功 0；缺少 uv/Zig 或构建失败时为未捕获异常，退出 1 |
| `wheel` | 指定一个或多个 Python `major.minor` 版本构建 wheel；省略版本时构建 3.9、3.10、3.11、3.12 | 同上；成功 0，失败退出 1 |

`build` 和 `wheel` 需要 `uv` 以及 Zig。程序先检查其默认工具链位置，再从 PATH 查找 Zig；`uv` 必须能从 PATH 找到。`--out-dir` 相对当前工作目录解析；传给 `uv build` 的源码树是包含 `pyproject.toml` 的仓库根目录。`native check` 的 `HAS_NATIVE=false` 时，`backend="auto"` 会回退到 Python 后端；显式 `backend="cpp"` 会报错。

## batch

`python -m python_lbm.batch` 运行批处理清单。详见 [YAML 配置与多任务批处理](../how-to/run-t42l20.md)。

```text
python -m python_lbm.batch SPEC [--report PATH] [--max-workers N]
    [--memory-limit-bytes N] [--memory-per-job-bytes N] [--blas-threads N]
```

| 参数 | 说明 |
|---|---|
| `SPEC` | 批处理清单；作业的配置路径和报告默认路径相对 SPEC 所在目录解析 |
| `--report` | 覆盖报告路径；默认是 `<SPEC 同目录>/<SPEC 文件名>.report.json` |
| `--max-workers` | 最大并发作业数；默认 `min(4, CPU 数)` |
| `--memory-limit-bytes` | 批次内存预算；默认 2 GiB；必须为正整数 |
| `--memory-per-job-bytes` | 未显式设置 `memory_bytes` 的作业的默认内存估算；默认 256 MiB |
| `--blas-threads` | 子进程的 BLAS/OMP 线程数；默认 1；子进程的 `PYTHON_LBM_NUM_THREADS` 固定为 1 |

报告父目录会自动创建；报告文件或 `<报告 stem>.logs/` 已存在时失败。批次启动时先做配置、输入、输出冲突和内存预算预检；预检失败的作业记录为 `failed`，其余作业继续。作业输出目录和其他产物必须互不重叠；报告与日志目录也不能与作业产物冲突。

标准输出始终打印报告摘要 JSON（`summary` 加上 `status`、`report`）。全部作业成功时退出码为 0；存在失败、取消或运行中断时报告状态为 `failed`，退出码为 1；清单/参数错误、报告或日志已存在等预检错误打印 `error: ...` 到标准错误，退出码为 2。

## 源码树工具

### verify

```text
python -m python_lbm.verify [CANDIDATE.grd]
```

`verify` 在源码树中校验归档历史数据：读取仓库上级的 `CHECKSUMS.md5`、`input/`、`output/SYSOUT`、`output/result.nc` 和 `output/result.grd`。不带候选文件时，将默认结果与归档做逐字段数值比较，并在任一字段最大绝对差非零时以退出码 1 结束；带 `CANDIDATE.grd` 时只比较候选文件与归档，并返回包含各字段差异的 JSON 报告。`CHECKSUMS.md5` 缺失时打印错误并退出 1。安装后的 wheel 没有这些归档文件，运行该入口会失败。它不是通用结果验证器。

### validate_run

```text
python -m python_lbm.validate_run RUN_DIR
```

该入口针对固定的 30 天历史回归布局，读取指定运行目录中的 `steps.csv`、`restart.npz` 和 `result.grd`，并与源码树的历史参考比较。它需要项目维护用的归档输入和输出，不能用作任意试验的通用质量检查。历史个例的误差百分比见[验证范围与证据](../science/validation.md)。

### performance

```text
python -m python_lbm.performance [micro|parallel] [--out PATH] [--root PATH]
    [--workers N] [--days N] [--no-runs]
```

`micro` 测量谱变换、积分和 I/O 微基准；`parallel` 比较串行与隔离并行运行。`--out` 会写入新的 JSON 报告并打印摘要（不覆盖已有文件）；省略时把完整报告打印到标准输出。默认 `micro`，`--workers 4`、`--days 1`；`--no-runs` 只运行微基准部分。

### 其他模块

`python -m python_lbm.forcing_cli` 与 `python -m python_lbm sigma-forcing` 等价。`python_lbm.verify` 和 `python_lbm.validate_run` 是源码树归档检查工具，不由主入口的分阶段命令调度，也不用于任意新试验的通用质量判断。

## 线程环境变量

原生后端解析线程数时，显式 `integrate.threads` 优先；未设置时读取 `PYTHON_LBM_NUM_THREADS`；再未设置时取 `min(8, CPU 数)`。`PYTHON_LBM_NUM_THREADS` 必须是 1–256 的整数，否则抛 `ValueError`。批处理子进程额外把 `PYTHON_LBM_NUM_THREADS` 设为 1，并用 `blas_threads` 控制 BLAS/OpenMP 线程。

## 相关条目

- [参数参考](parameters.md)
- [文件格式](formats.md)
- [YAML 配置与多任务批处理](../how-to/run-t42l20.md)
- [输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)
- [安装](../getting-started/installation.md)
