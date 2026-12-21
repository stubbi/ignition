"""Recheck decisions on the publishing worker. No JS runtime or guest execution here."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from lab.discovery import contract,runner


def publish(root,received,run,code,revision):
    published,waiting,issues=runner.load(root)
    file=received/"finding.json"
    if file.exists():
        r=runner.verify(contract.read(file,130000))
        slug=r["id"]
        contract.require((r["code"],r["revision"],r["run"])==(code,revision,run),"Unexpected provenance")
        match=dict(idea=r["idea"],check=r["check"])
        contract.require(match in waiting and slug not in published,"Input mismatch or duplicate finding")
        waiting.remove(match)
        published[slug]=r
    proposal=contract.read(received/"frontier.json",1_000_000)
    expected=runner.frontier(root,code,published,waiting,issues)
    contract.require(proposal==expected,"Stale frontier or invalid data")
    if file.exists():
        folder=contract.directory(root,"findings")
        folder.mkdir(exist_ok=True)
        with (folder/(slug+".json")).open('x') as out:
            out.write(runner.encode(r))
    target=root/"frontier.json"
    contract.require(not target.is_symlink(),"Expected a regular index")
    target.write_text(runner.encode(expected))


if __name__=="__main__":
    publish(Path(sys.argv[1]),Path(sys.argv[2]),*sys.argv[3:])
