from pathlib import Path
from python_lbm import LBM

# 把生成的背景和加热场放在 shared 目录，积分结果另存到 runs/python。
Path("shared").mkdir(exist_ok=True)

model = LBM(workdir="runs/python")

# 1. 用 12、1、2 月的气候平均场建立冬季背景。省略 cncep/calt 时自动使用配套的 NCEP 资料与地形（等价于显式传入 data_file(...)）。
model.basic_state(
    source="NCEP", months=(12, 1, 2),
    ousez=True, ozm=False, osw=False,
    cbs0="shared/ncepwin.t42l20",
)

# 2. 在 200°E、10°N 加热。经纬向半宽分别为 30° 和 15°。
# 峰值为 8 K/day，位于 σ = 0.5。vdil 控制加热随高度的分布。
model.heating(
    lon=200, lat=10, radius=(30, 15),
    amplitude=8, sigma_peak=0.5, vdil=17,
    out="shared/heating.grd",
)

# 3. 从地面到模式顶依次给出 20 层阻尼时间（天），涡度、散度、温度共用。
drag = [1, 1, 1, 5, 15] + [30] * 13 + [1, 1]
model.configure(
    days=30,
    # 每 120 个模式分钟检查一次步长，常规步长为 40 分钟。
    time_step={"delt": 40, "tunit": "MIN", "inistp": 2, "intcal": 120},
    # 水平扩散为四阶，最短波衰减时间为半天。三项垂直扩散时间均为 1000 天。
    dissipation={
        "order": 4, "tefold_days": 0.5,
        "ddragv": drag, "ddragd": drag, "ddragt": drag,
        "vdifv": [1000] * 20, "vdifd": [1000] * 20, "vdift": [1000] * 20,
    },
    # 从零扰动开始，整个积分期间持续施加第一组加热场。
    steady_enabled=True, steady_case=1,
)

# 4. 运行 30 天，打印 NetCDF 路径和位势高度扰动的维度（天、气压层、纬度、经度）。
result = model.run()
print(result.to_netcdf())
ds = result.to_xarray()
print(ds["z"].shape)
