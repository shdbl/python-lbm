# 常见报错与排错

本页汇总安装、运行试验和后处理绘图时最常遇到的问题。更详细的安装说明见[Windows 安装](../getting-started/installation.md)，模型限制见[已知限制](../science/known-limitations.md)。

## 安装与环境

| 现象 | 原因 | 处理 |
|---|---|---|
| `No matching distribution found` | Python 版本不在 3.9–3.12 范围、不是 64 位，或平台不是 Windows | 检查 `python --version` 与位数；0.1.0 仅预构建 Windows x86-64 wheel，Linux / macOS 暂未官方支持。 |
| `ModuleNotFoundError: No module named 'python_lbm'` | 运行脚本/Jupyter 所用的解释器与 `pip install` 的环境不一致 | 运行 `python -m pip show python-lbm` 核对路径，Jupyter 请确认并重启内核。 |
| `ModuleNotFoundError: No module named 'matplotlib'` | `matplotlib` 是可选绘图依赖，不会随 `python-lbm` 自动安装 | 执行 `python -m pip install matplotlib`。 |
| `HAS_NATIVE: False` | 当前 CPU 不支持 AVX2/FMA3，或原生扩展无法加载 | 查看 `python -m python_lbm native check` 输出的 `Import error`；`auto` 后端会自动回退到 Python 运行。 |

## 运行与输入

| 现象 | 原因 | 处理 |
|---|---|---|
| 目标文件或输出目录已存在 | `python_lbm` 默认拒绝覆盖已有结果 | 为每次新试验指定新的 `workdir`；若需断点续跑，请使用相同配置并显式开启 `resume=True`。 |
| 多天积分出现 `NaN`、发散或提示风速异常 | 使用了过大的固定步长 | 长期积分建议保留自适应调步，例如 `time_step={"delt": 40, "tunit": "MIN", "inistp": 2, "intcal": 120}`，并在 `steps.csv` 中查看实际步长。 |
| 加热响应量级差了约 86400 倍 | 混淆了 `K/day` 与 `K/s` | `model.heating(amplitude=...)` 的单位是 `K/day`，写入 GRD 时会自动换算为 `K/s`；已有 GRD 文件不要再次除以 86400。 |
| 自备 NetCDF 强迫转换报错 | 缺少显式单位、坐标名未声明、含时间维，或目标 σ 气压超出源数据气压范围 | 转换前先在外部选取或平均时间维，并核对单位与垂直坐标范围（不外推）。详见[强迫数据选择与准备](forcing.md)。 |
| 启用 `oraycl` 后 C++ 后端报错 | 风依赖 Rayleigh 阻尼仅在 Python 后端实现 | 显式选择 Python 后端运行。 |
| 运行状态不是 `succeeded` | 某阶段校验失败或底层报错 | 先打开输出目录中的 `manifest.json` 定位中断阶段，再查看对应日志 `stderr.log` 和 `stdout.log`。 |

## 结果与绘图

| 现象 | 原因 | 处理 |
|---|---|---|
| 画图时色标范围异常巨大（出现 `-999` 最小值） | 底层 `.grd` 与关闭自动掩膜读取 `.nc` 时，地下气压层以 `-999` 标记缺测 | `xarray` 默认按 `_FillValue=-999` 自动转为 `NaN`；若读 `.grd` 或设置了 `mask_and_scale=False` / `set_auto_mask(False)`，需用 `.where(da != -999)` 手动屏蔽。 |
| 数值与预期“总场”相差很大 | 输出变量是相对于基本态的**扰动量** | 不要直接将 `u`、`v`、`t`、`z` 当作绝对气象场解释；详见[核心概念](concepts.md)。 |
| 30 天试验只输出了 30 天，但原版脚本写的是 `TEND=31` | 原版 `TEND=31` 表示从 1 日 0 时积到 31 日 0 时 | 对应 `python_lbm` 的 `days=30`，不是 `days=31`。 |
