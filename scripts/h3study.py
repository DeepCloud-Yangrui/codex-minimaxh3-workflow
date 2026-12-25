"""Freeze experimental scope separately from technical or artistic acceptance."""
import json
from pathlib import Path
import re
from copy import deepcopy
from h3runplan import digest, validate_plan
from studio import require

LIMITS = {"A":[0,0], "B":[16,24], "C":[34,24]}


def partition(families, registry):
    indexed = {}
    for group, entries in families.items():
        require(group in {"regression","pilot","paired","blind","development"} and
                isinstance(entries,list), "Invalid set")
        for asset in entries:
            key, seen = asset,set()
            while key in registry:
                require(key not in seen, "Circular origin")
                seen.add(key)
                key = registry[key]
            require(isinstance(key,str) and key.strip() and
                    indexed.setdefault(key,group)==group, "Source family leakage")
    return indexed


def freeze_study(spec, registry):
    value=deepcopy(spec)
    require(value["version"]=="v2.2.1" and re.fullmatch("[0-9a-f]{40}",value["source"])
            and type(value.get("tests")) is int and value["tests"]>=213,"Stable patch required")
    mode=value.get("mode")
    require(mode in LIMITS and isinstance(value.get("authorization"),str)
            and value["authorization"].strip(), "No scope or authorization")
    p=validate_plan(value["plan"])
    require(value.get("criteria") and set(value["seeds"])==set(p["shots"]) and
            all(type(s) is int and s>=0 for s in value["seeds"].values()), "Missing seed or review rules")
    require(p["video"]<=16 and p["images"]<=24,"Primary pilot over cap")
    require(value["families"].get("regression") and value["families"].get("pilot"),"Missing cohort")
    value.update(plan=p, origins=partition(value["families"],registry),
                 limit=LIMITS[mode][:], primary=[0,0] if mode=="A" else [p["video"],p["images"]],
                 paired=[18,0] if mode=="C" else [0,0])
    require("fingerprint" not in value,"Use a new draft")
    value["fingerprint"]=digest(value)
    return value


def verify(study):
    raw=deepcopy(study)
    require(raw.pop("fingerprint",None)==digest(raw),"Changed study")
    validate_plan(study["plan"])
    return study


def publish(path, study):
    verify(study)
    with Path(path).open("x",encoding="utf8") as f:
        json.dump(study,f,ensure_ascii=False,indent=2,allow_nan=False)
