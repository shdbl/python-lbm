# python-lbm-data

Independently reconstructed T42 sample climate data for [python-lbm](https://pypi.org/project/python-lbm/).

This package provides three independently processed files derived from NOAA public-domain sources (`1958–1997` NCEP/NCAR Reanalysis 1 monthly means and ETOPO5 relief):

- `ncep.clim.y58-97.t42.grd` — 12-month T42 pressure-level climatology
- `ncep.clim.y58-97.ps.t42.grd` — 12-month T42 surface pressure (hPa)
- `grz.t42` — T42 spectrally filtered terrain height (m)

along with `provenance.json`, `comparison.json`, and `README.md`.

```python
import python_lbm_data

print(python_lbm_data.data_dir())
print(python_lbm_data.data_file("ncep.clim.y58-97.t42.grd"))
```

Normally you do not need to import `python_lbm_data` directly; use `python_lbm.data_dir()` / `python_lbm.data_file()` or `LBM.basic_state(source="NCEP")` in `python_lbm`.

## Attribution

- **NCEP/NCAR Reanalysis 1**: Kalnay, E., et al. (1996), *Bulletin of the American Meteorological Society*, 77, 437–471. Provided by NOAA Physical Sciences Laboratory (`https://psl.noaa.gov/`).
- **ETOPO5**: National Geophysical Data Center (1993), 5-minute Gridded Global Relief Data, NOAA (`https://doi.org/10.7289/V5D798BF`).

These are independently processed products for the python-lbm project. NOAA does not endorse python-lbm.

The data package software is available under the MIT License. The underlying NOAA source data retain their original terms; see the included attribution and provenance files.
