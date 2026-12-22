# 管理多组试验

![单试验、Python for 循环对比与 YAML 批处理选型图](../_static/batch-selection.svg)

先准备背景文件。第 69 至 73 例使用已配置的模式对象（例如第 67 例的循环内，执行 `model.run()` 之前）。每组试验使用自己的工作目录，避免输出互相覆盖。

## 67 用 Python 循环改变热源位置

```python
from python_lbm import LBM

for lat in (0, 20):
    model = LBM(workdir=f"runs/lat-{lat}")
    model.basic_state(file="winter.t42l20")
    model.heating(lon=150, lat=lat, radius=(30, 15), amplitude=2)
    model.configure(days=1)
    model.run()
```

## 68 扫描加热强度

```python
from python_lbm import LBM

for amplitude in (1, 2, 4):
    model = LBM(workdir=f"runs/amp-{amplitude}")
    model.basic_state(file="winter.t42l20")
    model.heating(lon=150, lat=0, radius=(30, 15), amplitude=amplitude)
    model.configure(days=1)
    model.run()
```

## 69 保存 YAML 配置

```python
model.save_config("case.yaml")
```

这里的 `model` 是刚设置好的试验。

## 70 读取 YAML 并运行

```python
from python_lbm import LBM

model = LBM.from_config("case.yaml")
result = model.run()
```

## 71 改用 JSON

```python
model.save_config("case.json")
restored = LBM.from_config("case.json")
```

这里的 `model` 是已配置好的试验。

## 72 修改一份配置，另存为新试验

```python
config = model.to_config()
config["integrate"]["days"] = 10
config["integrate"]["out"] = "runs/longer/integration"
config["forcing"]["out"] = "runs/longer/forcing.grd"
longer = LBM.from_config(config)
longer.save_config("longer.yaml")
```

## 73 用循环保存多个配置文件

在第 67 个例子的循环内，用下面这行替换 `model.run()`。

```python
model.save_config(f"configs/lat-{lat}.yaml")
```

`model` 和 `lat` 来自前面的循环。

## 74 用批次清单运行多组试验

先分别将赤道和北纬试验保存为 `equator.yaml` 和 `north.json`。将下面内容保存为 `batch.yaml`，它们使用不同的工作目录。YAML 清单可以引用 YAML 或 JSON 试验配置。

```yaml
schema_version: 1
name: latitude-test
stage: run
jobs:
  - name: equator
    config: equator.yaml
  - name: north
    config: north.json
max_workers: 2
report: batch-report.json
```

```python
from python_lbm import run_batch

report = run_batch("batch.yaml")
print(report["status"])
```

## 75 查看每组是否成功

```python
import json

with open("batch-report.json", encoding="utf8") as stream:
    report = json.load(stream)
for job in report["jobs"]:
    print(job["name"], job["status"])
```

## 76 一起读取两组 NetCDF 结果

```python
import xarray as xr

with xr.open_dataset("runs/lat-0/integration/prediction.nc", decode_timedelta=False) as equator, \
     xr.open_dataset("runs/lat-20/integration/prediction.nc", decode_timedelta=False) as north:
    cases = xr.concat([equator, north], dim="case").load()
```

各批次字段见[批次参考](../reference/api/batch.md)。需要可直接运行的批处理脚本时，下载 {download}`manage.py <../tutorials/examples/manage.py>`。
