"""Run a module of this checkout under `python -I`:

    python -I scripts/pinned.py arena.github_verify gate --repo "$RECORDS" ...

Isolated mode keeps the working directory, this script's folder, PYTHON* variables and the user's site-packages
off the import path. The records workflows run every Python step this way, from the pinned code checkout beside
the records working tree, so no file in the records repository (a pull request's included) can stand in for a
module of the verifier or of the standard library.
"""

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("arena", "harness")

if not sys.flags.isolated:
    raise SystemExit("run this with python -I, so only the pinned code and installed packages can be imported")
if len(sys.argv) < 2 or sys.argv[1].split(".")[0] not in PACKAGES:
    raise SystemExit("usage: python -I scripts/pinned.py arena.<module> | harness.<module> [arguments]")
sys.path.insert(0, str(ROOT))
runpy.run_module(sys.argv.pop(1), run_name="__main__", alter_sys=True)
