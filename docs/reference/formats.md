# 文件格式

看到 `.grd` 时，先查它由哪一步生成。加热文件和环流响应文件可以有相同的后缀，变量和排列顺序却不同。下面按文件用途列出读写约定。只想找到一次试验的结果时，先看[运行目录与输出文件](../getting-started/project-structure.md)。

## 通用约定

- 水平网格固定为 T42：64 个高斯纬度 × 128 个经度。纬度方向为北到南；经度为 0–360° 向东递增，步长 2.8125°。
- 20 层 σ 坐标在磁盘上由地面向顶层排列（bottom to top）。模式使用的 20 层 σ 数值表及公式见 [方程与垂直坐标](../science/equations.md)（对应内部常量 `python_lbm.vertical.SIG`）。
- 大端二进制。GRD 载荷为 IEEE big-endian float32；重启 Gtool 载荷为 big-endian float64（UR8）。
- 缺测值为 `-999`。写入器不会把缺测悄悄改为 0；`python_lbm` 的数值诊断与统计会将其排除。
- 磁盘上大多数场为 float32；积分器内部参考计算用 float64。历史 Gtool 的 `UR4`/`UR8` 按文件头选择。

试验设置的文件格式和路径规则见[YAML 配置与多任务批处理](../how-to/run-t42l20.md)。

## 经典强迫 GRD

强迫文件是连续的大端 Fortran 记录。每个平面一条记录：

```text
4 字节 >u4 标记（32768）
64 × 128 个 >f4 值（32768 字节）
4 字节 >u4 标记（32768）
```

单平面固定 32776 字节。连续存放时字段顺序由布局决定，每个多层面按 σ 层由地面向顶层展开；`p` 只有一个平面。

| 布局 | 字段与平面数 | 平面总数 | 文件大小 |
|---|---|---:|---:|
| `classic` | `v` 20，`d` 20，`t` 20，`p` 1 | 61 | 1,999,336 字节 |
| `classic_q` | `classic` 加 `q` 20（位于末尾） | 81 | 2,654,856 字节 |

规范单位：`v`、`d` 为 `s-2`；`t` 为 `K s-1`；`p` 为 `s-1`（加到 `logp_dot` 的倾向，不是 Pa/s）；`q` 为 `kg kg-1 s-1`。字段角色分别是涡度倾向、散度倾向、温度倾向、对数地面气压倾向和比湿倾向。

`v`、`d`、`t` 的 20 层对应布局给定的 σ 层；`p` 为单层。时间积分默认读取 `classic` 布局和 case 1。多 case GRD 由相邻的 61 平面块组成；读取时按文件大小计算完整块数，必须整除，`case` 为 1 起始索引；不同块之间没有字节填充。

### 从经典 GRD 直接读回结果或强迫（高级）

若需要跳过 `Result` 对象直接读取 GRD 强迫或结果数组，可用 `python_lbm.io` 中的内部读取函数 `forcing` / `grids` / `result`（属于底层接口，参数与返回结构可能随维护调整）：

```python
from python_lbm.io import forcing

fields = forcing("path/to/f.t42.grd", case=1)
print(fields["v"].shape)  # (20, 64, 128)
print(fields["p"].shape)  # (1, 64, 128)
```

转换产生的 GRD 旁边默认有 `<文件名>.provenance.json`；老式生成器产生的 GRD 没有 sidecar，由字段和布局约定解释。`python_lbm.io.forcing` 只按布局读取原始场，不做单位推断或重排。日常强迫校验与读取请优先使用公开的 `python_lbm.sigma_forcing`（如 `inspect_forcing`）。

## 强迫转换与 sidecar

`python_lbm.sigma_forcing` 把 NetCDF、GRD、NumPy 或 xarray 输入规范化为 T42 目标网格。它要求显式声明单位（`strict` 只接受规范单位，`convert` 只做声明支持的单位换算）、σ 约定、σ 层数；输入含缺测或非有限值时拒绝。默认不重网格，只有目标网格匹配才接受；`--regrid` 才执行水平双线性重网格。`q` 存在时必须写 `classic_q`；写 `classic` 布局时显式拒绝 `q`。

默认输出 GRD；写 `nc`/`netcdf` 时使用 NetCDF4，维度为 `sigma=20`、`lat=64`、`lon=128`，变量：

- 坐标：`lat`、`lon`、`sigma`（float64，`degrees_north`/`degrees_east`/`1`，`axis` 分别为 Y/X/Z）。
- 场：`p` 形状 `(lat, lon)`；`v,d,t,q` 形状 `(sigma, lat, lon)`；float32；`units` 为上面的规范单位，`long_name` 为字段角色。
- 全局属性：`sigma_convention`、`forcing_layout`、`kind="steady_forcing"`、`producer="python_lbm.forcing_v1"`。

默认同时写 sidecar `<输出>.provenance.json`（NetCDF 时也是同名 sidecar）。主要字段：

| 字段 | 内容 |
|---|---|
| `schema_version`, `kind`, `format`, `producer`, `python_lbm_version`, `created_at` | `1`、`steady_forcing`、`grd` 或 `netcdf`、`python_lbm.forcing_v1`、版本与 UTC 时间 |
| `source`, `inputs` | 来源描述；输入文件的 `path`、`sha256`、`size`、`kind`、`role`（文件输入时） |
| `output` | 输出 `path`、`sha256`、`size`、`dtype`、`shape`、`layout`、`records`、`normalized_sha256`、`writing_order`；NetCDF 另有 `format`/`file_format` |
| `layout`, `field_order`, `planes_per_case`, `record_bytes`, `case`, `case_count` | 布局与平面信息；GRD 的 `record_bytes` 为 32776 |
| `fields` | 逐字段的 `role`、`shape`、`dims`、`units`、`units_status`、`unit_policy`、`conversion`、`finite`、`diagnostics` 等 |
| `horizontal`, `vertical` | 网格、重网格标志、目标坐标；σ 约定、层数、层序、σ 值和垂直转换说明 |
| `compatibility`, `user_metadata`, `warnings`, 可选 `command` | 兼容性说明、用户元数据、警告和调用命令 |

`output.sha256` 是输出文件原始字节的 SHA-256（GRD 为平面载荷字节；NetCDF 为写出的文件）。`normalized_sha256` 是对规范化字段按 `v,d,t,p[,q]` 顺序做小端 float32 字节和形状摘要的 SHA-256；同一物理输入即使输出容器不同也应得到相同的 `normalized_sha256`。`read_forcing_grd(..., verify_sidecar=True)` 会校验 sidecar 与文件；缺少 sidecar 时只能做结构读取，单位和 σ 约定为未知，不做数值转换。

`python_lbm.pressure_heating.pressure_heating` 将气压层温度倾向写入 σ 层，输出同上布局的 GRD/NetCDF 和 sidecar；垂直插值采用各目标网格柱内 log 气压的线性权重。守恒/单位/压力层要求、`sign` 元数据和来源信息写在 sidecar 的 `user_metadata` 与字段诊断中；源压力层为唯一必需的三维坐标。它和 `sigma_forcing` 的水平、单位规则一致，但不是 `sigma-forcing` 的子命令。

## 结果 GRD

`postprocess` 默认输出 `result.grd`，布局由 `io.FIELDS` 定义：

| 字段 | 层数 | 单位 | 含义 |
|---|---:|---|---|
| `psi`、`chi` | 20 | `m2 s-1` | 流函数、速度势 |
| `u`、`v` | 20 | `m s-1` | 扰动纬向风、经向风 |
| `w` | 20 | `hPa s-1` | 垂直速度（气压坐标） |
| `t` | 20 | `K` | 扰动温度 |
| `z` | 20 | `m` | 位势高度 |
| `p` | 1 | `hPa` | 地表气压扰动 |

默认日输出共有 141 个平面（`7 × 20 + 1`）。30 天文件为 4230 个平面，每个平面 32776 字节。`opl=true`（默认）输出 20 个气压层 `1000, 950, 900, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100, 70, 50, 30, 20, 10, 7, 5` hPa；`opl=false` 输出 σ 层。自定义 `pressure_levels_hpa`、插值/边界设置和 `sources` 转换会改变平面布局或数值，并在结果旁写 `<文件名>.json` 元数据。

结果 GRD 的 `<文件名>.json` 记录读取所需的 `layout`、`days`、`origin`（六整数模型日期）、`relative_days`（相对起始天的日序，通常为 `0.5, 1.5, ...`），以及可选的 `pressure_levels_hpa`、`pressure_interpolation`、`pressure_boundary`、`pressure_bcrit`、`pressure_coordinate_name`。`python_lbm.io.result(path, days=None, layout=None)` 读取时：显式 `layout` 优先；否则读取同名 sidecar；两者都没有时按默认 8 场布局和 30 天解释。文件大小必须与布局、天数严格匹配。

`python_lbm.external.export` 可把按变量提供的 Gtool 历史流写入同一结果 GRD 布局，适合历史采样和日平均时间轴不一致的情况；输出旁同样写元数据，记录 `layout`、`origin`、`relative_days` 和压力选项。

## Gtool 文件

Gtool 文件由 Fortran 顺序记录组成：每条记录为 `>u4 长度`、载荷、`>u4 长度`；长度必须非零、匹配且不超过 16 MiB。头部载荷固定 1024 字节，由 64 个 16 字节 ASCII 字段组成。头部字段在 `python_lbm.gtool.record` 中的 0 起始位置如下：

| 位置 | 内容 |
|---|---|
| 0–2 | `"9010"`、`"python-lbm"`、item 名 |
| 12–15 | 版本 `"1"`、item、空字段、单位 |
| 24–27 | 绝对模式小时（整数）、`"HOUR"`、时间戳字符串、累计时长（整数小时） |
| 28–38 | X 轴名、起点、大小；Y 轴名、起点、大小；Z 轴名、起点、大小；精度标签（`UR4`/`UR8`）；缺测值 `-999` |
| 47–48 | 起始/结束时间戳 |
| 63 | 平面总点数 |

头部使用宽度 16 的 ASCII 字段。载荷按 `(Z, Y, X)` 展开；纬度北到南，经度 0–360°。`UR4` 载荷为 big-endian float32，`UR8` 为 big-endian float64。轴大小和精度必须与 item 的规范布局一致；已知 item 的单位、轴名或载荷不符时读取会拒绝，未知 item 也不接受。

### 基本态 Gtool

`python_lbm.io.basic(path)` 读取五个记录对，顺序固定：

| 记录 item | 单位 | 形状 | 说明 |
|---|---|---|---|
| `GAU` | `m/s` | `(20, 64, 128)` | 纬向风 |
| `GAV` | `m/s` | `(20, 64, 128)` | 经向风 |
| `GAT` | `K` | `(20, 64, 128)` | 温度 |
| `GAPS` | `hPa` | `(1, 64, 128)` | 地面气压 |
| `GAQ` | `kg/kg` | `(20, 64, 128)` | 比湿 |

`basic` 阶段（`basic.cbs0`）写这五个 Gtool 项，`basic.cbs` 写按 `GAU,GAV,GAT,GAPS,GAQ` 顺序逐层排列的原始 big-endian float32 列记录，`basic.intermediates` 写中间 NPZ。`iter_basic` 支持多条时间记录；每条记录必须完整且时间不重复。`integrate.init_window` 从基本态文件中按时间窗口选取一条；实际积分仍使用选中的固定基本态。

### 历史 Gtool

`history_files` 为每个变量写独立文件，`history_defaults` 提供默认采样周期、平均窗口、单位和格式。变量与 item 的对应为：

| 变量 | item | 单位 |
|---|---|---|
| `psi`, `chi` | `PSI`, `CHI` | `m2 s-1` |
| `u`, `v` | `U`, `V` | `m s-1` |
| `w` | `OMGF` | `hPa s-1` |
| `t` | `T` | `K` |
| `z` | `Z` | `m` |
| `p` | `PS` | `hPa` |

每条记录对应一个输出时刻；默认 `UR4`，可用 `dfmt: UR8` 提高精度。`tintv` 是输出间隔，`tavrg` 是平均窗口（快照为 0 或负数）；`tunit` 为 `SEC/MIN/HOUR/DAY/MON/YEAR`。`fact` 是有限乘子；`square`、`psmlt` 只作用于启用的历史场。`start`、`end` 和 `xsel/ysel/zsel`、`diur` 会改变记录时间或输出维数。

当选择器把某个轴压缩为平均或单点时，Gtool 头部的三个轴名/标签/大小仍按 X、Y、Z 顺序写入，并在 `LON`/`LAT`/`LEV` 标签中写 `=AV` 或单点坐标。`python_lbm.gtool.read` 支持这些 reduced 轴，返回的记录形状由头部决定。时间戳写入头部时间字段；平均窗口的累计时长以整数小时写入头部字段 27。

### 重启 Gtool 与 NPZ

`restart_schedule` 以 Gtool 双槽文件（默认 `Restart.amat`）保存周期重启：

- 每次写出 10 条 UR8 记录，先时间层 A 再时间层 B；每层依次为 `U`、`V`、`T`、`PS`、`Q`。
- item 名为 `GAU`/`GBU` 等；`PS` 单层为 `(1,64,128)`，其余为 `(20,64,128)`。
- 槽位写入按 `tintv`/`tunit`/`overwt`/`start` 控制；结束时可在非上次写出相位强制写出。

`python_lbm.restart.restart(path)` 读取这种 10 记录文件，并严格校验 item、轴和 UR8 精度。`restart.npz` 则是每次积分末尾由 Python 写出的 NPZ，包含 `GAU`、`GAV`、`GAT`、`GAPS`、`GAQ`、`GBU`、`GBV`、`GBT`、`GBPS`、`GBQ` 十个数组（float64，形状同上）；它由 `integrate.restart` 命名，默认为 `restart.npz`。Python 目前不把 `Restart.amat` 作为续跑输入。

## 积分 NPZ 与数组

| 文件 | 内容 |
|---|---|
| `dayNN.npz` | `duration`（秒）及 `integrate.history` 指定的变量（默认 `u,v,t,p,w,z,psi,chi`）；值为该日平均，形状为 20 层或 `p` 单层 |
| `basic_pressure.npy` | 基本态 `p` 数组（float64），供续跑和气压层输出使用 |
| `restart.npz` | 上文列出的双时间层状态 |
| `resume_state.npz` | 续跑检查点：`day`、`step`、`clock`、`dt`、`last_check`、`last`、`daily_hashes`、`steps_hash`、A/B 两套 `state_a_*`/`state_b_*` 数组 |

`dayNN.npz` 的变量来自模式状态的日平均，不是历史 Gtool 文件的副本。`p` 为二维地表气压扰动；其余为三维场；`psi`/`chi` 为日平均风场反演出的流函数和速度势。`duration` 是该日累计秒数。`integrate.fast` 只改变诊断路径，不改变保存的变量名。

`resume_state.npz` 是内部检查点格式：恢复时校验 `daily_hashes`、`steps_hash`、`run.json` 参数哈希和 `basic_pressure.npy`。不要手工编辑；删除或修改会导致续跑拒绝。`history_files` 或 `restart_schedule` 启用时不会写检查点，也不支持续跑。

## manifest 与 run.json

### manifest.json

每个阶段（包括 `run` 及其子阶段）写出 `manifest.json`（schema version 1），字段：

| 分组 | 字段 |
|---|---|
| 身份 | `schema_version`, `run_id`, `name`, `stage`, `status`（`running`/`succeeded`/`failed`），`started_at`, `finished_at` |
| 调用 | `command`（argv 数组或 `null`），`cwd` |
| 配置 | `config.path`, `format`, `sha256`, `canonical_sha256`, `declared_sha256`, `declared`, `normalized` |
| 环境 | `code`（git 提交/工作区状态/包版本）、`runtime`、`dependencies`、`environment`（线程变量等） |
| 输入/产物 | `inputs`、`outputs`，每项为 `path`、`sha256`、`size`、`mtime_ns`（输入另有 `role`，缺少输入时带 `error`；产物另有 `kind`） |
| 日志/时间 | `logs.stdout`、`logs.stderr`；`timing.wall_seconds` |
| 错误 | 成功为 `null`；失败为 `type`、`message`、`where`、`traceback_file`、`exit_code` |
| 来源 | `provenance.generator`、`schema_version`；积分阶段另有 `provenance.backend` |

`outputs` 列出所有产物和日志，但不包含 manifest 自身。失败 manifest 仍记录已发布的部分产物；失败记录不会被同路径重跑覆盖。成功阶段使用原子替换更新状态。`resume=True` 成功复用阶段或继续积分时，记录带 `resumed: true` 和 `skipped_stages`；子阶段 manifest 在对应主输出旁（例如 `forcing.out` 旁 `<文件名>.manifest.json`，`postprocess` 为积分目录内 `postprocess.manifest.json`）。完整字段与续跑校验见 `python_lbm/manifest.py` 与 `python_lbm/workflow.py` 的实现。

### run.json

`run.json` 是历史积分配置记录，保留旧字段，不是完整 manifest。字段包括：

```text
name, days, scale, backend, time_step, dissipation, force_end, fast, history,
restart, checks, start_date, duration_seconds, history_files,
restart_schedule, monitor, threads, numerical_code_hashes, input_hashes
```

非默认时附加 `constants`、`calendar`、`perpet`、`tbar0`、`day_length_seconds`。`dissipation` 默认保留旧的 11 个字段；非默认的 dissipation 选项才加入。`numerical_code_hashes` 记录 Python 数值模块和原生扩展的 SHA-256；`input_hashes` 记录基本态、强迫、扰动和地形的数组哈希。Python 后端时 `threads` 为 `null`。读取 `run.json` 的程序可据此判断历史产物；续跑会比较其中参数和哈希。

## NetCDF 结果

`postprocess.netcdf`（默认开启）或 `python_lbm.netcdf.export` 写出 NetCDF4 文件，默认 `prediction.nc`。默认维度为 `day`、`lev`、`lat`、`lon`；`psi`、`chi`、`u`、`v`、`w`、`t`、`z` 的形状为 `(day, lev, lat, lon)`，`p` 为 `(day, lat, lon)`。默认变量：

| 变量 | 维度 | 单位 |
|---|---|---|
| `day` | `day` | 无 `origin` 时为相对日序（`0.5, 1.5, ...`），`units="days"`；有 `origin` 时为 `days since YYYY-MM-DD HH:MM:SS` 并带 `proleptic_gregorian` 日历 |
| `lev` | `lev` | `hPa`（`opl=true`）或 `1`（sigma） |
| `lat` | `lat` | `degrees_north`，北到南 |
| `lon` | `lon` | `degrees_east`，0–360° |
| `psi`, `chi` | `(day, lev, lat, lon)` | `m2 s-1` |
| `u`, `v` | `(day, lev, lat, lon)` | `m s-1` |
| `w` | `(day, lev, lat, lon)` | `hPa s-1` |
| `t` | `(day, lev, lat, lon)` | `K` |
| `z` | `(day, lev, lat, lon)` | `m` |
| `p` | `(day, lat, lon)` | `hPa` |

默认日序为 `0.5, 1.5, ...`，表示相对模型日的中午标签；实际累计秒数见 `dayNN.npz` 的 `duration`。如果结果元数据有 `origin`，`day` 的参考时刻和 `proleptic_gregorian` 日历写入属性。全局属性包含生成器、标题和说明；`pressure_coordinate_name` 会写入全局属性。`python_lbm` 使用 NetCDF4 写出 float32 结果，缺测值属性为 `-999`。`Result.to_xarray()` 返回关闭文件后的内存 Dataset。

自定义气压层、`spintp` 边界、`pressure_bcrit` 与 `pressure_coordinate_name` 是后处理扩展，不等同于原版 `gt2gr` 的固定 20 层/样条路径。它们只改变结果导出，不改变积分器状态。详见 [参数参考](parameters.md) 的气压层说明。

## 读取与验证边界

- `python_lbm` 写入的 GRD/NetCDF 都是独占发布；目标已存在时不会覆盖。结果 sidecar 与主文件一起原子放置。
- `python_lbm.io`、`python_lbm.gtool`、`python_lbm.netcdf` 的读取器校验尺寸、精度、头字段和缺测；未知布局或缺少必要元数据时拒绝，不猜测单位。
- `python -m python_lbm.verify` 只用于源码树历史基准对照；`python_lbm.validate_run.validate` 是固定 30 天归档的回归函数，两者都不是通用的结果质量检查器。常用查看方式见 [输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)。

## 相关条目

- [参数参考](parameters.md)
- [命令行参考](cli.md)
- [YAML 配置与多任务批处理](../how-to/run-t42l20.md)
- [输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)
- [项目结构](../getting-started/project-structure.md)
