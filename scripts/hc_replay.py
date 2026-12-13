"""Recompute every benchmark prediction from each pinned weight. Cache only per-input inference."""

from __future__ import annotations
import hashlib, json, sys, time
import numpy as np
from rdkit import RDLogger
import torch
from online_api import hc_simply, hc_service
from online_api.simply_model import forward
from scripts.hc_public_panels import WORK, panel, FILES, ROOT
from scripts.hc_holdout import records

SOURCES = {"13C": ["OL500", "NP400", "reserve"], "1H": ["OL500_1H", "reserve"]}


def inputs(label):
    if label.startswith("hsqc_"):
        order = np.load(WORK.parent / "hc_2d" / (label + ".npz"))["ik14"]
        p = WORK / "hsqc_portable" / label.removeprefix("hsqc_")
        items = [json.loads((p / (k + ".json")).read_text()) for k in order]
        return [(r["ik14"], r["smiles"], r["solvent"]) for r in items]
    if label == "reserve":
        return [(r["ik14"], r["smiles"], None) for r in records()]
    return [
        (
            r["id"],
            r["smiles"],
            {"DMSO": "DMSO-d6", "acetone": "acetone-d6"}.get(
                r["solvent"], r["solvent"]
            ),
        )
        for r in panel(label)
    ]


def cache(nuc, cycle, label, examples):
    h = hashlib.sha256(hc_simply.FILES[nuc][cycle][1].encode())
    for p in ("hc_simply.py", "simply_model.py"):
        h.update((ROOT / "online_api" / p).read_bytes())
    h.update(json.dumps(examples).encode())
    return (
        WORK
        / "cache"
        / label
        / (nuc + "-r" + str(cycle) + "-" + h.hexdigest()[:16] + ".jsonl")
    )


def run(nuc, cycle, label):
    data = inputs(label)
    path = cache(nuc, cycle, label, data)
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.exists():
        return
    net = hc_simply.load(nuc, cycle)
    tmp = path.with_suffix(".pending")
    done = {}
    if tmp.exists():
        for line in tmp.read_text().splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                break
            done[r["id"]] = r
        tmp.write_text("".join(json.dumps(r) + "\n" for r in done.values()))
    todo = [r for r in data if r[0] not in done]
    t = time.monotonic()

    def execute(items):
        try:
            predictions = forward(net, [(s, sol) for _, s, sol in items])
            return [
                dict(id=name, raw=raw.tolist())
                for (name, s, sol), raw in zip(items, predictions, strict=True)
            ]
        except (RuntimeError, ValueError, IndexError) as e:
            if len(items) == 1:
                return [dict(id=items[0][0], error=type(e).__name__)]
            m = len(items) // 2
            return execute(items[:m]) + execute(items[m:])

    with tmp.open("a") as f:
        for i in range(0, len(todo), 12):
            for rec in execute(todo[i : i + 12]):
                f.write(json.dumps(rec, allow_nan=False) + "\n")
                done[rec["id"]] = rec
            f.flush()
            if i % 120 == 0:
                print(
                    nuc,
                    cycle,
                    label,
                    len(done),
                    round(time.monotonic() - t, 2),
                    time.ctime(),
                    flush=True,
                )
    assert len(done) == len(data) and set(done) == {r[0] for r in data}
    tmp.replace(path)
    print(
        "finished",
        nuc,
        cycle,
        label,
        len(done),
        "errors",
        sum("error" in r for r in done.values()),
        flush=True,
    )


def read(nuc, cycle, label):
    data = inputs(label)
    path = cache(nuc, cycle, label, data)
    result = {
        r["id"]: np.array(r["raw"]) if "raw" in r else None
        for r in map(json.loads, path.read_text().splitlines())
    }
    assert len(result) == len(data) and set(result) == {r[0] for r in data}
    return result


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(2)
    for arg in sys.argv[1:]:
        n, c, *labels = arg.split("/")
        for tag in labels or SOURCES[n]:
            run(n, int(c), tag)
