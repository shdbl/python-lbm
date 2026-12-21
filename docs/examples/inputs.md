# 自备加热资料对照

先看资料的垂直坐标。只有经纬度，就需要指定加热如何随高度变化。已经有各层加热率，就保留原来的垂直信息。以下命令在 {download}`experiments.py <../tutorials/examples/experiments.py>` 所在目录运行，使用脚本生成的模拟资料。

(map)=
## 只有二维分布，怎么给模式加热？

运行 `python experiments.py map`。先在全球 5° 网格上放一对热源和冷源，分别位于赤道 150°E 和 150°W，再插值到 T42 网格。换自己的资料时，把 `q`、`lat`、`lon` 一起替换，核对南北方向和单位。

```{literalinclude} ../tutorials/examples/experiments.py
:pyobject: pattern
:language: python
```

调用 `model.real_heating(field, units="K/day", assume_target=True, kvpr=3, vamp=1)`，让各层使用相同加热率。这里已经做过网格转换，所以能声明 `assume_target=True`。若从文件读入二维场，可指定 `variable="Q"` 选择变量。柱积分加热量或降水率不能直接当成 K/day 使用。

该例各层加热强度相同，报告只列出一个并列峰值。第 1 天 500 hPa 最大升温约 0.1299 K。

(superposition)=
## 加热和冷却可以分开算再相加吗？

运行 `python experiments.py sum`。这个问题需要三组积分。先在**同一个模式网格**上拆分正负值，再固定背景、垂直分布和积分设置。

| 目录 | 输入 |
|---|---|
| `warm` | 保留正值，其余置零 |
| `cool` | 保留负值，其余置零 |
| `map` | 完整的加热和冷却分布 |

在每个格点计算 `map − (warm + cool)`。本次第 1 天 500 hPa 温度场的最大绝对残差约为 **2.17 × 10⁻⁸ K**。三组都从零扰动出发。若共用非零初始扰动，直接相加会把初始扰动的响应算两次。

这里检验的是同一背景下的线性叠加。风也可以逐分量相加，再计算风速。直接把两组风速大小相加会丢掉方向信息。

(pressure)=
## 有气压层加热率，怎样保留垂直结构？

运行 `python experiments.py pressure`。脚本用同一对水平热源和冷源，在 500 hPa 附近给出最大振幅，用来模拟一份三维资料。

```{literalinclude} ../tutorials/examples/experiments.py
:pyobject: pressure_field
:language: python
```

用 `model.heating(data=pressure_field(), vertical="pressure")` 把气压层加热转换到模式层。第 1 天 500 hPa 最大升温约 0.1886 K。这里和二维例子的垂直分布不同，两个数的差不能用来衡量插值误差。

换成自己的三维场时，直接传入已有 DataArray，无需再乘示例中的 `profile`。先选好时间或计算平均，气压从大到小排列，并覆盖模式需要的范围。详见[气压层资料要求](../tutorials/pressure-heating.md)。若手里已有模式 20 层上的涡度、散度、温度和对数地面气压倾向，请走[σ 层强迫流程](../tutorials/netcdf-forcing.md)。
