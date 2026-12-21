# python-lbm 配套背景资料 / Bundled climate data

三份文件是 python-lbm 项目从 NOAA 数据独立生成的 T42 配套输入。它们用于 1958–1997 年 NCEP 气候态试验。使用示例见用户手册中的「准备背景态」。

| 文件 | 内容 | 用途 |
|---|---|---|
| ncep.clim.y58-97.t42.grd | 12 个月的 T42 气候场，1958–1997 | NCEP 背景的月平均数据 |
| ncep.clim.y58-97.ps.t42.grd | 12 个月的 T42 地面气压（hPa） | 设置 ousez=False 时使用 |
| grz.t42 | ETOPO5 地形重网格及谱滤波结果（m） | 设置 ousez=True 时推算地面气压 |

它们由 python-lbm 自行处理，均与原版文件存在可测量差异。在科学研究中请记录具体所用数据。逐文件来源、生成步骤和 SHA-256 在 provenance.json 中，对原版归档的比较结果在 comparison.json 中。

## Data attribution and terms

- **NCEP/NCAR Reanalysis 1** data provided by NOAA Physical Sciences Laboratory, Boulder, Colorado, USA, from https://psl.noaa.gov/. Cite Kalnay, E., et al. (1996), The NCEP/NCAR 40-Year Reanalysis Project, Bulletin of the American Meteorological Society, 77, 437–471. Data catalog: https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html. NOAA usage and attribution: https://psl.noaa.gov/data/obs/download/Citation.html.
- **National Geophysical Data Center (1993)**. 5-minute Gridded Global Relief Data (ETOPO5). National Geophysical Data Center, NOAA. DOI: https://doi.org/10.7289/V5D798BF. Source: https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO5/TOPO/ETOPO5/ . Accessed 2026-12-21. ETOPO5 is a historical dataset used here to reproduce legacy-model terrain.

These are independently processed products by the python-lbm project. NOAA does not endorse python-lbm. The underlying NOAA source data retain their public-domain status where applicable. This distribution is provided for scientific computation and teaching.

## Rebuild the data

The supplied build_example_data.py is a standalone preprocessing script using the installed python-lbm, NumPy, SciPy and xarray. Obtain the seven monthly pressure-level NetCDF files and the regular 2.5° surface pressure NetCDF listed in provenance.json, as well as ETOPO5.DAT. Run from the distribution directory, for example:

    python data/build_example_data.py --pressure-dir raw/pressure --surface-pressure raw/pres.mon.mean.nc --etopo5 raw/ETOPO5.DAT --out-dir regenerated

The recorded input hashes identify the versions used for this release. New upstream data versions and numerical library versions can change the final checksums.
