# 配套示例数据定位与校验（`python_lbm.data`）

`python_lbm` 依赖纯数据包 `python-lbm-data`，安装时会自动随主包一起安装 NOAA NCEP/NCAR R1 气候态、地面气压与 ETOPO5 地形示例数据。`python_lbm.data` 提供统一的数据路径查找与哈希校验入口，在 PyPI 安装环境、Windows ZIP 解压目录和源码仓库下均可使用。

```{eval-rst}
.. automodule:: python_lbm.data
   :members: DATA_FILES, data_dir, data_file, data_provenance, verify_data
   :undoc-members:
```

## 查找顺序

`data_dir()` 按以下优先级查找包含全部三份配套文件的目录：

1. 环境变量 `PYTHON_LBM_DATA_DIR`（若已设置且非空）；
2. 已安装的配套包 `python_lbm_data`（`pip install python-lbm` 时通过 `python-lbm-data` 依赖自动安装）；
3. 当前工作目录下的 `data/`（如 Windows 发行包解压根目录）；
4. 源码仓库下的 `packaging/data/`。

在 `LBM.basic_state(source="NCEP", ...)` 中省略 `cncep` 时，会自动调用该定位逻辑填充配套的 `ncep.clim.y58-97.t42.grd`，并根据 `ousez` 默认填充 `grz.t42`（`ousez=True`）或 `ncep.clim.y58-97.ps.t42.grd`（`ousez=False`）。

## 常用示例

```python
from python_lbm import LBM, data_dir, data_file, verify_data

print(data_dir())
print(data_file("ncep.clim.y58-97.t42.grd"))
verify_data()

# 直接使用配套 NCEP 气候态和地形构建冬季背景
model = LBM(workdir="runs/winter")
model.basic_state(source="NCEP", months=(12, 1, 2))
```

## 相关页面

- [配套数据与分发说明](../../getting-started/data-distribution.md)
- [自制数据与原版 LBM 的对比](../../science/bundled-data.md)
- [准备背景态](../../examples/background.md)
- [模型与结果](model.md)
- [命令行参考](../cli.md)
