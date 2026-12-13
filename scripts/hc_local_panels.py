"""Cache actual old web worker and current preview predictions. Freeze one set of atom indices per structure."""

import json
import sys
import gzip
import time
from pathlib import Path
import numpy as np
from rdkit import Chem, RDLogger
import torch
from scripts.hc_public_panels import (
    WORK,
    ROOT,
    DATA,
    FILES,
    panel,
    digest,
    score,
    REF,
    predictions,
    author,
)
from online_api import precision
from online_api.warm_worker import _run_peak_spectrum
from online_api.hc_ensemble import revise
from openmolspec.solution_shifts import solvent_id


def model_path(n):
    return ROOT.parent / (
        "runs/forward-tuning/13C-assigned"
        if n == "13C"
        else "runs/peak-models-selected/1H"
    )


def to_atom(rec):
    v = {i: float(s["shift_ppm"]) for s in rec["sites"] for i in s["atom_indices"]}
    if not v or not np.isfinite(list(v.values())).all():
        raise ValueError("No sites")
    return v


def basic(n, s, sol):
    req = dict(nucleus=n, model_dir=str(model_path(n)), smiles=s, solvent=sol)
    out = _run_peak_spectrum(req)
    v = to_atom(out["records"][0])
    result = dict(web=v)
    if n == "1H":
        spec = precision.MANIFEST["hc"][n]
        e, cfg = precision.hc_model(n)
        assert cfg["baseline"] == digest(model_path(n) / "model.json")
        y = revise(out, e, cfg, sol)
        result["precision"] = to_atom(y["records"][0])
        alt = e.predict(s, n, solvent_id(sol))
        result["graph"] = to_atom({"sites": alt})
    return result


def panel_local(label, mode):
    rows = panel(label)
    n = "1H" if label == "OL500_1H" else "13C"
    loc = WORK / "cache" / label / (mode + "-" + precision.REVISION)
    loc.mkdir(exist_ok=True, parents=True)
    if mode == "fold":
        model = precision.candidate("carbon")
        torch.set_num_threads(2)
    for i, r in enumerate(rows):
        dest = loc / f"{i}.json"
        if dest.exists():
            v = json.loads(dest.read_text())
            if v["id"] == r["id"] and v["smiles"] == r["smiles"]:
                continue
            raise ValueError("Wrong cached input")
        sol = {"DMSO": "DMSO-d6", "acetone": "acetone-d6"}.get(
            r["solvent"], r["solvent"]
        )
        try:
            if mode == "fold":
                t = time.monotonic()
                pred = dict(precision=to_atom(model.predict(r["smiles"])["records"][0]))
                pred["seconds"] = time.monotonic() - t
            else:
                pred = basic(n, r["smiles"], sol)
        except (ValueError, RuntimeError) as e:
            pred = dict(error=type(e).__name__ + ": " + str(e)[:110])
        rec = dict(id=r["id"], smiles=r["smiles"], key=r["key"], solvent=sol, **pred)
        tmp = dest.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, allow_nan=False) + "\n")
        tmp.replace(dest)
        if i % 25 == 0:
            print(label, mode, i, rec.get("error"), time.ctime(), flush=True)
    print(label, mode, "ready", len(rows), flush=True)


def local(label, mode):
    rows = panel(label)
    loc = WORK / "cache" / label / (mode + "-" + precision.REVISION)
    pred = {}
    for i, r in enumerate(rows):
        rec = json.loads((loc / f"{i}.json").read_text())
        assert rec["id"] == r["id"] and rec["smiles"] == r["smiles"]
        for k, vals in rec.items():
            if k not in ("web", "precision", "graph"):
                continue
            pred.setdefault(k, {})[r["id"]] = {int(j): v for j, v in vals.items()}
    return pred


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    for label in sys.argv[2:]:
        panel_local(label, sys.argv[1])
