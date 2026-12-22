# 气压层加热转换（`python_lbm.pressure_heating`）

`python_lbm.pressure_heating` 把气压层三维静态温度倾向插值到 CLASSIC `SIG20` 垂直层表。日常试验直接用 `model.heating(data=..., vertical="pressure")` 即可（默认已开启单位换算和重网格）；本页函数用于单独检查插值结果或提前生成 `.grd` 文件。

参数说明、返回值和示例直接从源码 docstring 生成。

```{eval-rst}
.. autofunction:: python_lbm.pressure_heating.pressure_heating
```

```{eval-rst}
.. autofunction:: python_lbm.pressure_heating.convert_pressure_heating
```

## 相关页面

- [模式 σ 层强迫转换](forcing-v1.md) · [核心试验接口](model.md)
- [气压层三维加热数据](../../tutorials/pressure-heating.md) · [强迫数据选择与准备](../../user-guide/forcing.md)
- [参数参考](../parameters.md) · [方程与数值离散](../../science/equations.md)
