"""Project the append-only discovery ledger onto Pages without executing any proposal."""
from . import agenda,runner


def export(api,ledger,code,revision):
    found, pending, issues = runner.load(ledger) if ledger else ({}, [], [])
    board = runner.frontier(ledger,code,found,pending,issues) if ledger else dict(ranking=agenda.rank([],[]))
    directory=api/"discovery"
    directory.mkdir(exist_ok=True)
    records=[]
    for trial in pending:
        records.append(dict(**trial,status="queued" if trial["check"] else "needs review",
                            id=trial["idea"]["id"],rows=[],revision=revision))
    records.extend(sorted(found.values(),key=lambda r:(r["at"],r["id"]),reverse=True))
    summaries=[]
    for doc in records:
        a=doc["idea"]
        summaries.append(dict(id=a["id"],title=a["title"],question=a["question"],status=doc["status"],
                              model=a["model"],focus=a["focus"],consumer=a["consumer"],
                              extends=a["extends"],at=doc.get("at"),run=doc.get("run"),
                              route=agenda.path(a["focus"],a["consumer"])))
        (directory/(a["id"]+".json")).write_text(runner.encode(doc))
    data=dict(schema="ignition.discovery/1",revision=revision,code=code,ranking=board["ranking"],
              studies=summaries,latest=records[:6],issues=issues[-24:],total=len(found),waiting=len(pending),
              protocol="https://github.com/stubbi/ignition/blob/main/lab/discovery/PROTOCOL.md")
    (api/"discovery.json").write_text(runner.encode(data))
    return data
