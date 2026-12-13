"""Run the five actual carbon checkpoints on additional WanJuan structures."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import tempfile
import time
from pathlib import Path

import numpy as np
from rdkit import Chem, RDLogger
from rdkit.Chem import AllChem

from online_api.warm_worker import _run_peak_spectrum
from openmolspec_bench.carbon import predict
from openmolspec_bench.data import sha256
from openmolspec_bench.peak_evaluation import matching_errors
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import DATA, ROOT, OUT

MODELS = ROOT.parents[1] / "models"
ASSIGNED = ROOT.parent / "runs/forward-tuning/13C-assigned"
REFERENCE = DATA / "wj_paired_nmr_mz.jsonl"


def sample():
    exclude = set()
    for path in OUT.glob("*_carbon.npz"):
        with np.load(path) as data:
            exclude.update(data["ik14"])
    with gzip.open(ROOT / ".runtime/forward-tuning/hc-assigned.jsonl.gz", "rt") as source:
        exclude.update(row[0] for row in map(json.loads, source))
    rows = [r for r in map(json.loads, REFERENCE.read_text().splitlines())
            if r["split"]=="test" and r["ik14"] not in exclude]
    rows.sort(key=lambda r: hashlib.sha256(("fresh-carbon-73:"+r["ik14"]).encode()).digest())
    allowed = set((MODELS / "nmrnetpp/weight/dict.txt").read_text().split())
    scaffolds, selected = set(), []
    for r in rows:
        if r["scaffold"] in scaffolds or "." in r["smiles"] or r["n_heavy"]>35:
            continue
        m = Chem.AddHs(Chem.MolFromSmiles(r["smiles"]))
        if not {a.GetSymbol() for a in m.GetAtoms()} <= allowed:
            continue
        if AllChem.EmbedMolecule(m, randomSeed=42) != 0:
            continue
        selected.append(r)
        scaffolds.add(r["scaffold"])
        if len(selected) == 96:
            break
    if len(selected) != 96:
        raise ValueError("Insufficient eligible molecules")
    return selected


def lean_weights(dst):
    """Drop optimizer buffers in a private copy after checking the original SHA-256."""
    import torch

    src = MODELS / "nmrnetpp"
    target = dst / "nmrnetpp"
    target.mkdir(exist_ok=True, parents=True)
    for sub in ("weight", "NMRNetplusplus"):
        if not (target / sub).exists():
            (target / sub).symlink_to(src / sub, target_is_directory=True)
    profile = json.loads((ROOT / "src/openmolspec/assets/carbon-folds.json").read_text())
    run, = (src / "checkpoints").glob("scratch_C_*")
    dest = target / "checkpoints" / run.name
    dest.mkdir(exist_ok=True, parents=True)
    if not (dest / "target_scaler.ss").exists():
        (dest / "target_scaler.ss").symlink_to(run / "target_scaler.ss")
    hashes = []
    for fold, expected in enumerate(profile["checkpoint_sha256"]):
        name = f"cv_seed_42_fold_{fold}"
        source = run / name / "checkpoint_last.pt"
        if sha256(source) != expected:
            raise ValueError("Changed original checkpoint")
        (dest / name).mkdir(exist_ok=True)
        output = dest / name / "checkpoint_last.pt"
        with torch.serialization.safe_globals([argparse.Namespace]):
            state = torch.load(source, mmap=True, map_location="cpu", weights_only=True)["model"]
        torch.save({"model": state}, output)
        copy = torch.load(output, mmap=True, map_location="cpu", weights_only=True)["model"]
        if set(state) != set(copy) or not all(torch.equal(state[k], copy[k]) for k in state):
            raise ValueError("Parameters changed")
        del state, copy
        hashes.append(sha256(output))
        print("verified fold", fold, flush=True)
    (dst / "verified.json").write_text(json.dumps(dict(profile=profile, lean_sha256=hashes)))


def inference(dst, rows):
    from openmolspec_bench.assignment import predict_atoms
    from openmolspec_bench.carbon import group_carbon_shifts

    verified = json.loads((dst / "verified.json").read_text())
    profile = verified["profile"]
    if profile != json.loads((ROOT / "src/openmolspec/assets/carbon-folds.json").read_text()):
        raise ValueError("Profile changed")
    folds = []
    with tempfile.TemporaryDirectory(prefix="carbon-audit-", dir=OUT) as tmp:
        for fold, expected in enumerate(verified["lean_sha256"]):
            values, trace = predict_atoms([r["smiles"] for r in rows], "C", dst, Path(tmp)/str(fold),
                                          backend="nmrnetpp", fold=fold)
            if (trace["checkpoint_sha256"] != expected or
                    any(trace[k] != profile[k] for k in ("scaler_sha256", "dictionary_sha256"))):
                raise ValueError("Changed inference inputs")
            folds.append(values)
            print("inferred fold", fold, flush=True)
    if len(folds) != 5:
        raise ValueError("Missing fold")
    return [[p["shift_ppm"] for p in group_carbon_shifts(Chem.MolFromSmiles(r["smiles"]),
            np.mean([fold[i] for fold in folds], axis=0))] for i, r in enumerate(rows)]


def main(mode):
    RDLogger.DisableLog("rdApp.*")
    dst = OUT / "inference-only"
    if mode == "prepare":
        lean_weights(dst)
        return
    rows = sample()
    start = time.monotonic()
    if mode == "compact":
        new = inference(dst, rows)
    else:
        result = predict(dict(smiles=[r["smiles"] for r in rows], models_root=str(MODELS)))
        new = [record["prediction_ppm"] for record in result["records"]]
    elapsed = time.monotonic()-start
    old = [_run_peak_spectrum(dict(model_dir=str(ASSIGNED), nucleus="13C",
                                 smiles=r["smiles"]))["records"][0]["prediction_ppm"] for r in rows]
    y = [r["c_shifts"] for r in rows]
    web, candidate = (matching_errors(values, y, 10) for values in (old, new))
    report = dict(n=len(rows), web=float(web.mean()), five_folds=float(candidate.mean()),
                  gain=float((web-candidate).mean()), ci95=interval(web-candidate, [r["scaffold"] for r in rows]),
                  fraction_improved=float((web>candidate).mean()), method=mode, batch_seconds=elapsed,
                  data_sha256=sha256(REFERENCE), profile_sha256=sha256(ROOT / "src/openmolspec/assets/carbon-folds.json"))
    np.savez_compressed(OUT / "carbon_fresh_errors.npz", web=web, candidate=candidate,
                        ik14=[r["ik14"] for r in rows])
    print(report, flush=True)
    (ROOT / "results/fresh_carbon_20261213.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "compact", "original"))
    main(parser.parse_args().mode)
