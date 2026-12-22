# Windows 安装

python-lbm 支持 64 位 Windows 的 CPython 3.9–3.12，可通过 PyPI 联网安装，也可使用 Windows ZIP 发行包安装。缺少的依赖会从软件源下载，无需自行编译。**当前 0.1.1 版本仅预构建 Windows x86-64 wheel，Linux / macOS 暂未官方支持或验证**（源码包虽含 C++ 源代码，但跨平台编译未列入本版本验证范围）。

## 从 PyPI 安装

使用 Windows 64 位 Python 3.9–3.12。在 PowerShell 中运行下面的安装命令（会自动安装 `python_lbm`、配套数据包 `python-lbm-data` 与常用依赖）：

```powershell
python -m pip install python-lbm
```

安装完成后，可选运行下面的命令检查版本、网格与配套数据：

```powershell
python -c "import python_lbm as lbm, xarray; print(lbm.__version__, lbm.TARGET_LAT.size, lbm.TARGET_LON.size)"
python -m python_lbm data verify
```

看到 **`0.1.1 64 128`** 且三份配套数据校验通过，说明可以导入 python-lbm、xarray 与 `python-lbm-data`，网格有 64 个纬度、128 个经度。检查无需启动积分。

安装 `python-lbm` 会自动同时安装纯数据包 `python-lbm-data`（内含自制 NCEP 气候态、地面气压和地形资料）以及 `xarray`、`netCDF4` 等常用依赖。在任意工作目录都可直接使用 `model.basic_state(source="NCEP", months=(12, 1, 2))`；详细来源、校验与重建方法见[配套数据与分发说明](data-distribution.md)和[与原版的误差对比](../science/bundled-data.md)。

## 从 Windows ZIP 离线安装

使用本地发行包时，获取 `python-lbm-0.1.1-Windows-x64.zip`，右键选择“全部解压”，打开解压后的 `python-lbm-Windows/` 文件夹，在能看到 `.whl` 文件的这一层打开 PowerShell。先运行下面的安装命令，再执行上一节的后两行检查命令：

```powershell
python -m pip install --find-links . python-lbm==0.1.1
```

解压后的 `python-lbm-Windows/` 根目录包含 `install.cmd`、`python_lbm` 与 `python_lbm_data` wheel、`examples/` 示例脚本、`quickstart.py`、`replay.py`、配套 `data/`、`manual/index.html` 本地文档与 `SHA256SUMS.txt`；直接运行 `.\install.cmd` 也可完成安装，两种方式任选一种即可。安装会自动包含纯数据包 `python-lbm-data`。在该目录中可直接运行 `python examples/winter.py` 生成冬季背景并做加热试验；若已有自己的基本态和强迫文件，把脚本中的 `model.basic_state(...)`、`model.forcing(...)` 路径换掉即可。

## 运行结果对照图

下图来自 NCEP 冬季基本态定常加热 30 天对照试验。两列分别是原版和 python-lbm 算出的第 30 天 200 hPa 位势高度扰动，单位为米。红色表示高于基本态，蓝色表示低于基本态。

![NCEP 冬季基本态定常加热试验第 30 天 200 hPa 位势高度扰动对照](../_static/case-a-z200.png)

{ref}`查看完整对照图 <day30-maps>` · [从原版 LBM 到 python-lbm](../tutorials/from-zero-lbm.md)

手头没有资料时，可以[用自带脚本画出第一张图](first-map.md)。已有基本态文件时，可以先[跑一天加热试验](quickstart.md)。

## 检查加速功能和常见问题

运行 `python -m python_lbm native check` 可以查看当前环境能否使用加速功能。

| 现象 | 处理 |
|---|---|
| `HAS_NATIVE: True` | C++ 扩展可以加载。实际运行后端见 [计算后端与线程设置](../how-to/use-cpp-backend.md)。 |
| `HAS_NATIVE: False` | 查看 `Import error`。Windows C++ 包需要 AVX2 和 FMA3。扩展不可用时 `auto` 可使用 Python。 |
| `No matching distribution` | 检查安装来源（PyPI 联网或本地包目录）、报错中的包名、解释器版本和位数。`cp310` 对应 Python 3.10。若缺少依赖，检查 pip 软件源。 |
| `ModuleNotFoundError` | 比较 `python -m pip show python-lbm` 的路径与当前解释器。Jupyter 请确认内核，安装后重启内核。 |

## 重新安装和完全离线安装

如果能导入 python-lbm，但找不到 `sigma_forcing` 或 `pressure_heating`，请只更新 python-lbm 包，保留当前环境已经安装的依赖。联网时运行：

```powershell
python -m pip install --force-reinstall --no-deps python-lbm==0.1.1
```

在本地 ZIP 解压目录中运行时，把这一行改为：

```powershell
python -m pip install --no-index --find-links . --force-reinstall --no-deps python-lbm==0.1.1
```

如需完全离线安装（前提是目标环境已具备 `numpy`、`cftime`、`scipy`、`netCDF4`、`PyYAML`、`xarray`、`psutil`、`pint` 等全部依赖；本地目录含 `python_lbm` 与 `python_lbm_data` 两个 wheel）：

```powershell
python -m pip install --no-index --find-links . python-lbm==0.1.1 python-lbm-data==0.1.1
```

使用 Jupyter 时，更新后请重启内核。

## 建立独立环境

如果希望保留原有的科研环境，可用已安装的 Python 3.11 创建新环境。下面的命令直接调用环境内的解释器，无需更改 PowerShell 执行策略。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install python-lbm
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m python_lbm native check
```

使用本地 ZIP 发行包时，可在解压目录将第二行改为 `.\.venv\Scripts\python.exe -m pip install --find-links . python-lbm==0.1.1`。

本手册后文的 `python` 均指安装 python-lbm 的解释器。可用 `python -c "import python_lbm as a; print(a.__version__, a.__file__)"` 确认版本和位置，避免在源码目录中误加载本地文件。
