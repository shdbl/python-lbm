"""Generate the independent NCEP/ETOPO5 sample data shipped with python-lbm.

The source data are NOAA PSL NCEP/NCAR Reanalysis 1 monthly means and NOAA
NCEI ETOPO5.DAT. No original LBM file is used as an input.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import xarray as xr
from scipy.interpolate import RegularGridInterpolator
from scipy.sparse import csr_matrix

from python_lbm import TARGET_LAT, TARGET_LON
from python_lbm.calendar import date
from python_lbm.gtool import record
from python_lbm.io import write_grids, write_records
from python_lbm.make_basic import NCEP
from python_lbm.spectral import ScalarT42


PRESSURE_FIELDS = (
    ("z", "hgt", 1., 0.), ("rh", "rhum", 1., 0.),
    ("q", "shum", .001, 0.), ("t", "air", 1., 273.15),
    ("u", "uwnd", 1., 0.), ("v", "vwnd", 1., 0.),
    ("omega", "omega", 1., 0.),
)
NOAA_ROOT = "https://psl.noaa.gov/thredds/fileServer/Datasets/ncep.reanalysis.derived/"
ETOPO_URL = "https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO5/TOPO/ETOPO5/ETOPO5.DAT"


def digest(path):
    with path.open("rb") as stream:
        h = sha256()
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def monthly_climatology(variable, filename, factor, offset):
    with xr.open_dataset(filename) as ds:
        field = ds[variable].sel(time=slice("1958-01-01", "1997-12-31"))
        expected_months = np.arange("1958-01", "1998-01", dtype="datetime64[M]")
        actual_months = np.asarray(field.time.values).astype("datetime64[M]")
        if not np.array_equal(actual_months, expected_months):
            raise ValueError(f"{filename}: need all 480 monthly means for 1958–1997")
        lat, lon = np.asarray(ds.lat.values), np.asarray(ds.lon.values)
        means = np.array([
            (field.isel(time=slice(month, None, 12)).values.astype("f8")
             * factor + offset).mean(axis=0)
            for month in range(12)
        ])
    if means.ndim == 3:
        means = means[:, None, :, :]
    if not np.isfinite(means).all():
        raise ValueError(f"{filename}: missing or non-finite monthly climatology")
    # Regular source grid, north to south. Write the climatology south to north.
    if not (np.all(np.diff(lat) < 0) and np.all(np.diff(lon) > 0)
            and lon[0] == 0 and len(lat) == 73 and len(lon) == 144):
        raise ValueError(f"{filename}: expected the NOAA regular 2.5-degree grid")
    periodic = np.concatenate([means[..., ::-1, :], means[..., ::-1, :1]], axis=-1)
    interp = RegularGridInterpolator(
        (lat[::-1], np.r_[lon, 360.]), np.moveaxis(periodic, (-2, -1), (0, 1))
    )
    y, x = np.meshgrid(TARGET_LAT[::-1], TARGET_LON, indexing="ij")
    return np.moveaxis(interp(np.stack([y, x], axis=-1)), (0, 1), (-2, -1)).astype("f4")


def overlap(target, source):
    return (np.maximum(0, np.minimum(target[1:, None], source[None, 1:])
                       - np.maximum(target[:-1, None], source[None, :-1]))
            / np.diff(target)[:, None])


def terrain_grid(filename):
    raw = np.fromfile(filename, dtype=">i2")
    if raw.size != 2160 * 4320:
        raise ValueError("expected NOAA ETOPO5.DAT (2160×4320, big-endian int16)")
    raw = raw.reshape(2160, 4320)
    if not np.all(raw[0] == -4290):
        raise ValueError("ETOPO5 north-pole record does not match NOAA documentation")
    # NOAA's archive omits the south pole; its documentation supplies 2810 m.
    lat = np.linspace(-90, 90, 2161)
    terrain = np.r_[np.full((1, 4320), 2810, dtype="i2"), raw[::-1]]
    terrain = np.maximum(terrain, 0).astype("f8")
    op = ScalarT42()
    source_lat_edges = np.r_[-90, (lat[:-1] + lat[1:]) / 2, 90]
    source_mu = np.sin(np.deg2rad(source_lat_edges))
    source_lon_edges = np.arange(4321) / 12 - 1 / 24
    target_mu = np.r_[-1, -1 + np.cumsum(op.weights[::-1] * 2)]
    target_lon = np.arange(129) * 360 / 128 - 360 / 256
    lon_weights = (overlap(target_lon, source_lon_edges)
                   + overlap(target_lon, source_lon_edges - 360)
                   + overlap(target_lon, source_lon_edges + 360))
    lat_weights = overlap(target_mu, source_mu)
    averaged = (csr_matrix(lat_weights) @ (csr_matrix(lon_weights) @ terrain.T).T)[::-1]
    spectra = op.analysis(averaged)
    # The independently tested terrain reconstruction uses two fourth-order tapers.
    filtered = [c * (1 - (np.arange(m, 43) / 42) ** 4) ** 2
                for m, c in enumerate(spectra)]
    return op.synthesis(filtered)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--pressure-dir", required=True, type=Path,
                        help="directory containing the seven NOAA pressure-level monthly NetCDF files")
    parser.add_argument("--surface-pressure", required=True, type=Path,
                        help="NOAA regular 2.5-degree pres.mon.mean.nc (hPa)")
    parser.add_argument("--etopo5", required=True, type=Path,
                        help="NOAA ETOPO5.DAT")
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    clim = args.out_dir / "ncep.clim.y58-97.t42.grd"
    ps = args.out_dir / "ncep.clim.y58-97.ps.t42.grd"
    grz = args.out_dir / "grz.t42"
    manifest = args.out_dir / "provenance.json"
    for path in (clim, ps, grz, manifest):
        if path.exists():
            raise FileExistsError(path)
    fields = {}
    sources = []
    for key, variable, factor, offset in PRESSURE_FIELDS:
        filename = args.pressure_dir / (variable + ".mon.mean.nc")
        fields[key] = monthly_climatology(variable, filename, factor, offset)
        sources.append({"file": filename.name, "url": NOAA_ROOT + "pressure/" + filename.name,
                        "sha256": digest(filename)})
        print("Generated", key, fields[key].shape, flush=True)
    write_grids(clim, fields, NCEP, 12)
    surface = monthly_climatology("pres", args.surface_pressure, 1., 0.)
    write_grids(ps, {"ps": surface}, {"ps": 1}, 12)
    sources.append({"file": "pres.mon.mean.nc", "url": NOAA_ROOT + "surface/pres.mon.mean.nc",
                    "sha256": digest(args.surface_pressure)})
    terrain = terrain_grid(args.etopo5)
    when = date([0, 1, 1, 0, 0, 0])
    header, payload = record("GRZ", "m", terrain[None].astype("f4"), when, when)
    write_records(grz, [header, payload])
    sources.append({"file": "ETOPO5.DAT", "url": ETOPO_URL, "sha256": digest(args.etopo5)})

    manifest.write_text(json.dumps({
        "dataset": "python-lbm independently reconstructed NCEP/NCAR R1 climatology and ETOPO5 terrain",
        "period": "1958-01 through 1997-12 inclusive",
        "processing": {
            "climatology": "calendar-month arithmetic mean, bilinear interpolation from regular 2.5-degree grid to T42 Gaussian, K and kg/kg",
            "surface_pressure": "calendar-month arithmetic mean, regular-grid bilinear interpolation, hPa",
            "terrain": "ocean negative relief clipped to zero, area-weighted Gaussian grid cells, T42 harmonic projection and two [1-(n/42)^4] tapers"
        },
        "sources": sources,
        "outputs": [{"file": path.name, "bytes": path.stat().st_size, "sha256": digest(path)}
                    for path in (clim, ps, grz)],
    }, indent=2) + "\n", encoding="utf8")
    print("Generated data:", args.out_dir)


if __name__ == "__main__":
    main()
