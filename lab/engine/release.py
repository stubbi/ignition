"""Data-only publisher. Runs without numerical or model packages in a separate job."""
import json
import re
from pathlib import Path
import sys


def append(ledger,report,run,code):
    if not re.fullmatch("[0-9]{5,20}",run) or not re.fullmatch("[0-9a-f]{40}",code):
        raise ValueError("Invalid run metadata")
    if report.is_symlink() or report.stat().st_size>500000:
        raise ValueError("Invalid report file")
    data=json.loads(report.read_text())
    summary=data["summary"]
    if data["schema"]!="ignition.cycle/1" or summary["code"]!=code or summary["run"]!=run or summary["checked"] is not True:
        raise ValueError("Report must match this tested commit and run")
    index=ledger/"index.json"
    if index.is_symlink() or (ledger/"runs").is_symlink():
        raise ValueError("No links allowed")
    history=json.loads(index.read_text())
    if summary["plan"]["previous"]!=(history[-1]["run"] if history else None):
        raise ValueError("Stale run. Recompute from the latest publication.")
    if any(entry["run"]==run for entry in history):
        raise ValueError("Duplicate run")
    (ledger/"runs").mkdir(exist_ok=True)
    with (ledger/"runs"/(run+".json")).open('x') as out:
        out.write(json.dumps(data,separators=(',',':'),allow_nan=False)+"\n")
    history.append(summary)
    index.write_text(json.dumps(history,allow_nan=False,separators=(',',':'))+"\n")


if __name__=="__main__":
    append(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],sys.argv[4])
