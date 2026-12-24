"""Build the optional offline land-mask and shaded-relief lookup grid.

Usage: python tools/build_studio_map.py ETOPO5.DAT ne_10m_land.shp
Dependencies for asset maintainers only: numpy, scipy, pyshp, rasterio.
"""
import gzip
import hashlib
import sys
from pathlib import Path

import numpy as np
import shapefile
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from scipy.ndimage import gaussian_filter, zoom


def main(elevation, polygons):
    raw = Path(elevation).read_bytes()
    if hashlib.sha256(raw).hexdigest() != "471d3dd534144aa9a6551fe3e76320a06a45dade6fd8d45f7d6ad981d59f93c3":
        raise ValueError("Expected the ETOPO5.DAT listed in packaging/data/provenance.json")
    z = np.frombuffer(raw, dtype=">i2").reshape(2160, 4320).astype("f4")
    h, w = 1536, 3072
    with shapefile.Reader(polygons) as shp:
        land = rasterize((s.__geo_interface__ for s in shp.iterShapes()),
                         out_shape=(h, w), transform=from_bounds(-180, -90, 180, 90, w, h),
                         dtype="uint8")
    z = zoom(np.roll(z, 2160, axis=1), h / len(z), order=1, grid_mode=True, mode="nearest")
    z = np.where(land, np.maximum(z, 0), np.minimum(z, 0))
    # Upper-left illumination at two spatial scales, compressed for the HUD.
    def slope(a):
        y, x = np.gradient(a)
        return x + y
    relief = slope(z) + 1.8 * slope(gaussian_filter(z, 2.5))
    value = 51 + 53 * np.tanh(relief / 620) + z * .005
    grid = (land << 7) | np.clip(value, 0, 127).astype("u1")
    assert grid.nbytes == w * h
    out = Path(__file__).resolve().parents[1] / "python_lbm/studio/static/earth.grid.gz"
    out.write_bytes(gzip.compress(grid.tobytes(), compresslevel=9, mtime=0))


if __name__ == "__main__":
    main(*sys.argv[1:])
