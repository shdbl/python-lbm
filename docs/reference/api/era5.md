# ERA5 与二维加热预处理（`python_lbm.era5`）

`python_lbm.era5` 用于校验和重网格二维加热场，以及从已平均的 ERA5 `DataArray` 构建 T42L20 基本态。参数说明和返回值直接从源码 docstring 生成。

```{eval-rst}
.. autofunction:: python_lbm.era5.prepare_heating
```

```{eval-rst}
.. autofunction:: python_lbm.era5.prepare_era5_basic
```

```{eval-rst}
.. autofunction:: python_lbm.era5.write_pattern
```

```{eval-rst}
.. autofunction:: python_lbm.era5.write_provenance
```

## 相关页面

- [强迫数据选择与准备](../../user-guide/forcing.md) · [准备与修改背景态](../../examples/background.md)
- [重网格](regrid.md) · [核心试验接口](model.md) · [参数参考](../parameters.md)
