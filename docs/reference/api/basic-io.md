# 基本态文件的检查与转换

拿到已有的 T42L20 背景场，先查看变量、单位和坐标。确定需要换格式时，再写出新文件。

```python
from python_lbm import inspect_basic, validate_basic, convert_basic

source = "ncepwin.t42l20"
print(inspect_basic(source))
validate_basic(source)
# 只有需要用 xarray 分析背景时才需要另存 NetCDF。
convert_basic(source, "winter-background.nc", output_format="netcdf")
```

`read_basic` 读取数据，`write_basic_gtool` 和 `write_basic_netcdf` 分别写出 Gtool3 和 NetCDF。格式检查通过后，仍需核对所选季节、资料来源和物理量定义。准备月平均资料时请看[从原版 LBM 到 python-lbm](../../tutorials/from-zero-lbm.md)。

```{eval-rst}
.. automodule:: python_lbm.basic_io
   :members: BasicCoordinates, BasicState, BasicStateError, inspect_basic, validate_basic, read_basic, convert_basic, write_basic_netcdf, write_basic_gtool
   :imported-members:
   :undoc-members:
```

## 进阶：保存底层生成器返回的背景态（内部辅助）

> 常规 `BasicState` 对象请使用上面的 `write_basic_gtool` 或 `write_basic_netcdf`；`python_lbm.make_basic.save` 属于内部保存辅助函数。

~~~{eval-rst}
.. autofunction:: python_lbm.make_basic.save

   :param fields: 背景生成器返回的字典，含 GAU、GAV、GAT、GAPS、GAQ；风、温度和比湿场的形状为 (20, 64, 128)，地面气压为 (1, 64, 128)。
   :param cbs0: 输出 Gtool 背景态文件，默认不写。
   :param cbs: 输出 GrADS 大端 float32 记录文件，默认不写。

   可根据需要指定其中一个或两个输出路径。若使用 BasicState 对象，请选择 :func:`python_lbm.basic_io.write_basic_gtool` 或 :func:`python_lbm.basic_io.write_basic_netcdf`。
~~~

## 相关页面

- [模型与结果](model.md)
- [准备背景态](../../examples/background.md)
- [从原版 LBM 到 python-lbm](../../tutorials/from-zero-lbm.md)
- [文件格式](../formats.md)
- [参数参考](../parameters.md)
