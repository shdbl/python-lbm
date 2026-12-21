# 原版脚本字段映射

本页以原版干模式示例脚本 `linear-run.test.csh` 为参照，逐项说明原版 LBM 的准备、运行和后处理流程在 `python_lbm` 中的位置。原版脚本、`SETPAR`、`SYSIN` 和可执行程序不被 `python_lbm` 调用；下面列出的是配置、API、CLI 和文件层面的对应关系，不是逐命令等价。

本页只写 `$LNHOME`、`$LBMDIR` 一类变量和相对路径，不复制某台机器上的安装路径。

## 四步流程

原版干模式的一次试验分成四段：

| 步骤 | 原版操作 | 原版输入/输出 | python_lbm 对应 | 说明 |
|---|---|---|---|---|
| 1. 背景态 | 编辑 `$LNHOME/solver/util/SETPAR` 的 `&nmncp`/`&nmbs`，运行 `ncepsbs` | 气候态输入 → `$LNHOME/bs/gt3/ncepwin.t42l20`（或 `$LNHOME/bs/grads/...`） | `basic` 配置段；`model.prepare_basic()`；`LBM.prepare_basic()`；或直接把已有 Gtool 文件写进 `integrate.basic_state` | `python_lbm` 不调用 `ncepsbs`，也不要求把文件放在 `bs/gt3` 子目录；已有 Gtool 基本态可直接使用 |
| 2. 强迫场 | 编辑 `SETPAR` 的 `&nmfin`/`&nmvar`/`&nmhpr`/`&nmvpr`/`&nmall`/`&nmcls`，运行 `mkfrcng` | 强迫参数 → `$LNHOME/data/Forcing`（脚本示例写成 `$FDIR/f.t42.grd` 或 `$FDIR/frc.grd`） | `forcing` 配置段；`model.prepare_forcing()`；`LBM.prepare_forcing()`；或已有 GRD 写进 `integrate.steady` | 原版强迫参数名与 `python_lbm` 字段名相同不等于逐文件等价；现代 NetCDF/xarray 强迫走 `forcing.conversion` 或 `sigma_forcing` 和 `pressure_heating` |
| 3. 运行 | 准备 `$LNHOME/model/sh/tintgr` 和 `csh linear-run.test.csh`，脚本把 namelist 写入 `$DIR/SYSIN`，执行 `$RUN < $DIR/SYSIN >> $DIR/SYSOUT` | 脚本示例 `DIR=$LNHOME/O`；输出 `Output/SYSOUT`（脚本变量为 `$DIR/SYSOUT`，示例 `$LNHOME/O/SYSOUT`）、结果文件、`Restart.amat`（启用周期重启时） | `integrate` 阶段；`model.integrate()` 或 `model.run()`；`LBM.configure()`/`LBM.integrate()`/`LBM.run()` | 没有 csh 驱动和同名 Fortran 可执行文件；`SYSOUT` 由 `manifest.json`、`stdout.log`、`stderr.log` 替代，排版不逐行相同 |
| 4. 后处理与导出 | 在 `$LNHOME/solver/util` 运行 `./gt2gr`，再在结果目录运行 `cdo -f nc import_binary result_t42.ctl result.nc`；强迫场用 `frc.ctl` 或 `frc_t42.ctl` 导入 `frc.nc` | `result_t42.ctl`/`result.nc`；`frc.ctl`/`frc_t42.ctl` 与 `frc.nc` | `postprocess` 阶段；`model.postprocess()`；默认写出 `result.grd` 和 `prediction.nc`；`Result.to_netcdf()`/`to_xarray()`；强迫转换用 `sigma-forcing convert ...` | `python_lbm` 不调用 `gt2gr` 或 CDO，不生成 `.ctl`；输出变量、维度和单位按 `python_lbm` 约定，不能假设与原版 `.ctl`/CDO 输出逐字段一致 |

## 脚本变量与运行入口

下表列出两份脚本中实际出现的 shell 变量和直接命令。`python_lbm` 没有 `SYSIN`、`SYSIN` 文件或 `$RUN` 可执行文件；表中“无直接配置键”表示只能通过 Python/CLI 或配置文件完成相同目的，不能写成同名配置。

| 原版位置/变量或 namelist | 原版示例值 | 含义/单位 | python_lbm 对应配置键/API/CLI/文件 | 差异/限制备注 |
|---|---|---|---|---|
| `LNHOME` | 由脚本自定义的安装根目录（脚本中设置 `setenv LNHOME ...`） | 原版 LBM 安装根目录 | 无直接配置键；由已安装的 `python_lbm` 包和当前 Python 环境确定 | `python_lbm` 不读取 `LNHOME`，也不把文件放在固定安装树下 |
| `LBMDIR` | `$LNHOME/model` | 原版模型目录 | 无直接配置键 | `python_lbm` 不按模型目录查找可执行文件或输入 |
| `SYSTEM` | `linux` | 原版平台名 | 无直接配置键 | `python_lbm` 的可选 C++ 扩展由当前 Python ABI 和构建环境决定，见 [安装](../getting-started/installation.md) |
| `RUN` | `$LNHOME/model/bin/linux/lbm2.t42ml20ctintgr`（变体为 `$LBMDIR/bin/$SYSTEM/lbm2.t42ml20ctintgr`） | 原版 T42L20 干模式可执行文件 | 无同名键；Python 调用为 `model.integrate()`、`model.run()`，积分后端由 `integrate.backend` 选择 | `python_lbm` 不启动 Fortran 可执行文件；`backend` 可选 `auto`/`python`/`cpp` |
| `TDIR` | `$LNHOME/solver/util` | 原版工具目录，脚本 `cd` 后运行 `gt2gr` | 无直接配置键 | `python_lbm` 不切换到工具目录；后处理由 `postprocess` 阶段或 `Result.to_netcdf()` 完成 |
| `FDIR` | `$LNHOME/F` | 原版强迫输入/输出目录 | `forcing.out`（写入 GRD）；`integrate.steady`/`LBM.forcing(file=...)`（已有 GRD） | `python_lbm` 直接指定文件路径，不要求名为 `F` 的目录 |
| `DIR` | `$LNHOME/O` | 原版运行目录，存放 `SYSIN`、`SYSOUT`、`Restart.amat` 和运行结果 | `integrate.out`（积分输出目录）；运行日志 `stdout.log`/`stderr.log`；阶段记录 `manifest.json` | 输出目录默认独占创建，不覆盖已有输出；不生成 `SYSIN`/`SYSOUT` |
| `BSFILE` | `$LNHOME/bs/gt3/ncepwin.t42l20`（变体 `$LNHOME/bs/gt3/ncepwin.t42.y48-21`） | 大气基本态 Gtool 文件 | `integrate.basic_state`；`LBM.basic_state(file=...)`；`&nminit.file` 的另一处出现见下 | 不要求 `bs/gt3` 目录；`python_lbm` 只读取声明的 T42L20 Gtool 文件 |
| `RSTFILE` | `$DIR/Restart.amat` | 周期重启 Gtool 文件 | `integrate.restart_schedule.file`（周期 Gtool UR8）；`integrate.restart` 是最终重启 NPZ 文件名 | 两者是不同产物；当前 Python 不把 `Restart.amat` 当作续跑检查点输入 |
| `FRC` | `$FDIR/f.t42.grd`（变体 `$FDIR/frc.grd`） | 初始扰动文件，脚本同时写进 `&nmfrc.ffrc` | `integrate.initial`；`LBM` 的初始扰动配置 | `ffrc='$FRC'` 只说明路径；`oper=f` 没有同名 `python_lbm` 键，见 `&nmfrc` 行 |
| `SFRC` | `$FDIR/f.t42.grd`（变体 `$FDIR/frc.grd`） | 定常强迫文件，脚本同时写进 `&nmsfrc.fsfrc` | `integrate.steady`；`integrate.steady_enabled`；`integrate.steady_case` | `FRC` 与 `SFRC` 可指向同一文件，但分别控制初始扰动和定常强迫 |
| `TRANS` | `gt2gr` | 原版结果转换程序 | 无同名配置；`postprocess` 阶段；`Result.to_netcdf()`/`to_xarray()` | 不调用 `gt2gr`，也没有 `.ctl` 中间文件 |
| `TEND` | `31` | `&nmtime.end` 的日号；起点为 1 月 1 日时，到 1 月 31 日 00:00 为 30 个完整天 | `integrate.end_date=[0,1,31,0,0,0]` 或 `integrate.days=30` | `TEND` 不是 `days=31`；`days` 与 `end_date` 同时给出时必须一致 |
| `$RUN < $DIR/SYSIN >> $DIR/SYSOUT` | 每次运行都执行 | 把 `SYSIN` 作为标准输入，stdout 追加到 `SYSOUT` | 无同名命令；配置经 `model.run()`/`model.integrate()` 加载，状态写入 `manifest.json` 和日志 | 没有 `SYSIN` 文本和 `SYSOUT` 排版；`python_lbm.verify` 只校验源码树历史基准，不是任意新输出的验证器 |
| `$TDIR/$TRANS` | `cd $TDIR; ./$TRANS` | 运行 `gt2gr`，生成 `result_t42.ctl` 等 | `postprocess` 阶段；`Result.to_netcdf()`/`to_xarray()` | 默认后处理生成 `result.grd` 和 `prediction.nc`；不保证与原版 `gt2gr` 的 `.ctl` 文件名或变量命名一致 |
| `cdo -f nc import_binary result_t42.ctl result.nc` | `cd $LNHOME/O` 后运行 | 用 CDO 把结果二进制转成 NetCDF | 默认后处理直接写 `prediction.nc`；`Result.to_netcdf()` 返回该文件 | `python_lbm` 不依赖 CDO，不读取 `.ctl` 文件 |
| `cdo -f nc import_binary frc.ctl frc.nc`（变体 `frc_t42.ctl`） | `cd $LNHOME/F` 后运行 | 用 CDO 把强迫场转成 NetCDF | `sigma-forcing convert ... --to netcdf`；配置工作流的 `forcing.conversion` 写 GRD/NetCDF 并附 provenance | 只对已声明单位和 `sigma_convention` 的现代强迫输入做转换；不把旧 `.ctl` 或未知单位 GRD 当作已声明物理场 |

## SYSIN 中的 namelist

下表的 `python_lbm` 列给出对应配置路径或 API；`integrate.` 后的参数通过 `model.configure()` 设置，阻尼和扩散放在 `dissipation` 字典里。`&nmhdif`、`&nmdamp`、`&nmvdif` 的时间字段在 `python_lbm` 中统一按天解释；原版 `tunit` 不是逐字段独立键，转录时先换算成天。

| 原版位置/变量或 namelist | 原版示例值 | 含义/单位 | python_lbm 对应配置键/API/CLI/文件 | 差异/限制备注 |
|---|---|---|---|---|
| `&nmrun` `run` | `run='linear model'` | 试验标签，不控制数值 | `integrate.name` | 默认 `linear model`；只用于记录和日志 |
| `&nmtime` `start`、`end` | `start=0,1,1,0,0,0`；`end=0,1,$TEND,0,0,0`；`TEND=31` | 模型日历起止时间，六整数 `[年,月,日,时,分,秒]` | `integrate.start_date`、`integrate.end_date`；或 `integrate.days` | `end=0,1,31,0,0,0` 与 `days=30` 等价；`days` 是相对完整天数；两者同时给出必须一致；也支持 `duration`/`duration_unit` 扩展 |
| `&nmhdif` `order`、`tefold`、`tunit` | `order=4, tefold=0.5, tunit='DAY'` | 水平扩散阶数和最短波衰减时间（天） | `dissipation.order`、`dissipation.tefold_days` | `order` 允许 `2/4/6/8`；`python_lbm` 字段名带 `_days`，不接收单独 `tunit`；非 `DAY` 时先换算 |
| `&nmdelt` `delt`、`tunit`、`inistp` | `delt=40, tunit='MIN', inistp=2` | 常规时间步长、时间单位、启动折半次数 | `integrate.time_step.delt`、`.tunit`、`.inistp`；另有 `.intcal`、`.dtmin`、`.dtlcm`、`.safer` | 同名字段直接映射；脚本没有设置 `intcal`，不能把脚本运行当作固定步长；`python_lbm` 默认 `intcal` 会启用自适应，固定步长需显式 `intcal: 0` |
| `&nmdamp` `ddragv`、`ddragd`、`ddragt`、`tunit` | 20 个值；示例起始 `1,1,1,5,15,30,...`，变体 `0.5,0.5,0.5,20,...`；`tunit='DAY'` | 涡度、散度、温度逐层线性阻尼时间（天），数组按地面到顶层排列 | `integrate.dissipation.ddragv`、`ddragd`、`ddragt` | 某层值不大于零时关闭该层阻尼；`ddragq` 是 `python_lbm` 可选字段，脚本未设置 |
| `&nminit` `file`、`DTBFR`、`DTAFTR`、`TUNIT` | `file='$BSFILE'`；`DTBFR=0.`；`DTAFTR=0.`；`TUNIT='DAY'` | 基本态文件和初始化时间窗口（`DTBFR`/`DTAFTR` 为窗口前后偏移） | `integrate.basic_state`；`integrate.init_window.dtbfr`、`.dtaftr`、`.tunit`；可选 `.tinit` | `file` 也可经 `LBM.basic_state(file=...)` 设置；窗口内选择一条已存在的固定基本态记录，不做随试验时变的插值；`init_window.tunit` 在日历策略下须大写 |
| `&nmrstr` `file`、`tintv`、`tunit`、`overwt` | `file='$RSTFILE'`；`tintv=1`；`tunit='MON'`；`overwt=t` | 周期重启文件、写出周期、单位、是否覆盖 | `integrate.restart_schedule.file`、`.tintv`、`.tunit`、`.overwt`；可选 `.start` | 周期重启是 Gtool UR8，与最终 `restart.npz` 不同；`overwt` 是布尔；`MON`/`YEAR` 与日历策略组合有额外限制；`start` 六元素日期或 `null` |
| `&nmvdif` `vdifv`、`vdifd`、`vdift` | 各 20 个 `1.d3`（1000） | 涡度、散度、温度逐层垂直扩散特征时间（天），地面到顶层 | `integrate.dissipation.vdifv`、`vdifd`、`vdift` | 任一层值不大于零时关闭该变量的整套垂直扩散；`vdifq` 是 `python_lbm` 可选字段，脚本未设置 |
| `&nmbtdif` `tdmpc` | `tdmpc=0.` | 原版边界扩散参数 | 无对应配置键；不暴露 | 当前核查的 `tintgr` 干模式调用链未调用该无效设置；不要把它写成 `tfil` 或 `tefold_days` 的替代 |
| `&nmfrc` `ffrc`、`oper`、`nfcs` | `ffrc='$FRC'`；`oper=f`；`nfcs=1` | 初始扰动文件、开关、个例号 | `integrate.initial`（文件）、`integrate.initial_case`；`integrate.initial_vordiv` | `ffrc` → `initial`；`nfcs` → `initial_case`；`initial` 为 `null`/省略表示零初始扰动；`oper` 没有同名键，不能把它当作 `initial_vordiv` 的默认开关；`initial_vordiv` 默认 `true` 是独立的 Python/Vorticity-Divergence 处理选项 |
| `&nmsfrc` `fsfrc`、`ofrc`、`nsfcs`、`fsend` | `fsfrc='$SFRC'`；`ofrc=t`；`nsfcs=1`；`fsend=-1,1,30,0,0,0` | 定常强迫文件、开关、个例号、截止时间日期 | `integrate.steady`、`steady_enabled`、`steady_case`、`fsend` 或 `force_end_day` | `fsfrc`→`steady`，`ofrc`→`steady_enabled`，`nsfcs`→`steady_case`；`fsend` 首元素为负表示持续，非负日期可写六元素日期或用 `force_end_day`；两者互斥 |
| `&nmchck` `ocheck`、`ockall` | `ocheck=f`、`ockall=f` | 原版物理范围/有限值检查和详细输出开关 | `integrate.checks`、`integrate.checks_all` | `checks` 启用原版范围/有限值检查，`checks_all` 增加逐层平均信息；日志为 Python 格式，不复刻 `SYSOUT` |
| `&nmdata` `item`、`file` | `item='GRZ'`、`file=''` | 地形 Gtool 文件；空文件名表示不读地形 | `integrate.terrain` | 仅当 `item='GRZ'` 且 `file` 非空时对应静态 GRZ Gtool；当前只读入并记录输入哈希，不参与 CLASSIC 诊断输出；`file=''` 对应 `terrain: null`/省略；其他 `NMDATA` 字段固定、暂缓或不暴露 |
| `&nmhisd` `tintv`、`tavrg`、`tunit` | `tintv=1, tavrg=1, tunit='DAY'` | 历史采样间隔、平均窗口、单位 | `integrate.history_defaults.tintv`、`.tavrg`、`.tunit` | 作为后续 `history_files` 各变量的默认；配置需要 `history_files`；`history` 是普通日平均 NPZ 变量列表，不等同于逐变量 Gtool 文件 |
| `&nmhist` `item`、`file`、`tintv`、`tavrg`、`tunit` | `PSI/psi`、`CHI/chi`、`U/u`、`V/v`、`OMGF/w`、`T/t`、`Z/z`、`PS/p`；`tintv=1, tavrg=1, tunit='DAY'` | 逐变量历史输出文件名和采样/平均设置 | `integrate.history_files.<var>.file`、`.tintv`、`.tavrg`、`.tunit`；`<var>` 为 `psi/chi/u/v/w/t/z/p` | `OMGF→w`、`PS→p`；`tintv/tavrg/tunit` 可继承 `history_defaults`；`POUT` 不暴露；`python_lbm` 另有 `fact`、`dfmt`、`square`、`psmlt`、`start/end`、`xsel/ysel/zsel`、`diur` 等扩展字段，原脚本未全部使用 |

## SETPAR 预处理：背景态与强迫

原版 `SETPAR` 同时包含基本态和强迫生成参数。`python_lbm` 把两者拆成独立阶段：`basic`/`prepare_basic()` 和 `forcing`/`prepare_forcing()`。没有出现在下表的原版字段，按固定、暂缓或不暴露处理；不要把它们写成已实现配置。

| 原版位置/变量或 namelist | 原版示例值 | 含义/单位 | python_lbm 对应配置键/API/CLI/文件 | 差异/限制备注 |
|---|---|---|---|---|
| `SETPAR` `&nmncp`、`&nmbs`（ERA40 时 `&nmecm`）+ `ncepsbs` | `CNCEP`/`CNCEP2`/`CALT`、`KMO`/`NAVG`、输出 `cbs0`/`cbs` | 气候态数据、月份、基本态输出；原版工具写出 `bs/gt3` 或 `bs/grads` | `basic` 配置段：`basic.cncep`/`.cncep2`/`.cecm`/`.calt`/`.kmo`/`.navg`/`.ozm`/`.osw`/`.onh`/`.osh`/`.ousez`；`basic.cbs0`/`.cbs`；`model.prepare_basic()`；`LBM.prepare_basic()` | `python_lbm` 不调用 `ncepsbs`，不生成原版 `bs/grads` 目录结构；支持读取已有 Gtool 基本态；NCEP 的 `ousez=true` 需要 `calt`，ERA40 使用 `cecm` 且不接受 `ousez`/`cncep2`；其余字段见 [参数参考](../reference/parameters.md) |
| `SETPAR` `&nmfin` + `mkfrcng` | `cfg`/`cfm`、可选 `fact` | 强迫输出文件、可选矩阵谱文件；`mkfrcng` 的输入/输出参数 | `forcing.out`；`forcing.cfm` | `cfg`→`forcing.out`，`cfm`→`forcing.cfm`；`mkfrcng` 不使用 `nmfin.fact`，`python_lbm` 也不暴露该无效参数 |
| `&nmvar` | `ovor`/`odiv`/`otmp`/`ops`/`osph` | 选择涡度、散度、温度、地面气压、比湿强迫 | `forcing.ovor`、`.odiv`、`.otmp`、`.ops`、`.osph` | CLASSIC 布局写入 `v20,d20,t20,p1`，不写湿度记录；`oclassic=false` 是非默认非 CLASSIC 布局，不能当作已支持湿动力积分 |
| `&nmhpr` | `khpr=1`, `hamp`, `xdil=10`, `ydil=30`, `xcnt`, `ycnt` | 水平加热/强迫廓线类型和形状参数 | `forcing.khpr`、`.hamp`、`.xdil`、`.ydil`、`.xcnt`、`.ycnt` | `khpr` 允许 `1/2/5`；形状/默认约束见 schema；高层 `LBM.heating()` 是 Python 封装，不是 `&nmhpr` 的逐字段替代 |
| `&nmvpr` | `kvpr=2`, `vamp`, `vdil`, `vcnt`（另有 `azmannual`） | 垂直廓线类型和形状参数 | `forcing.kvpr`、`.vamp`、`.vdil`、`.vcnt`、`.azmannual`（适用时） | `kvpr` 允许 `1/2/3/5`；`kvpr=5` 需要 20 个 `azmannual`；`LBM.real_heating()` 和 `heating()` 是不同入口，不等同于这些 namelist |
| `&nmall` `owall` | 由脚本/默认决定 | 谱文件写成单记录或按纬向波数分记录 | `forcing.owall` | 只影响谱矩阵输出，不改积分核心 |
| `&nmcls` `oclassic` | `oclassic` | 选择 CLASSIC/非 CLASSIC 强迫布局 | `forcing.oclassic` | 默认积分核心是 CLASSIC；非 CLASSIC 布局不承诺湿动力或积分支持 |
| 现代 NetCDF/xarray/NumPy 强迫 | 原版 `mkfrcng` 没有同名入口 | 三维静态 `v`/`d`/`t`/可选 `q` 加 `p`，或气压层温度倾向 | `forcing.conversion`；`python -m python_lbm sigma-forcing ...`；`sigma_forcing`/`pressure_heating` 公开 API | 不是 `&nmfin`/`&nmhpr`/`&nmvpr` 的替代：要求显式字段单位、坐标、`sigma_convention`；v1 处理已有 σ 层的 `classic`/`classic_q`，v2 只做气压层→`classic_sig20`；`classic_q` 只由 v1 API/CLI 支持，干模式配置工作流只接受 `classic`；默认不自动守恒缩放 |

## 示例脚本之间的差异

不同示例脚本的流程相同，差别是脚本头部/参数中的示例值：

| 项目 | `linear-run.test.csh` 示例 | 另一示例脚本 | python_lbm 处理 |
|---|---|---|---|
| `LNHOME`/`LBMDIR` 示例 | `$LNHOME` 来自脚本中的用户安装路径；`RUN` 写 `$LNHOME/model/bin/linux/...` | `LNHOME` 为另一用户安装路径；`RUN` 写 `$LBMDIR/bin/$SYSTEM/...` | `python_lbm` 不读取这些变量；试验输入/输出按配置路径指定 |
| `BSFILE` | `$LNHOME/bs/gt3/ncepwin.t42l20` | `$LNHOME/bs/gt3/ncepwin.t42.y48-21` | 写 `integrate.basic_state` 或 `LBM.basic_state(file=...)` |
| `FRC`、`SFRC` | `$FDIR/f.t42.grd` | `$FDIR/frc.grd` | 分别写 `integrate.initial`/`integrate.steady`；两者可指向同一文件，但控制不同阶段 |
| `ddragv`/`ddragd`/`ddragt` | 示例起始 `1,1,1,5,15,30,...`，末端 `1,1` | 示例起始 `0.5,0.5,0.5,20,...`，末端 `1,1` | 原样转为 `integrate.dissipation.ddrag*` 的 20 元数组（单位天）；具体数值按试验选择 |
| 强迫 CDO 的 ctl 名 | `frc.ctl` | `frc_t42.ctl` | 原版 CDO 步骤没有直接对应；现代强迫用 `sigma-forcing convert ... --to netcdf`，旧 `.ctl` 不自动转换 |
| 注释行 | 含被注释的 T21 基本态/强迫示例 | 含被注释的 `erawin.t42l20` 等示例 | 注释行不是运行输入；不要把注释中的 T21 名称当成当前 T42 路径 |

参考脚本中 `TEND=31`、`delt=40`/`MIN`、`&nmhdif`、`&nmvdif`、`&nmbtdif`、`&nmchck`、`&nmhisd`、`&nmhist` 相同；`vdif*` 均为 20 个 `1.d3`。`oper=f`、`overwt=t`、`ofrc=t` 等开关在各示例脚本中也相同。

## python_lbm 入口与文件边界

- 当前操作入口：`model.run()`（一键）、`model.integrate()`（积分）、`model.postprocess()`（后处理）；含 `basic`/`forcing` 配置段时还可用 `model.prepare_basic()`、`model.prepare_forcing()`。高层 API 为 `LBM.basic_state()`、`LBM.forcing()`、`LBM.prepare_basic()`、`LBM.prepare_forcing()`、`LBM.integrate()`、`LBM.postprocess()`、`LBM.run()`。
- 原版 `SYSIN` 的每个 namelist 对应配置字段；`LBM` 的高层方法覆盖常见组合，但不覆盖所有原版字段。字段名、默认值、允许值见 [参数参考](../reference/parameters.md) 和 [API 参考](../reference/api/index.md)。
- 原版 `Output/SYSOUT` 的运行记录由 `manifest.json`、`stdout.log`、`stderr.log` 和 `run.json` 取代。`python_lbm.verify` 只检查源码树的历史 30 天基准，不是任意新试验的通用验证器；它不等价于 `SYSOUT` 或 `gt2gr` 的检查。
- `gt2gr` 和后处理输出的区别：原版 `gt2gr` 固定写 20 个气压层，`python_lbm` 默认后处理按自身配置写 `result.grd`/`prediction.nc`，并支持自定义气压层、压力边界、NetCDF 输出等扩展。扩展选项不是原版 `gt2gr` 的逐命令替代。
- 强迫场转换的现代入口是 `python_lbm.sigma_forcing`、`python_lbm.pressure_heating`、`python -m python_lbm sigma-forcing` 以及配置中的 `forcing.conversion`；它们不读取 `SETPAR`，也不把 `mkfrcng` 的参数转换成现代 NetCDF 语义。具体差异见 [强迫数据选择与准备](../user-guide/forcing.md)、[σ 层多变量强迫（NetCDF）](../tutorials/netcdf-forcing.md) 和 [气压层三维加热数据](../tutorials/pressure-heating.md)。

相关页面：

- [快速开始](../getting-started/quickstart.md)
- [受控对比试验：改变热源纬度](../tutorials/first-experiment.md)
- [YAML 配置与多任务批处理](../how-to/run-t42l20.md)
- [计算后端与 C++ 多线程](../how-to/use-cpp-backend.md)
- [输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)
- [强迫数据选择与准备](../user-guide/forcing.md)
- [参数参考](../reference/parameters.md)
- [文件格式](../reference/formats.md)
- [已知限制](../science/known-limitations.md)
