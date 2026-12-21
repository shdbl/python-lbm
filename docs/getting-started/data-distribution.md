# 配套数据与分发说明

由于 python-lbm 尚未获得原版 LBM 配套数据的再分发许可，发行包中的 NCEP 气候态、地面气压和地形均由 python-lbm 根据 NOAA 原始资料独立生成。这些数据与原版 LBM 自带数据存在细微差异，整体空间分布和加热试验的响应非常接近，具体误差见本页末尾。

**推荐已经拥有原版 LBM 数据的用户优先使用原版配套文件**，尤其是在复现既有研究或比较两版模式的结果时。手头没有原版资料的用户，可以直接使用 python-lbm 自带的数据开展试验。原版文件的获取方式见[原版 LBM 网站](https://ccsr.aori.u-tokyo.ac.jp/~lbm/sub/lbm_4.html)。

## 配套数据包与安装方式

自制的 NCEP 气候态、地面气压与地形通过独立的纯数据包 `python-lbm-data` 分发，并作为 `python-lbm` 的默认依赖在 `pip install python-lbm` 时自动安装。Windows ZIP 发行包同样内附 `python_lbm_data-0.1.0-py3-none-any.whl` 以及解压目录 `data/` 下的镜像副本。

- 在任意工作目录下都可以直接调用 `model.basic_state(source="NCEP", months=(12, 1, 2))` 使用配套数据，无需手动拼接 `data/` 路径。
- 也可以通过 `python_lbm.data_dir()`、`python_lbm.data_file("ncep.clim.y58-97.t42.grd")`、`python_lbm.verify_data()` 或命令行 `python -m python_lbm data info` / `python -m python_lbm data verify` 查看目录和校验 SHA-256。
- 查找顺序依次为：环境变量 `PYTHON_LBM_DATA_DIR` → 已安装的 `python_lbm_data` 包 → 当前目录 `./data` → 源码仓库 `packaging/data`。

## 配套数据中有哪些气象资料？

`python-lbm-data`（以及 Windows ZIP 的 `data/` 目录）包含以下三个 python-lbm 独立生成的文件，未压缩合计约 36.4 MiB（wheel 压缩约 31.4 MiB）。

| 文件 | 内容 | 用途 |
| --- | --- | --- |
| `ncep.clim.y58-97.t42.grd` | 1958–1997 年共 12 个历月的气候平均场 | NCEP 背景态生成所需的风、温度、湿度、位势高度等气压层变量 |
| `ncep.clim.y58-97.ps.t42.grd` | 同期 12 个历月的地面气压，单位 hPa | 设置 `ousez=False` 时读取地面气压 |
| `grz.t42` | T42 网格的地表高度，单位 m | 默认 `ousez=True` 时用于推算地面气压 |

这些文件采用原版 LBM 兼容的格式，可用于[准备背景态](../examples/background.md)和[冬季加热试验](../tutorials/from-zero-lbm.md)。ERA40 资料需要用户自行准备，亦可使用已有的背景态文件。

## 如何换成原版 LBM 自带的数据？

若已从原版 LBM 获得相同名称的 T42 文件，可以将其放入发行包的 `data/` 目录，替换对应的自制文件。也可以保留两套数据，直接在 `model.basic_state()` 中指定原版文件的实际路径。

- `cncep` 指定 NCEP 月平均气候态文件。
- `calt` 指定原版地形文件 `grz.t42`（默认 `ousez=True`）。
- `cncep2` 指定原版独立地面气压文件，并设置 `ousez=False`。

参数设置及示例见[准备背景态](../examples/background.md)。

## 自制数据是如何生成的？

### NCEP 气候态与地面气压

原始资料为美国 NOAA Physical Sciences Laboratory 提供的 NCEP/NCAR Reanalysis 1。[数据目录](https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html)

1. 下载 2.5° 网格的气压层月平均位势高度、相对湿度、比湿、气温、纬向风、经向风、垂直速度和地面气压，共八个 NetCDF 文件。
2. 提取 1958 年 1 月至 1997 年 12 月的 480 个月，对每一个历月分别进行 40 年算术平均，得到 12 个月的气候态。
3. 将气温转换为 K、比湿转换为 kg/kg，并将各气候场双线性插值到 T42 Gaussian 网格（128 经度 × 64 纬度）。地面气压以 hPa 保存。
4. 按原版 LBM 兼容的 GTOOL 格式分别写出气压层和独立地面气压文件。

### 地形

原始资料为 NOAA National Geophysical Data Center 提供的 ETOPO5（5 弧分全球地形）。[数据记录与 DOI](https://doi.org/10.7289/V5D798BF)

1. 读取 ETOPO5 原始全球高程，将负高程设为零。
2. 对 T42 Gaussian 网格内的原始高程进行面积加权平均。
3. 进行球谐谱变换、T42 谱截断及两次四阶谱滤波，再转换为格点高度并写出 `grz.t42`。

## 数据许可与分发

项目直接使用 NOAA 的原始资料，独立完成上述处理，并随安装包分发生成的数据。NOAA PSL 的使用政策说明，政府服务器上的资料在没有特别标注时属于公共领域，可自由使用。分发时应保留来源信息，注明 python-lbm 的加工过程，避免将加工结果表述为 NOAA 官方产品或暗示 NOAA 对项目的认可。[NOAA 数据使用与引用政策](https://psl.noaa.gov/data/obs/download/Citation.html)


使用这些资料开展研究时，请引用下列原始数据来源，并记录具体的 python-lbm 数据版本。

- Kalnay, E., et al. (1996). The NCEP/NCAR 40-Year Reanalysis Project. *Bulletin of the American Meteorological Society*, 77, 437–471. NCEP/NCAR Reanalysis 1 由 NOAA PSL 提供，[资料目录](https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html)。
- National Geophysical Data Center (1993). *5-minute Gridded Global Relief Data (ETOPO5)*. NOAA. [DOI 10.7289/V5D798BF](https://doi.org/10.7289/V5D798BF)。

## 如何重新生成？

发行包的 `data/` 目录另附以下文件。

| 文件 | 用途 |
| --- | --- |
| `README.md` | 原始资料来源、引用和重建说明 |
| `provenance.json` | 原始下载地址、生成方法及输入输出 SHA-256 |
| `comparison.json` | 原版与自制数据的逐项比较结果 |
| `build_example_data.py` | 生成三份 T42 数据的 Python 脚本 |

如果需要重新生成，先按照 `provenance.json` 中的地址下载各气压层变量的 NetCDF 文件、地面气压 NetCDF 文件及 ETOPO5.DAT，并核对 SHA-256。在安装 python-lbm 后，从发行包解压目录运行

```powershell
python data/build_example_data.py --pressure-dir raw/pressure --surface-pressure raw/pres.mon.mean.nc --etopo5 raw/ETOPO5.DAT --out-dir regenerated
```

生成文件保存在 `regenerated/`。上游数据版本和数值库版本可能影响输出的校验值。

{download}`下载数据来源与版本记录 <../../packaging/data/provenance.json>`


## 自制数据与原版 LBM 的误差对比

以下验证以原版 LBM 自带数据为参考，比较自制数据与原版数据在原始输入、冬夏季背景态以及相同配置下的 30 天加热试验响应上的差异。总体分布肉眼几乎不可区分，第 30 天 200 hPa 位势高度扰动 RMSE 为 1.1 m、纬向/经向风扰动 RMSE 约 0.12 m/s、气温扰动 RMSE 为 0.033 K。

详细空间对比图、逐变量均方根误差表与完整统计文件下载见[自制数据与原版 LBM 的对比](../science/bundled-data.md)。
