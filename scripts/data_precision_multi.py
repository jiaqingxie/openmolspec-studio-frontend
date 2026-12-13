"""Build molecule-disjoint, multi-environment heteronuclear shift sets."""

from __future__ import annotations
from collections import Counter
import gzip
import json
import sys
from pathlib import Path
from scripts.forward_benchmark_data import digest

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".runtime/precision/multi"
WORK.mkdir(exist_ok=True, parents=True)


def base(nuc):
    return ROOT.parent / "runs/solution-shifts-selected" / nuc


def gather(nuc):
    folder = WORK / nuc
    folder.mkdir(parents=True, exist_ok=True)
    src = (
        ROOT
        / ".runtime"
        / ("solution-shifts" if nuc in ["19F", "31P"] else "forward-tuning")
        / (nuc + ".jsonl.gz")
    )
    cfg = json.loads((base(nuc) / "model.json").read_text())
    assert (
        digest(src)
        == json.loads(src.with_suffix(".manifest.json").read_text())["output_sha256"]
    )
    ids = base(nuc) / "identity-splits.tsv.gz"
    assert digest(ids) == cfg["identity_splits_sha256"]
    with gzip.open(ids, "rt") as f:
        roles = dict(line.split() for line in f)
    single = set()
    data = []
    skip = Counter()
    with gzip.open(src, "rt") as f:
        for key, smi, sc, sites, obs in map(json.loads, f):
            role = roles[key]
            if len(sites) == 1:
                if any(len(o[3]) == 1 for o in obs):
                    single.add(key)
                continue
            if role not in ("train", "val", "test"):
                continue
            for source, _, sol, pks, _ in obs:
                if len(pks) != len(sites):
                    skip["cardinality"] += 1
                    continue
                data.append(
                    (
                        key,
                        smi,
                        sc or key,
                        [g for g, _, _ in sites],
                        sol,
                        sorted(pks),
                        source,
                    )
                )
    assert sum(roles[k] == "train" for k in single) == cfg["training_identities"]
    report = dict(
        nucleus=nuc,
        src=digest(src),
        base=digest(base(nuc) / "model.json"),
        split=digest(ids),
        single=len(single),
        excluded=skip,
        parts={},
    )
    keys = set(single)
    for role in ("train", "val", "test"):
        rows = []
        seen = set()
        for row in data:
            key, smi, sc, groups, sol, pks, source = row
            if roles[key] != role:
                continue
            if key in single:
                skip["single_overlap"] += 1
                continue
            signature = (key, smi, sol, tuple(pks))
            if signature in seen:
                skip["dup"] += 1
                continue
            seen.add(signature)
            rows.append(row)
        part = {r[0] for r in rows}
        assert not part.intersection(keys)
        keys.update(part)
        f = folder / (role + ".jsonl")
        f.write_text("".join(json.dumps(r, allow_nan=False) + "\n" for r in rows))
        report["parts"][role] = dict(
            sha256=digest(f),
            n=len(rows),
            keys=len(part),
            sites=sum(len(r[3]) for r in rows),
            max_sites=max(len(r[3]) for r in rows),
            sources=Counter(r[-1] for r in rows),
        )
    (folder / "data.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        nuc,
        skip,
        [
            (k, v["n"], v["keys"], v["sites"], v["max_sites"])
            for k, v in report["parts"].items()
        ],
        flush=True,
    )


def read(nuc, role):
    folder = WORK / nuc
    report = json.loads((folder / "data.json").read_text())
    f = folder / (role + ".jsonl")
    assert report["parts"][role]["sha256"] == digest(f)
    return [json.loads(r) for r in f.read_text().splitlines()]


if __name__ == "__main__":
    for name in sys.argv[1:]:
        gather(name)
