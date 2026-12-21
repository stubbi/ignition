"""Refresh the exact published profile subset. Offline production needs only profiles.json."""
from pathlib import Path
import hashlib
import json
import math
import sys
import urllib.request

REVISION = "9a0a5eb13e2f0ff34494c31a66a3d32b042ddd7d"
PINS = {
    "forward": "5e38536850fa60d1e74f0c4199d9446fbfd98c3d74cd51c83f915fab14fac072",
    "reversed": "288b8001b624bfc076b64fe2c59bf30eeb572a0c324bdf72016a13241ba50a5e",
}
ATTRIBUTION = ("D. Sales de Oliveira, T. Body, D. Galassi, C. Theiler and the TCV-X21 team. "
               "Adapted from TCV-X21 experimental data at the pinned revision. "
               "Only valid low-field-side infrared rows with positive errors retained. "
               "Units converted to mm and MW/m². The authors do not endorse this work.")


def extract(cache=None):
    import netCDF4
    doc = dict(revision=REVISION, credit=ATTRIBUTION, license="https://creativecommons.org/licenses/by/4.0/",
               paper="https://arxiv.org/abs/2109.01618", group="LFS-IR/observables/q_parallel",
               columns=["Rsep_omp_mm", "q_parallel_MW_m2", "error_MW_m2"], fields={})
    for field, sha in PINS.items():
        url = (f"https://raw.githubusercontent.com/SPCData/TCV-X21/{REVISION}/"
               f"1.experimental_data/TCV_{field}_field.nc")
        raw = (cache / (field+".nc")).read_bytes() if cache else urllib.request.urlopen(url,timeout=60).read()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError(f"{field} file changed")
        with netCDF4.Dataset("profile",memory=raw) as dataset:
            if dataset.descriptor != "TCV":
                raise ValueError("Expected experiment")
            g = dataset[doc["group"]]
            v = [g[k] for k in ("Rsep_omp","value","error")]
            if [x.units for x in v] != ["centimeter","watt / meter ** 2","watt / meter ** 2"]:
                raise ValueError("Unexpected units")
            rows, excluded = [], []
            for i, triplet in enumerate(zip(*(x[:] for x in v), strict=True)):
                x, q, e = map(float, triplet)
                if not all(map(math.isfinite,(x,q,e))) or e <= 0:
                    excluded.append(i)
                else:
                    rows.append([x*10, q/1e6, e/1e6])
            doc["fields"][field] = dict(url=url, sha256=sha, excluded=excluded, rows=rows)
    return json.dumps(doc,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n"


if __name__=="__main__":
    sys.stdout.buffer.write(extract(Path(sys.argv[1]) if len(sys.argv)>1 else None).encode())
