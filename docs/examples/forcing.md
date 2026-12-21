# 生成强迫

理想强迫可通过一条方法调用设置。每个例子先新建一个模式对象，再选择一种强迫。

```python
from python_lbm import LBM

model = LBM(workdir="runs/heating")
```

位置以东经和北纬表示，加热强度单位是 K/day。下列代码设置强迫参数，设置好后调用 `model.prepare_forcing()` 生成文件（第 27 例），或者直接积分。

## 16 设置局地热源

```python
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
```

## 17 移动热源

只改中心经纬度，范围和强度不变。

```python
model.heating(lon=180, lat=20, radius=(30, 15), amplitude=2)
```

## 18 改变热源范围

```python
model.heating(lon=150, lat=0, radius=(45, 20), amplitude=2)
```

括号里前一个数是经向半宽，后一个数是纬向半宽，单位为度。

## 19 改变热源强度

```python
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=5)
```

## 20 把热源改为冷源

负振幅表示冷却。

```python
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=-2)
```

## 21 设置纬向带状强迫

```python
model.forcing(khpr=2, ycnt=10, ydil=5, kvpr=1, vamp=2)
```

这里在北纬 10° 附近形成纬向带。`ydil` 控制南北宽度，垂直方向使用正弦分布。

![第 16 至 21 例生成的水平加热率](../_static/example-forcing-shapes.png)

图中是第 16 至 21 例生成的 σ ≈ 0.45 层加热率。所有面板共用同一个色标。

## 22 改变加热中心高度

σ 越小，对应高度越高。下面把热源峰值从 σ = 0.5 移到 σ = 0.3。

```python
model.heating(lon=150, lat=0, radius=(30, 15),
              amplitude=2, sigma_peak=0.3)
```

## 23 改变加热层厚度

```python
model.heating(lon=150, lat=0, radius=(30, 15),
              amplitude=2, sigma_peak=0.5, vdil=25)
```

增大 `vdil` 会让垂直分布更窄。

## 24 使用正弦垂直廓线

```python
model.forcing(khpr=1, xcnt=150, ycnt=0, xdil=30, ydil=15,
              kvpr=1, vamp=2)
```

## 25 各层使用相同加热率

```python
model.forcing(khpr=1, xcnt=150, ycnt=0, xdil=30, ydil=15,
              kvpr=3, vamp=2)
```

## 26 自定义 20 层的加热廓线

系数从近地面到模式顶排列。

```python
profile = [0, 0, 0, 0, 1, 2, 3, 2, 1] + [0] * 11
model.forcing(khpr=1, xcnt=150, ycnt=0, xdil=30, ydil=15,
              kvpr=5, azmannual=profile)
```

![不同垂直加热廓线](../_static/example-forcing-profiles.png)

图中为每个例子加热最强的水平格点处的垂直廓线，纵轴为 σ，模式顶在上。

## 27 只生成强迫文件

不需要立即开始积分。

```python
model = LBM(workdir="runs/heat")
model.heating(lon=150, lat=0, radius=(30, 15), amplitude=2)
path = model.prepare_forcing()
print(path)
```

每组强迫使用不同工作目录。准备好背景态后，就可以用{ref}`最短完整试验 <python-run>`运行它。更多形状选项见[强迫参数](../reference/parameters.md)。
