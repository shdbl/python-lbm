"""proj/tintgr/astrt-2.F WRRSTR / WRGDST, two time slots, native level order."""
from .io import records
import numpy as np


def restart(path):
    items = iter(records(path))
    fields = {}
    for slot in "AB":
        for key in ("U","V","T","PS","Q"):
            name = "G"+slot+key
            h = next(items, b"")
            if len(h) != 1024:
                raise ValueError("missing Gtool header")
            meta = [h[i:i+16].decode("ascii").strip() for i in range(0,1024,16)]
            levels = 1 if key == "PS" else 20
            if (meta[2],meta[28],meta[31],meta[36],meta[37]) != (
                    name,"GLON128","GGLA64",str(levels),"UR8"):
                raise ValueError(name)
            data = np.frombuffer(next(items,b""),">f8").reshape(levels,64,128)
            fields[name] = (meta[26],meta[15],data)
    if next(items,None) is not None:
        raise ValueError("unexpected additional restart records")
    return fields
