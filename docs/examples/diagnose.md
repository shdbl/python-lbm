# 逐日演变与单点诊断

在 {download}`experiments.py <../tutorials/examples/experiments.py>` 所在目录运行 `python experiments.py daily`。热源连续维持三天。先看每天的响应是否还在变化，再决定是否需要更长的积分。

| 日平均 | 500 hPa 最大升温（K） | 200 hPa 最大风扰动（m/s） | 500 hPa 最小 ω（hPa/s） |
|---|---:|---:|---:|
| 第 1 天 | 0.3561 | 0.4409 | −0.000303 |
| 第 2 天 | 0.6288 | 1.1044 | −0.000340 |
| 第 3 天 | 0.7746 | 1.6990 | −0.000363 |

ω 为气压速度，负值表示上升。这里先对日平均风扰动的两个分量求合成大小，再取全球最大值。表中三个极值可能出现在不同位置，也可能逐日移动。三天内高空风扰动还在增强，这段结果不足以判断稳态。

## 想知道某个地方的变化怎么办？

无需重新积分。在脚本目录新建一个 Python 文件，把下面的文件夹名换成终端打印的实际路径。示例取最靠近北纬 20°、180° 的格点，并打印实际经纬度。

```python
from pathlib import Path
import numpy as np
from experiments import TARGET_LAT, TARGET_LON, read, layer

result, fields = read(Path("LBM_替换为实际目录") / "base", 3)
j = np.argmin(abs(np.asarray(TARGET_LAT) - 20))
i = np.argmin(abs(np.asarray(TARGET_LON) - 180))
print(TARGET_LAT[j], TARGET_LON[i])
# 每个数组按日、纬度、经度排列。保留时间维，固定位置。
for name, level in [("t", 500), ("z", 200), ("psi", 200), ("w", 500)]:
    print(name, level, layer(fields, name, level)[:, j, i])
```

`t` 是温度扰动（K），`z` 是位势高度扰动（m），`psi` 是流函数扰动（m²/s），`w` 是气压速度扰动（hPa/s）。把最后的 `[:, j, i]` 换成 `[:, j, :]`，可以沿同一纬圈追踪不同经度的变化。

**这个格点和全球极值给出的印象一样吗？** 实际选中的是 20.93°N、180°。三天的 500 hPa 温度扰动依次约为 0.067、0.157、0.195 K。当地的 ω 三天都为正，说明这里是下沉扰动。表中每天都有负的最小 ω，只能说明别处有上升扰动。研究特定地区时，应该固定位置或区域再比较。

## 脚本如何计算表中各列？

```{literalinclude} ../tutorials/examples/experiments.py
:pyobject: diagnose
:language: python
```

本组示例直接读取 `integration/result.grd`，没有生成 NetCDF。日常试验若保留默认 NetCDF 输出，可按[分析试验结果](results.md)中的 Result.open 和 xarray 用法只取需要的变量。要延长积分，请先看[恢复中断与重启文件](../user-guide/history-and-output.md)的区别。
