"""第一张 LBM 响应图。运行 python first_map.py，或 python first_map.py 20。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from python_lbm import LBM, TARGET_LAT, TARGET_LON
from python_lbm.io import FIELDS, grids
from python_lbm.pressure import LEVELS
from python_lbm.make_basic import SIG20, save


def make_background(path):
    # 教学用的干燥、无风大气。地面气压处处为 1000 hPa，温度只随高度变化。
    zeros = np.zeros((20, 64, 128))
    temperature = np.maximum(215., 288. * SIG20 ** 0.18)
    save({"GAU": zeros, "GAV": zeros, "GAQ": zeros,
          "GAT": zeros + temperature[:, None, None],
          "GAPS": np.full((1, 64, 128), 1000.)}, cbs0=path)


def run_case(folder, latitude):
    # 在东经 180° 附近加热一天，热源中心高度约为 500 hPa。
    model = LBM(workdir=folder)
    model.basic_state(file=folder / "background.t42l20")
    model.heating(lon=180, lat=latitude, radius=(30, 15),
                  amplitude=2, sigma_peak=0.5, vdil=17)
    model.configure(days=1, time_step={"delt": 40, "tunit": "MIN", "intcal": 120})
    # 直接用模式生成的格点文件画图，避免部分 Windows 环境的中文路径问题。
    model.output(netcdf=False)
    model.run()
    return folder / "integration" / "result.grd"


def draw_map(result, latitude, path):
    # 取第一天的 500 hPa 温度扰动，排除缺测值。
    data = grids(result, FIELDS, days=1)
    t = data["t"][0, list(LEVELS).index(500)].astype(float)
    t[t == -999] = np.nan
    print(f"500 hPa 温度扰动范围：{np.nanmin(t):.4f} 至 {np.nanmax(t):.3f} K")
    limit = np.nanmax(abs(t))
    if not np.isfinite(limit) or limit <= 0:
        raise ValueError("未得到有效响应，请检查积分结果。")
    plt.rcParams["font.family"] = "Microsoft YaHei"
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(9, 4.8), constrained_layout=True)
    mesh = ax.pcolormesh(TARGET_LON, TARGET_LAT, t, shading="auto", cmap="YlOrRd",
                         vmin=0, vmax=0.5)
    ax.scatter(180, latitude, marker="+", color="#152636", s=110, linewidth=2)
    ax.set(xlim=(90, 270), ylim=(-50, 60))
    ax.set_xticks([90, 135, 180, 225, 270], ["90°E", "135°E", "180°", "135°W", "90°W"])
    ax.set_yticks([-40, -20, 0, 20, 40, 60], ["40°S", "20°S", "0°", "20°N", "40°N", "60°N"])
    ax.grid(color="#483429", alpha=.14)
    ax.set_title("第 1 天平均  |  500 hPa 温度扰动", loc="left", pad=14, weight="bold")
    ax.set_title("+  热源中心   " + ("赤道" if latitude == 0 else "20°N"), loc="right", pad=14, fontsize=10)
    fig.colorbar(mesh, ax=ax, label="温度扰动（K）", shrink=.92)
    fig.savefig(path, dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    parser = ArgumentParser(description="在理想大气中设置热源，绘制第一天的温度响应。")
    parser.add_argument("latitude", nargs="?", type=int, default=0, choices=[0, 20])
    lat = parser.parse_args().latitude
    # 每次新建一个文件夹，保留之前的图，便于比较。
    folder = Path(mkdtemp(prefix=f"LBM_{lat}N_", dir=Path.cwd()))
    make_background(folder / "background.t42l20")
    result = run_case(folder, lat)
    draw_map(result, lat, folder / "temperature.png")
    print("结果文件：", result)
    print("请打开图片：", folder / "temperature.png")
