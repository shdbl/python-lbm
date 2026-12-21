# 原版 Fortran 映射

本页对照原版 T42L20 CLASSIC 的过程、数组、单位与 `python_lbm` 实现，并说明原版运行脚本/namelist 到 Python 配置的迁移入口。当前配置字段、默认值和限制见[参数参考](../reference/parameters.md)。

原版源码来自 `ln_solver2.3` 归档；实际目标可执行文件是 `ctintgr`，由 `proj/tintgr/Mkinclude` 选择 SPECIAL 对象。源码中存在某个过程，不代表它参与了目标程序的运行路径；条件编译和构建配置也会排除部分通用分支。

## 核心调用链

原版干模式的主要路径为：

```text
atmmain.F 的 ATMOS
  └─ proj/tintgr/aadmn-2.F 的 ATMOS
      └─ proj/tintgr/dadmn-2.F 的 DYNMCS
          ├─ dterm-2.F 的 DYNTRM：倾向计算
          ├─ proj/tintgr/dstep-2.F 的 DYNSTP：半隐式推进
          │   └─ dintg-2.F 的 TINTGR
          └─ dsetd-2.F、dsetv.F、dhydr.F 等：扩散、垂直结构、位势
```

`python_lbm` 把这条链拆成若干可测试的 Python 模块；C++ 原生核实现同一离散公式，但不保留 Fortran 调用结构。

| 原版过程/文件 | 作用 | `python_lbm` 对应 |
|---|---|---|
| `atmmain.F` → `aadmn-2.F` → `dadmn-2.F` | 主控、读入、配置、时间循环 | `python_lbm.run.trajectory`、`python_lbm.workflow.run_stage` |
| `dterm-2.F` `DYNTRM`、`dgdyn-2.F` | 动量、连续方程、温度/湿度倾向 | `python_lbm/dynamics.py`（`Dynamics.tendency`、`continuity`、`centered`、`thermal`） |
| `dsetd-2.F` `DSETDF` / `DMTRIX`、`dintg-2.F` `TINTGR`、`dadvn.F` | 扩散/Rayleigh 系数、半隐式矩阵、时间推进 | `python_lbm/integrator.py`（`horizontal_rates`、`vertical_diffusion`、`Stepper`）、`python_lbm/nmdcor.py`、`python_lbm/rayleigh.py` |
| `admin/asets.F` `SETSI`、`dynamics/dsetv.F`、`dynamics/dhydr.F` | σ 层/半层、垂直矩阵、位势/虚温 | `python_lbm/vertical.py`（`VerticalProfile`、`Implicit`、`SIG`/`DS`） |
| `dsetd-2.F` 的 `RAYLC`/`G2W`、`util/usphe.F`、`util/uspst.F` | 风依赖 Rayleigh、谱变换、基函数 | `python_lbm/rayleigh.py`、`python_lbm/spectral.py`、`python_lbm/vector.py` |
| `dynamics/dvect.F`、`dsetc.F` | 梯度、涡度/散度投影、风反演 | `python_lbm/vector.py`（`VectorT42`） |
| `admin/apcon.F` `NMPCON`、`PCONST` | 物理常数及派生 EPSV/EPSVT | `python_lbm/constants.py`；每试验 `VerticalProfile`/`Dynamics` |
| `dynamics/ddifc.F` `CORDIF`/`CORFRC`、`proj/tintgr/dstep-2.F` `NMDCOR` | p 面扩散修正与摩擦加热 | `python_lbm/nmdcor.py`；Python 与 C++ 均实现 |
| `solver/util/gt2gr.f` `S2P`/`SPLINE` | σ 层到气压层输出 | `python_lbm/pressure.py`（默认 `gt2gr` 语义） |
| `io/is2po.F` `SPINTP`、`io/icord.F` `HQCNMZ` | 历史 POUT 的 SPINTP 与气压坐标 | 仅作为 `pressure.py` 的 `spintp` 扩展语义；POUT 不暴露，见限制 |
| `io/ihist.F`、`io/ihsub.F`、`io/iavrg.F`、`io/igtio.F` | 历史采样、平均、选择、DIUR、Gtool 写出 | `python_lbm/history.py`、`python_lbm/gtool.py` |
| `proj/tintgr/astrt-2.F` `WRRSTR`/`WRGDST`、`io/istrt.F` `OPNRST`、`util/ucaln.F` `OINTVL` | 重启双槽、周期与 START 相位 | `python_lbm/restart.py`、`python_lbm/run.py`、`python_lbm/calendar_policy.py` |
| `solver/util/ncepsbs.f`、`ecmsbs.f`、`mkfrcng.f` | NCEP/ERA40 基本态、强迫生成 | `python_lbm/make_basic.py`、`python_lbm/make_forcing.py`、`python_lbm/regrid.py` |
| `io/idiag.F`、`io/ddiag.F` | 诊断输出（含历史 `z`、流函数/速度势等） | `python_lbm/run.py::diagnostics`、`python_lbm/history.py`；诊断格式不逐行复制 |
| `solver/util/redist.f` | 已有 AMATRIX 列组重排 | `python_lbm/redistribute.py`、`redistribute` 阶段 |
| `admin/astup.F`、`util/ucaln.F` | NMCALN/NMTIME 日历与时长 | `python_lbm/calendar.py`、`python_lbm/calendar_policy.py` |

`ctintgr` 的目标选项会排除部分通用库分支（例如 convection 和 `NMSFRC.OSSTF` 的读取分支），因此“源码中存在”不等于“目标模式中有效”。当前可配置范围见[参数参考](../reference/parameters.md)，模型边界见[已知限制](known-limitations.md)。

## 数组、层序与单位

`python_lbm` 的数组布局与原版 Fortran 不同：Fortran 数组通常是 `(I,J,K)`（经度、纬度、层）并带一维重复边界列，Python 数组通常为 `(K, J, I)`，最后两轴是 `(lat, lon)`。

| 对象 | 原版顺序 | Python 顺序 | 单位 |
|---|---|---|---|
| 基本态 Gtool | `GAU,GAV,GAT,GAPS,GAQ`，每项按层/纬/经 | 读取后为 `State`；`u,v,t,q` 为 `(20,64,128)`，`p` 为 `(64,128)` | m/s、K、hPa、kg/kg |
| 强迫 GRD | `v20,d20,t20,p1`（61 平面） | `io` 读取为 0 基变量平面；`t=K/s`、`p=s⁻¹`（对数地面气压倾向） | v,d: s⁻²；t: K/s；p: s⁻¹ |
| 模式状态 | `GAT` 为扰动；`GAPS` 为扰动地面气压 | `State`：`u,v,t` `(20,64,128)`；`p` `(64,128)`；`q` `(20,64,128)` | 与基本态相同 |
| 谱系数 | 按纬向波数 `m`、总波数 `n` 的槽位 | `list[m]`，形状 `(20, 43-m)`，索引 `l=n-m` | 场的单位乘立体角归一化 |
| 历史/重启 | Gtool3，`UR4/UR8`，每记录 `(层,64,128)` | `history`/`restart` 写出相同层序；其余轴为 N→S 纬度 | 历史 float32；重启 `UR8` |
| 气压层结果 | `gt2gr` 固定 20 层 | 默认相同；自定义层为 `(levels,64,128)` | hPa / 变量原单位 |
| 地形 | Gtool `GRZ`/m | `integrate.terrain` 读取；当前只记录哈希，不作为 CLASSIC 趋势项 | m |

纬度为高斯节点，Python 中第一行是最北端；经度为 `k·360/128`，不含 360 端点。原版在若干历史/RAYLC 路径中会使用第 129 个重复经度列，Python 在需要保留该行为的 `rayleigh.py` 中显式构造；普通谱变换只用前 128 列。

谱系数在代码中按 `m=0…42` 分组；`n` 从 `m` 到 42，组内索引 `l=n-m`。Fourier/球谐变换的归一化细节见[方程](equations.md)。

## 原版脚本与参数映射

原版 `linear-run.test.csh` 展示了典型的准备、积分和后处理流程。`python_lbm` 没有对应的 csh 驱动或同名 Fortran 可执行程序，迁移时应先确定任务，再选择配置阶段、Python API 或公开 CLI。

逐项脚本变量、namelist 字段和现代入口的对照集中在[原版字段映射参考](../reference/original-workflow.md)。当前配置字段、默认值和拒绝条件集中在[参数参考](../reference/parameters.md)。本页只保留数值算法与代码结构的映射。

常见流程对应关系如下

| 原版任务 | `python_lbm` 入口 | 主要差异 |
|---|---|---|
| 由气候态准备基本态 | `basic` 阶段、`LBM.prepare_basic()` | 输入文件、选择规则和输出路径由 Python 配置显式给出 |
| 生成或转换强迫 | `forcing` 阶段、`LBM.prepare_forcing()`、`sigma_forcing` 和 `pressure_heating` | 现代转换要求明确声明坐标、单位和垂直层约定 |
| 积分 | `integrate` 或 `run` 阶段、`LBM.integrate()`/`LBM.run()` | Python/C++ 后端执行相同的目标离散，日志和产物组织方式不同 |
| 结果导出 | `postprocess` 阶段、`Result.to_netcdf()` | 内置 GRD/NetCDF 写出，不依赖外部 `gt2gr` 或 CDO |

## 生成器、基本态与诊断

- `make_basic` 对应 `ncepsbs.f`/`ecmsbs.f`：NCEP 月窗累加、浮点月平均、`Z2PS`/`P2S`/`SPLINE`、ERA40 的 `TS/QS`、`SLP→Ps`、`SPECSM`、Gtool/GrADS 写出（其中 `SPECSM` 的 T42 平滑按原版 `ACOPY` 语义只作用于底层）。
- `make_forcing` 对应 `mkfrcng.f`：`khpr`、`kvpr`、`owall`、`oclassic`、`legacy_index`、`s2d`；`khpr=5` 的真实热源 pattern 采用修正行距索引作为默认，`legacy_index=true` 才复现原版归档错位。
- `regrid.py`/`era5.py` 是现代输入接口，不是原版 Fortran 程序的逐过程移植；它们检查坐标/单位并调用相同的 `z2ps`/`p2s`/`specsm` 规则。
- 诊断 `z` 是扰动虚温的静力位势高度响应（`profile.height(virtual_perturbation)`），不叠加地形；原版 `ddiag.F` 在计算 `Z` 前清零 `GDZS`。原版历史 `z` 的地形输出差异已作为历史缺陷记录并修正；当前正式的原版个例对照见[验证](validation.md)。
- `w` 是 `Dynamics.tendency` 返回的 `omega` 诊断，`psi/chi` 由当前 A/B 两时间层风反演；具体时序见 `python_lbm/run.py::diagnostics`。

## 明确的边界

1. 目标 `ctintgr` 之外的项目/库分支（湿动力、稳态矩阵求解、其他网格或分辨率）不在本页的“已映射”范围内。
2. `NMHIST/NMHISD.POUT` 在 CLASSIC 线性异常模式的目标实现中存在输入地面气压语义缺陷；Python 不实现、不暴露，也不把 POUT 当作可用选项。
3. `NMHIST/NMHISD.SQUARE`、`PSMLT`、`X/Y/ZSEL`、`DIUR`、`START/END` 的原版组合存在未逐项覆盖的边界；当前已验证范围见 [验证](validation.md)。
4. `NMRSTR.CLASS/DFMT`、`NMINIT.CLASS/DFMT` 未暴露；`NMRSTR.FILE` 的 Python 周期 Gtool 与最终 NPZ 不是原版单一路径的替代。
5. `ORAYCL` 仅 Python 后端；`NMDCOR.OQPDIF` 仅单一 `q`；`NMCALN` 非标准时钟、策略模式 MON/YEAR 历史/重启、NetCDF 策略后处理等按配置拒绝。
6. `TP`、`HPLEV` 等字段的标签/元数据映射不能替代原版 `gt2gr` 的数值路径；原版 `gt2gr` 只读取 `NMFGT/NMBS/NMCLS`，固定写 20 个气压层。

试验流程见[从原版 LBM 到 python-lbm](../tutorials/from-zero-lbm.md)，字段级对应关系见[原版字段映射参考](../reference/original-workflow.md)，已验证与未验证的范围见[验证范围与证据](validation.md)和[已知限制](known-limitations.md)。
