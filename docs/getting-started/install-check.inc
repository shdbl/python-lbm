使用 Windows 64 位 Python 3.9–3.12。在 PowerShell 中运行下面的安装命令（会自动安装 `python_lbm`、配套数据包 `python-lbm-data` 与常用依赖）：

```powershell
python -m pip install python-lbm
```

安装完成后，可选运行下面的命令检查版本、网格与配套数据：

```powershell
python -c "import python_lbm as lbm, xarray; print(lbm.__version__, lbm.TARGET_LAT.size, lbm.TARGET_LON.size)"
python -m python_lbm data verify
```

看到 **`0.1.0 64 128`** 且三份配套数据校验通过，说明可以导入 python-lbm、xarray 与 `python-lbm-data`，网格有 64 个纬度、128 个经度。检查无需启动积分。
