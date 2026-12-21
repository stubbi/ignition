"""Validate contributed files as data. Never import or execute a submission here."""
import json
import math
import re
from urllib.parse import urlparse

from .agenda import NODES, path

ID = re.compile(r"[a-z][a-z0-9-]{4,58}[a-z0-9]")
SHA = re.compile("[a-f0-9]{40}")
STATUSES = ("returned", "failed", "disputed", "refuted", "challenged", "replicated")
FIELDS = set("id focus consumer extends title bottleneck question hypothesis decision method limits source "
             "model metric unit rule threshold cases control code".split())
RULES = (">=", "<=", ">", "<")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(n):
    return type(n) in (float, int) and abs(n) < 1e15 and math.isfinite(n)


def string(obj, key, low=8, high=1800):
    v = obj.get(key)
    require(isinstance(v, str) and low <= len(v.strip()) <= high and len(v) <= high
            and not any(ord(c) < 32 and c not in "\n\r\t" for c in v), "Invalid " + key)
    v.encode("utf-8")
    return v


def case(d, keys, seen, control=False):
    fields = {"x", "expected"} if control else {"x", "label"}
    require(isinstance(d, dict) and set(d)==fields, "Invalid case fields")
    if control:
        require(number(d["expected"]), "Control requires a numeric expectation")
    else:
        string(d,"label",1,72)
    x = d["x"]
    require(isinstance(x, dict) and 1 <= len(x) <= 24 and (not keys or set(x)==keys),
            "Inputs must have matching keys")
    require(all(re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,31}", k) and number(v) for k,v in x.items()),
            "Expected named numeric inputs")
    require(x not in seen, "Duplicate case inputs")
    seen.append(x)
    return set(x)


def idea(d, name):
    require(isinstance(d, dict) and set(d)==FIELDS and ID.fullmatch(name) and d["id"]==name,
            "Check idea fields, slug and filename")
    require(isinstance(d["extends"],str) and (not d["extends"] or ID.fullmatch(d["extends"])), "Invalid parent")
    require(d["focus"] in NODES and d["consumer"] in NODES and path(d["focus"],d["consumer"]),
            "Consumer must depend on focus")
    for field in ("bottleneck","question","hypothesis","decision","method","limits"):
        string(d,field)
    for field, a,b in (("title",6,110),("code",10,8000),("metric",1,90),("unit",1,32)):
        string(d,field,a,b)
    url = string(d,"source",8,1000)
    parsed=urlparse(url)
    require(url.startswith("https://") and parsed.hostname and not parsed.username and not parsed.password
            and not re.search(r"[\s\\]",url), "Expected one HTTPS source")
    require(d["model"] in ("archive","scenario") and d["rule"] in RULES and number(d["threshold"]),
            "Check model, rule and threshold")
    require(isinstance(d["cases"],list) and 3<=len(d["cases"])<=12,"Expected 3 to 12 cases")
    seen=[]
    keys=case(d["control"],None,seen,True)
    for row in d["cases"]:
        case(row,keys,seen)
    return d


def check(d, a):
    require(isinstance(d,dict) and set(d)=={"id","verdict","stress","code","objection","next"}
            and d["id"]==a["id"], "Check replication fields and id")
    string(d,"objection")
    string(d,"next")
    if d["verdict"]=="return":
        require(d["stress"] is None and d["code"]=="", "Returned proposals must contain no program or stress case")
    else:
        require(d["verdict"]=="test","Expected test or return")
        body=string(d,"code",10,8000)
        require("".join(body.split())!="".join(a["code"].split()), "Identical implementations")
        case(d["stress"], set(a["control"]["x"]), [r["x"] for r in [a["control"],*a["cases"]]])
    return d


def unique(pairs):
    require(len(dict(pairs))==len(pairs), "Duplicate JSON fields")
    return dict(pairs)


def read(file, limit=50000):
    require(not file.is_symlink() and file.is_file() and file.stat().st_size<=limit, "Expected bounded regular file")
    return json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=unique)


def directory(root, name):
    p=root/name
    require(not p.is_symlink() and (not p.exists() or p.is_dir()), "Invalid folder")
    return p


def files(root, name):
    valid={}
    for file in sorted(directory(root,name).glob("*.json")):
        if ID.fullmatch(file.stem):
            valid[file.stem]=file
    return valid
