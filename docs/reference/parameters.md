# 参数参考

本页按配置段列出 `python_lbm` 的参数、默认值、单位和主要约束。原版 `SETPAR` 字段对应关系见[原版字段映射](original-workflow.md)，完整上机步骤见[从原版 LBM 到 python-lbm](../tutorials/from-zero-lbm.md)。

## 配置规则

- 顶层允许 `schema_version`（省略为 1，显式必须为整数 1）、`basic`、`forcing`、`integrate`、`postprocess`、`redistribute`。未知段或字段拒绝。
- 字段路径使用点号定位，例如 `integrate.time_step.delt`。所有校验在创建输出目录或文件前完成。
- 相对路径按配置文件所在目录解析。`basic.cbs0`、`basic.cbs`、`basic.intermediates`、`forcing.out` 等均为文件路径；`integrate.out` 为输出目录。
- 布尔字段只接受 `true`/`false`，不接受 0/1。整数与有限实数严格区分；NaN/Inf 拒绝。
- 名称以 `_days` 结尾的时间量为天；`day_length_seconds` 为秒。所有 20 层数组从地面向顶层排列，必须恰有 20 个元素。日期为六整数 `[年,月,日,时,分,秒]` 或可被日历解析的字符串；首元素为负表示哨兵值（用于 `start`/`end`/`fsend` 等）。
- 与显式 `calendar`/`perpet` 一起使用时，`duration_unit`、`init_window.tunit`、历史条目和 `restart_schedule` 的 `tunit` 必须大写。省略 `calendar` 和 `perpet` 时走旧的 Proleptic Gregorian 日期路径。

(basic-parameters)=
## basic

| 字段 | 默认 | 约束与说明 |
|---|---|---|
| `cncep` | 无 | NCEP 气候态输入文件路径；与 `cecm` 恰选一个 |
| `cecm` | 无 | ERA40 T42 气候态输入路径；与 `cncep` 恰选一个 |
| `cncep2` | 无 | NCEP 独立 Ps 气候态；仅 NCEP 且 `ousez=false` 时使用 |
| `calt` | 无 | 地形 Gtool 输入；NCEP `ousez=true`（默认）或 ERA40 时必需 |
| `kmo` | 12 | 起始月份 1–12 |
| `navg` | 3 | 参与平均的连续月份数 1–12 |
| `ozm`, `osw`, `onh`, `osh` | false | `ozm` 将场替换为纬向平均，`osw` 从场中减去纬向平均以保留纬向非对称部分，`onh`/`osh` 分别镜像构造南北半球；NCEP/ERA40 的支持范围以 `make_basic` 为准 |
| `ousez` | true | 仅 NCEP；`true` 由位势高度经 Z2PS 求 Ps，`false` 读取 `cncep2` |
| `smooth_degree` | 42 | 谱截断阶数 1–42；`null` 跳过谱平滑 |
| `cbs0` | 无 | 输出 Gtool 基本态路径；`basic`/`run` 阶段需 `cbs0` 或 `cbs` |
| `cbs` | 无 | 输出按层的原始 big-endian float32 列记录路径 |
| `intermediates` | 无 | 中间场 NPZ 输出路径；必须为新路径 |

ERA40 不接受 `cncep2` 或 `ousez`，且必须提供 `calt`。NCEP 在 `ousez=true` 时提供 `cncep2` 会被拒绝。ERA40 的 Ps 链与 NCEP 的 Z2PS 链不同。

(forcing-parameters)=
## forcing

| 字段 | 默认 | 约束与说明 |
|---|---|---|
| `out` | 必填 | 输出 GRD 路径；与 `conversion` 或生成器字段二选一 |
| `conversion` | 无 | 三维定常强迫转换对象，含 `mode`（`sigma` 或 `pressure`）、`source` 和 `options`；与生成器字段互斥。配置工作流只写 `classic` 布局；独立的 σ 层转换接口 可用 `classic_q` |
| `cfm` | 无 | 强迫谱/网格矩阵输出路径 |
| `khpr` | 1 | 水平加热型：1、2 或 5 |
| `hamp` | 1.0 | 水平加热幅度；有限 |
| `xdil`, `ydil` | 10, 30 | 经/纬度宽度；`khpr=1` 时均须 `>0`，`khpr=2` 时 `ydil>0` |
| `xcnt`, `ycnt` | 220, 0 | 加热中心位置；有限 |
| `kvpr` | 2 | 垂直廓线型：1、2、3 或 5 |
| `vamp`, `vdil`, `vcnt` | 8, 20, 0.45 | 垂直幅度、宽度、中心；有限 |
| `azmannual` | 无 | 20 个垂直系数（地面到顶层）；仅 `kvpr=5` 时必需 |
| `real_heat` | 无 | 64×128 有限数值数组（北到南、0–360°E）或文件路径；仅 `khpr=5` 时必需 |
| `real_heat_provenance` | 无 | JSON 对象，记录来源/单位/重网格；需要 `real_heat` |
| `legacy_index` | false | 仅 `khpr=5`；复现归档的行偏移行为 |
| `ovor`, `odiv`, `otmp`, `ops`, `osph` | false, false, true, false, false | 强迫分量开关 |
| `owall` | true | 谱/网格矩阵是否按纬向波数分组写为单记录；仅 `cfm` 输出使用 |
| `oclassic` | true | 选择 CLASSIC 布局；非 `classic` 强迫若在 `run` 阶段和缺少显式 `integrate.steady` 时拒绝，应作为单独 `forcing` 阶段生成 |
| `s2d` | 86400 | 每秒每日的换算因子，`>0` |

`forcing.conversion` 的 `options` 还包含 `sigma_convention`（`model_formula`/`classic_sig20`）、`unit_policy`（`strict`/`convert`）、`units`、`sidecar`/`verify_sidecar` 等转换参数；工作流要求 `verify_sidecar=true`。压力层加热转换在 `mode: pressure` 下可使用 `surface_pressure`/`terrain` 描述或读取当前背景态；显式 Ps 与背景态互斥。缺少必需单位或压力层时在配置阶段拒绝。

(integration-parameters)=
## integrate

### 运行与输入输出

| 字段 | 默认 | 约束与说明 |
|---|---|---|
| `out` | 必填 | 积分输出目录；`integrate`、`postprocess`、`run` 阶段必需，必须尚不存在（`resume=True` 除外） |
| `days` | 30 | 完整天数，正整数；与 `end_date`/`duration` 的换算结果冲突时拒绝 |
| `start_date` | `[0,1,1,0,0,0]` | 模型起始日期 |
| `end_date` | 无 | 模型结束日期；与 `days` 必须一致且跨越整日 |
| `duration`, `duration_unit` | 无, `DAY` | 非负 `duration` 覆盖 `end_date`；单位 `SEC/MIN/HOUR/DAY/MON/YEAR`。MON/YEAR 按原版向零取整；工作流要求正整日跨度 |
| `basic_state` | 无；运行默认源码树 `input/ncepwin.t42l20` | 基本态 Gtool 路径；`null` 或显式路径。`run` 可自动使用 `basic.cbs0` 生成的结果 |
| `steady` | 无；无 `forcing` 时运行默认源码树 `input/f.t42.grd` | 定常强迫 GRD 路径；`null` 表示没有稳态强迫 |
| `steady_case` | 1 | 强迫 GRD 的 case，`>=1` |
| `steady_enabled` | true | 是否使用 `steady` |
| `initial` | 无 | 初始扰动强迫 GRD；`null` 表示零扰动（对应原版 `oper=f`） |
| `initial_case` | 1 | 初始强迫 case，`>=1` |
| `initial_vordiv` | true | 是否把初始 `initial` 的 v/d 转换为风场 |
| `force_end_day` | 无 | 强迫停止的模型日，`>0`；与 `fsend` 互斥 |
| `fsend` | 无 | 六整数截止日期；首元素为负表示不截止；非负时必须晚于 `start_date` |
| `terrain` | 无 | 静态 GRZ Gtool 地形路径或 `null`/空字符串；只读入并记录哈希，不参与目标 CLASSIC 诊断输出 |
| `init_window` | 无 | `tunit`（默认 `DAY`）、`tinit`、`dtbfr`、`dtaftr`（后两者 `>=0`） |
| `name` | `linear model` | 试验标签，字符串 |
| `scale` | 1.0 | 强迫整体倍率，有限 |
| `fast` | false | 诊断快速路径；不改变积分方程 |
| `backend` | `auto` | `auto`、`python` 或 `cpp`；`auto` 在原生扩展可用时使用 C++ |
| `threads` | 无 | 正整数或 `null`；`null` 使用 `PYTHON_LBM_NUM_THREADS` 或自动值 |
| `checks`, `checks_all` | false | 原版范围检查与详细检查；`checks_all` 增加逐层信息 |
| `monitor` | false | 在 `steps.csv` 的每一步记录扰动最大风速；不改变步长决策 |
| `tbar0` | 无 | 隐式温度垂直矩阵使用的常数 `TBAR0`；`>0`；`null` 使用基本态全球平均 |
| `day_length_seconds` | 86400 | 地球自转角速度所用的一天长度；`>0`，不改变日历步长换算 |
| `constants` | 无 | 物理常数对象；字段与约束见下文 |
| `calendar`, `perpet` | 无 | 原版日历策略；见下文 |

### time_step

| 字段 | 默认 | 约束 |
|---|---|---|
| `delt` | 40 | 常规步长，`>0`；`tunit` 解释单位 |
| `tunit` | `MIN` | `SEC`、`MIN`、`HOUR`、`DAY` |
| `inistp` | 2 | 启动折半步数，非负整数；折半后的步长至少 1 秒 |
| `intcal` | 120 | 自动调步检查间隔（单位由 `tunit` 指定）；`0` 关闭自动调步，使用固定步长 |
| `dtmin` | 1 | 自适应最小步长（秒），`>0` |
| `dtlcm` | 60 | 调步量化单位（秒），`>=dtmin` |
| `safer` | 0.8 | 自适应安全因子，`>0` |

固定步长试验必须显式设 `time_step={"intcal": 0}`；否则 `intcal` 默认 120 会启用自适应调步。`monitor=true` 只影响诊断日志，不影响自适应逻辑。

### dissipation

所有 20 层数组从地面向顶层排列；值为空/省略时使用表格默认值。时间量单位为天。

| 字段 | 默认 | 约束与说明 |
|---|---|---|
| `order` | 4 | 水平扩散阶数：2、4、6 或 8 |
| `tefold_days` | 0.5 | 水平扩散最短波衰减时间，`>0` |
| `tefv_days`, `tefd_days`, `teft_days`, `tefq_days` | 无 | 各变量覆盖 `tefold_days`；`null` 继承，非空须 `>0` |
| `orderk` | 全 `null` | 20 层逐层扩散阶数；每项 `null` 或 2/4/6/8 |
| `tefolk_days` | 全 `null` | 逐层同时覆盖四个变量的衰减时间；`null` 继承标量设置 |
| `tefvk_days`, `tefdk_days`, `teftk_days`, `tefqk_days` | 全 `null` | 逐层逐变量覆盖；优先级：标量分变量 → `tefolk_days` → 逐变量 `tef*k_days` |
| `ddragv`, `ddragd`, `ddragt` | `1,1,1,5,15,30×13,1,1` | 线性阻尼时间（天）；对应原版 `ddragv/ddragd/ddragt`；不大于 0 的层关闭 |
| `ddragq` | 全 0 | 水汽线性阻尼；默认关闭 |
| `vdifv`, `vdifd`, `vdift` | 全 1000 | 垂直扩散时间（天）；不大于 0 的层关闭 |
| `vdifq` | 全 0 | 水汽垂直扩散；默认关闭 |
| `tfil` | 0.05 | 时间滤波参数，`0 <= tfil < 0.5` |
| `otpdif`, `oqpdif`, `ofrich` | false | NMDCOR 的 p 面扩散修正与水汽修正、摩擦加热开关；`oqpdif` 只覆盖当前单一 `q` |
| `ray0_days` | 30 | 涡度 Rayleigh 时间（天），`>=0`；0 关闭 |
| `ray0d_days` | 无 | 散度 Rayleigh 时间；`null` 继承 `ray0_days`，`>=0` |
| `raylei_days`, `rayled_days` | 全 `null` | 逐层 Rayleigh 覆盖；`raylei` 同时设涡度和散度，`rayled` 只设散度 |
| `z_sclh_m`, `rz_sclh_m` | 8000, 7000 | 垂直尺度（米），`>0` |
| `rzofts_m` | 无 | 垂直偏移（米）；`null` 时按 `-z_sclh_m * ln(SIG(top))` 取值；有限数 |
| `oraycl` | false | 开启由基本态纬向风决定的 Rayleigh 阻尼（原版 `NMHDIF.ORAYCL`） |
| `raycl0_days` | 30 | 风依赖 Rayleigh 时间尺度（天），有限正数；仅 `oraycl=true` 时生效；关闭应设 `oraycl=false` |

`oraycl=true` 在积分初始化时读取完整基本态纬向风并生成谱阻尼系数 `WR`，再把它加入涡度/散度的扩散率。当前只在 Python 后端实现；`backend="cpp"` 或解析为 `cpp` 的 `auto` 会在创建输出目录与 manifest 前抛 `NotImplementedError`，`fast=true` 不会绕过该检查。非默认的 dissipation 字段记录到 `run.json`；`rayleigh.py` 参与数值代码哈希。

### history 与 restart

`history` 为 daily NPZ 保存的变量元组，默认 `["u","v","t","p","w","z","psi","chi"]`；元素必须唯一且属于 `psi/chi/u/v/w/t/z/p`。

`history_files` 是按变量输出 Gtool 历史的对象；`history_defaults` 为其提供默认采样设置，但只有同时给出 `history_files` 时才允许。单个条目字段：

| 字段 | 默认 | 说明 |
|---|---|---|
| `file` | 变量名 | 本地 Gtool 文件名，不能含目录 |
| `tintv` | 1 | 输出间隔，`>0` |
| `tavrg` | 1 | 平均窗口，有限；0 或负数为快照；MON/YEAR 单位要求整数 |
| `tunit` | `DAY` | `SEC/MIN/HOUR/DAY/MON/YEAR` |
| `fact` | 1.0 | 有限乘子；作用于快照/平均存储值 |
| `dfmt` | `UR4` | `UR4` 或 `UR8`；格式化 ASCII 不支持 |
| `square` | false | 只允许在 `history_files` 条目设置，不能放在 `history_defaults` |
| `psmlt` | false | 在平方/乘子前对启用场乘地表气压；可在 `history_defaults` 设置 |
| `start`, `end` | 无 | 六整数日期或 `null`；负首元素为哨兵 |
| `xsel`, `ysel`, `zsel` | -1 | `-1` 保留整轴；`0` 做加权平均；`>0` 取 1 起始单点，越界输出 `-999` |
| `diur` | 0 | 单层场的本地太阳时箱数；整数；正负号控制保留全部/间隔小时 |

`history_files` 的文件名在变量间必须互异，且不能与保留输出（`steps.csv`、`run.json`、`basic_pressure.npy`、`resume_state.npz`、`manifest.json`、`stdout.log`、`stderr.log`、`dayNN.npz`、`restart` 文件名和 `restart_schedule.file`）冲突。`restart` 默认 `restart.npz`，必须是本地 `.npz` 文件名或 `null`。`history_files` 或 `restart_schedule` 启用时不支持续跑。

`restart_schedule` 字段：`file`（默认 `Restart.amat`，本地文件名）、`tintv`（默认 1，`>0`）、`tunit`（默认 `MON`）、`overwt`（布尔，默认 true）、`start`（六整数日期或 `null`；负首元素为 TSTART 哨兵）。`start` 对应原版 `NMRSTR.START`；显式 START 可产生 START 时刻和终点的双槽记录。

### constants

`integrate.constants` 支持 `cp`、`rair`、`rvap`、`er`、`grav`、`el` 六个可选字段；每个正有限，布尔/NaN/Inf/未知字段拒绝。默认不写入配置，运行时使用归档单精度提升到双精度的精确值。`epsv`、`epsvt` 由 `rair`/`rvap` 派生，不可直接写入。

非默认常数当前只在 `integrate` 阶段可用；`run`、`postprocess` 以及含非默认常数的 `basic`/`forcing` 阶段会在创建输出前抛 `NotImplementedError`。`el` 仅保存并记录，没有 Python/C++ 物理消费者；不要把它当作已启用的潜热物理。

### calendar 与 perpet

显式给出 `calendar`（即使为 `{}`）或非空 `perpet` 时启用原版 `NMCALN`/`NMTIME.PERPET` 策略；省略两者时保持旧日期路径。`calendar` 字段未写下表默认值：

| 字段 | 默认 | 说明 |
|---|---|---|
| `oauto` | true | 按年份/序列日选择 360 天、365 天或 Gregorian |
| `ogrego` | true | Gregorian 标志 |
| `oideal` | false | 理想日历标志 |
| `idaymo` | 30 | 每月天数（理想日历） |
| `imonyr` | 12 | 每年月数 |
| `operpt` | false | 永续日历开关；非空 `perpet` 首元素 `>=0` 时会被覆盖 |
| `iyrpp`, `imonpp`, `idaypp` | 0, 3, 21 | 永续日期；`imonpp` 1–12，`idaypp` 1–31 |
| `isecmn`, `iminhr`, `ihrday` | 60, 60, 24 | 非标准时钟因子（非 60/60/24）暂缓，配置显式拒绝 |

`perpet` 为六个整数 `[年,月,日,时,分,秒]` 或 `null`。首元素 `>=0` 时触发永续日期并校验月/日；首元素为负时是哨兵，保持显式 `operpt` 设置。`OPERPT`/`PERPET` 与 `duration_unit`、历史或重启的 MON/YEAR 组合在工作流中拒绝。策略日历下的 NetCDF 后处理尚未支持，会在导出阶段报错；默认日期路径仍使用 Proleptic Gregorian。`NMCALN` 的完整语义与测试向量见 `tests/calendar-test-vectors.json`。

(output-parameters)=
## postprocess

| 字段 | 默认 | 说明 |
|---|---|---|
| `opl` | true | true 输出气压层（默认 20 层）；false 输出 σ 层 |
| `fact` | 无 | 变量名 → 有限倍率的对象；变量限 `psi/chi/u/v/w/t/z/p` |
| `filename` | `result.grd` | 输出 GRD 的本地文件名 |
| `netcdf` | true | 是否输出 NetCDF |
| `nc_name` | `prediction.nc` | NetCDF 本地文件名 |
| `sources` | 无 | 变量 → 外部 Gtool 历史路径；与默认逐日 NPZ 来源不同；路径按配置目录解析 |
| `select` | 无 | 选择的变量子集；必须在 `sources` 或 `integrate.history_files` 中存在 |
| `groups` | 无 | 多个输出组的列表；每组可覆盖 `filename`/`nc_name`/`select`/`sources` 等，`filename` 和 `nc_name` 分别不得重复；非空 |
| `pressure_levels_hpa` | 20 个标准层 | 1–100 个严格递减的正 hPa 值；输出扩展，不等同原版 `NMPLEV` 默认 17 层 |
| `pressure_interpolation` | `spline` | `linear` 或 `spline` |
| `pressure_boundary` | `gt2gr` | `gt2gr` 或 `spintp`；`spintp` 使用 float64 权重并支持外推/掩膜 |
| `pressure_bcrit` | -1.0 | 有限实数；仅 `pressure_boundary="spintp"` 时允许 |
| `pressure_coordinate_name` | 无 | 1–16 个可打印 ASCII 标签；写入 sidecar 与 NetCDF 全局属性，不重命名 `lev` |

`opl=false` 时任何显式气压层键（包括 `null`）都会拒绝。`pressure_levels_hpa`、`pressure_interpolation`、`pressure_boundary`、`pressure_bcrit`、`pressure_coordinate_name` 都会触发结果元数据的写出。默认 `gt2gr` 保持原 `gt2gr` 的夹取与地下 `-999` 掩膜；`spintp` 是显式扩展。

## redistribute

| 字段 | 默认 | 说明 |
|---|---|---|
| `cdr`, `cfo` | 必填 | 输入 `AMATRIX` 目录与输出路径 |
| `owall`, `oclassic` | 无 | 布尔输出布局开关 |
| `nmax` | 42 | 1–42 |
| `ntr`, `mmax`, `lmax` | `nmax` | 1–42；要求 `1 <= ntr <= mmax <= nmax` 且 `1 <= lmax <= nmax` |
| `kmax` | 20 | 1–20 |

`redistribute` 只重排已有 `AMATRIX` 列组；稳态矩阵生成不在当前实现范围内。

## 参数实现边界

本页只描述当前配置接口中公开的字段。原版 namelist 中存在同名字段，不代表它在 Python 工作流中可配置或具有完全相同的行为。

- 未列出的字段不能自行添加。未知字段会在运行前被拒绝。
- 某些选项有范围限制。例如 `oraycl` 只在 Python 后端可用，非默认物理常数也不适用于所有准备和后处理阶段。
- 原版 `NMINIT`、`NMRSTR` 的部分 `CLASS`/`DFMT` 选项未开放，`POUT` 历史路径不受支持。
- 原版过程与当前实现的对应关系见[原版 Fortran 映射](../science/fortran-map.md)，模型的适用边界见[已知限制](../science/known-limitations.md)。

## 相关条目

- [文件格式](formats.md)
- [命令行参考](cli.md)
- [YAML 配置与多任务批处理](../how-to/run-t42l20.md)
- [输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)
- [安装](../getting-started/installation.md)
