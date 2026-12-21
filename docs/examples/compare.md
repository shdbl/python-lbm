# 单因子对比试验

在 {download}`experiments.py <../tutorials/examples/experiments.py>` 所在目录运行下面任一命令，脚本会同时跑好需要的基准组。两组都从零扰动出发，背景无风，地面气压为 1000 hPa。以下数值取第 1 天的日平均场。

(peak)=
## 为什么设了 2 K/day，实际峰值却更小？

运行 `python experiments.py daily`。基准组在赤道、180° 加热，经纬向半宽为 30° 和 15°，在 σ = 0.5 处最强。水平加热从椭圆中心向边缘递减，垂直方向按高斯分布。

`result.heating_report()` 给出实际网格上的峰值。这里 `scaled_peak` 约 **1.751 K/day**，所在层 σ ≈ **0.4545**。模式没有恰好落在赤道的纬圈，20 个模式层也没有恰好落在 0.5 的一层。若你得到的数相差很大，还应检查加热率单位和积分时的倍率 `integration_scale`。

**加热率和升温量是两件事。** 前者是给模式的温度倾向，后者还受大气运动等过程影响。第 1 天平均的 500 hPa 最大升温为 0.3561 K。

(control)=
## 关闭强迫，检查零扰动

运行 `python experiments.py control`。`model.forcing(enabled=False)` 关闭外加强迫。这个例子中温度、风和气压速度的三个诊断值均为零。如果你看到明显风速，先确认读的是扰动场，并核对目录和初始扰动。

(double)=
## 热源加倍，检查整层响应

运行 `python experiments.py double`。把 `amplitude` 从 2 改为 4 K/day，最大升温从 **0.3561 K** 变为 **0.7123 K**。脚本还逐格计算加倍试验与两倍基准场的差，用差场的 L2 范数除以两倍基准场的 L2 范数。本次相对偏差约为 3.05 × 10⁻⁶%。这样即使峰值相同，位置错开也能发现。零响应组不能用作这个比值的分母。

(north)=
## 把中心移到北纬 20°

运行 `python experiments.py north`。最大升温变为 **0.4861 K**，而两场逐格相减后，差的最大绝对值为 **0.4223 K**。前者回答最暖处升温多少，后者回答哪一处变化最大。两组实际加热峰值也略有不同（1.751 和 1.811 K/day），因此不能把差异全部归因于纬度改变带来的动力效应。

[并排查看两组温度分布](../getting-started/first-map.md)

(high)=
## 抬高加热中心

运行 `python experiments.py high`。只把 `sigma_peak` 从 0.5 调至 0.3。σ 越小，位置越高。在这个平坦背景下，两者大致对应 500 和 300 hPa。

| 第 1 天 | 500 hPa 最大升温 | 200 hPa 最大风扰动 |
|---|---:|---:|
| 基准 | 0.3561 K | 0.4409 m/s |
| 抬高后 | 0.1027 K | 0.6006 m/s |

中层升温减小，高空风扰动却增大。只看一层温度，容易漏掉另一层的变化。这里固定了峰值参数和宽度，没有把整层积分加热量调到完全相同。

## 在脚本里改哪里？

```{literalinclude} ../tutorials/examples/experiments.py
:pyobject: setup
:language: python
```

下一步可以{ref}`把加热和冷却分开计算 <superposition>`，或[比较不同日期的响应](diagnose.md)。
