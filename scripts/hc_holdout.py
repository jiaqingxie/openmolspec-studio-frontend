"""Freeze an extra scaffold-diverse paired 1H/13C evaluation, without labels in the manifest."""

import hashlib, json, gzip
from collections import Counter
import numpy as np
from rdkit import Chem, RDLogger
from scripts.hc_public_panels import WORK, FILES, panel, digest
from scripts.forward_benchmark_data import ROOT, DATA, OUT

SOURCE = DATA / "wj_paired_nmr_mz.jsonl"
DEST = WORK / "reserve.json"


def build():
    RDLogger.DisableLog("rdApp.*")
    used = set(r["key"] for tag in FILES for r in panel(tag))
    with gzip.open(ROOT / ".runtime/forward-tuning/hc-assigned.jsonl.gz", "rt") as fp:
        used.update(r[0] for r in map(json.loads, fp))
    for path in list(OUT.glob("*_carbon.npz")) + [OUT / "carbon_fresh_errors.npz"]:
        with np.load(path) as f:
            used.update(f["ik14"])
    local = set()
    for split in ("train", "val"):
        with (ROOT.parent / "data/nmrgym_only" / (split + ".jsonl")).open() as fp:
            for r in map(json.loads, fp):
                key = Chem.InchiToInchiKey(r["inchi"]) if r.get("inchi") else ""
                if not key:
                    key = Chem.MolToInchiKey(Chem.MolFromSmiles(r["smiles"]))
                assert key
                local.add(key[:14])
    rows = [r for r in map(json.loads, SOURCE.read_text().splitlines())]
    old = {
        r["scaffold"]
        for r in rows
        if r["split"] != "test" or r["ik14"] in used or r["ik14"] in local
    }
    old_keys = {r["ik14"] for r in rows if r["split"] != "test"}
    used.update(old_keys)
    rows = [r for r in rows if r["split"] == "test"]
    counts = Counter()
    picked = []
    seen = set()
    selected_keys = set()
    for r in sorted(
        rows,
        key=lambda r: hashlib.sha256(
            ("HC-Holdout-1213:" + r["ik14"]).encode()
        ).digest(),
    ):
        s = r["smiles"]
        if r["ik14"] in used:
            counts["previous"] += 1
            continue
        if r["ik14"] in local:
            counts["nmrgym"] += 1
            continue
        if r["scaffold"] in old:
            counts["used_scaffold"] += 1
            continue
        if r["scaffold"] in seen or r["ik14"] in selected_keys:
            counts["duplicate"] += 1
            continue
        mol = Chem.MolFromSmiles(s)
        if mol is None or Chem.MolToInchiKey(mol)[:14] != r["ik14"]:
            counts["unresolved"] += 1
            continue
        if (
            "." in s
            or mol.GetNumAtoms() > 64
            or not any(
                a.GetAtomicNum() == 6 and a.GetTotalNumHs() > 0 for a in mol.GetAtoms()
            )
        ):
            counts["scope"] += 1
            continue
        if not r["h_shifts"] or not r["c_shifts"]:
            counts["unpaired"] += 1
            continue
        seen.add(r["scaffold"])
        selected_keys.add(r["ik14"])
        picked.append(r["ik14"])
    design = dict(
        source=digest(SOURCE),
        total=len(rows),
        excluded=dict(counts),
        eligible=len(picked),
        keys=picked[:512],
        penalty={"13C": 10, "1H": 1},
        gap={"13C": 0.0, "1H": 0.015},
        round1_weight=0.25,
    )
    if DEST.exists():
        assert json.loads(DEST.read_text()) == design
    else:
        DEST.write_text(json.dumps(design, indent=2) + "\n")
    print(
        {k: v for k, v in design.items() if k != "keys"},
        len(design["keys"]),
        digest(DEST),
    )


def records():
    design = json.loads(DEST.read_text())
    assert digest(SOURCE) == design["source"]
    wanted = set(design["keys"])
    data = {
        r["ik14"]: r
        for r in map(json.loads, SOURCE.read_text().splitlines())
        if r["ik14"] in wanted
    }
    return [data[k] for k in design["keys"]]


if __name__ == "__main__":
    build()
