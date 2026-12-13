"""One molecule at a time through the real worker. Count fallback results and preserve the unfiltered test rows."""

import json
import sys
import numpy as np
import torch
from rdkit import RDLogger
from online_api.multi_service import version
from online_api.warm_worker import _run_solution_shift
from scripts.data_precision_multi import base
from openmolspec.solution_shifts import analyte
from scripts.data_precision_multi import read, WORK, digest
from scripts.check_multi_worker import request
from scripts.compare_precision_multi import matched, scores
from scripts.model_precision_multi import metrics
from scripts.audit_precision_multi import SOL


def get(nuc, r, sol):
    _, idx = analyte(r[1], nuc)
    sol = {"DMSO": "DMSO-d6", "acetone": "acetone-d6", "": None}.get(sol, sol)
    old = _run_solution_shift(
        dict(nucleus=nuc, smiles=r[1], solvent=sol, model_dir=str(base(nuc)))
    )["records"][0]
    old_atom = dict(zip(old["atom_indices"], old["prediction_ppm"]))
    web = [float(np.mean([old_atom[idx[i]] for i in g])) for g in r[3]]
    val = request(nuc, r[1], sol)
    rec = val["records"][0]
    by_atom = dict(zip(rec["atom_indices"], rec["prediction_ppm"]))
    assert rec["smiles"] == r[1] and rec["solvent"] == sol
    assert {tuple(sorted(g["atom_indices"])) for g in rec["environments"]} == {
        tuple(sorted(idx[i] for i in g)) for g in r[3]
    }
    v = [float(np.mean([by_atom[idx[i]] for i in g])) for g in r[3]]
    assert np.isfinite(v).all()
    if not val.get("prediction_fallback"):
        if nuc == "11B" and len(r[3]) == 1:
            assert val["prediction_profile"] == "precision"
        else:
            assert (
                val["prediction_profile"] == "multi"
                and val["prediction_revision"] == version()
            )
    return v, val.get("prediction_fallback"), web


def run(nuc):
    path = WORK / nuc
    raw = path / "recent.jsonl"
    meta = json.loads((path / "audit.json").read_text())
    assert digest(raw) == meta["panel_sha256"] and meta["excluded"] == 0
    data = list(map(json.loads, raw.read_text().splitlines()))
    vals = dict(np.load(path / "recent_scores.npz"))
    vals["initial"] = np.load(path / "cpu_replay.npz")["candidate"]
    rows = [d["graph"] for d in data]
    n = np.array([len(r[3]) for r in rows])
    g = np.array([r[2] for r in rows])
    folder = path / ("normalized-" + version() + "-" + digest(raw)[:12])
    folder.mkdir(exist_ok=True)
    parts = []
    for start in range(0, len(rows), 100):
        cache = folder / f"{start}.json"
        if not cache.exists():
            part = [
                get(nuc, r["graph"], r["solvent"]) for r in data[start : start + 100]
            ]
            cache.write_text(json.dumps(part, allow_nan=False))
            print(nuc, start, flush=True)
        parts.extend(json.loads(cache.read_text()))
    assert len(parts) == len(rows)
    vals["worker"] = np.concatenate([p[0] for p in parts])
    report = dict(
        nucleus=nuc,
        revision=version(),
        input=digest(raw),
        fallback=[i for i, p in enumerate(parts) if p[1]],
        recent={},
    )
    web = np.concatenate([p[2] for p in parts])
    report["web_replay_delta"] = dict(
        mean=float(abs(web - vals["web"]).mean()),
        maximum=float(abs(web - vals["web"]).max()),
    )
    vals["web"] = web
    report["solvent_names"] = {"DMSO": "DMSO-d6", "acetone": "acetone-d6", "": None}
    loss = {
        k: np.array(
            [
                matched(x, r["windows"])
                for x, r in zip(np.split(y, np.cumsum(n)[:-1]), data)
            ]
        )
        for k, y in vals.items()
    }
    exact = np.array([len(d["windows"]) == i for d, i in zip(data, n)])
    for k, mask in [
        ("all", n > 0),
        ("single", n == 1),
        ("multi", n > 1),
        ("exact", exact),
        ("multi_exact", exact & (n > 1)),
    ]:
        sc = scores({key: z[mask] for key, z in loss.items()}, g[mask], "worker")
        report["recent"][k] = dict(
            n=int(mask.sum()), sources=len(set(g[mask])), scores=sc
        )
        print(nuc, k, mask.sum(), round(sc["worker"]["mean"], 5), flush=True)
    np.savez_compressed(path / "normalized.npz", **vals)
    report["pred_sha"] = digest(path / "normalized.npz")
    if nuc == "31P":
        excluded = set((path / "public_keys.txt").read_text().splitlines())
        test = read(nuc, "test")
        ok = np.array([r[0] not in excluded for r in test])
        keep = np.repeat(ok, [len(r[3]) for r in test])
        test = [r for r, v in zip(test, ok) if v]
        out = [get(nuc, r, SOL[r[4]]) for r in test]
        assert all(not f for p, f, old in out)
        web = np.concatenate([old for p, f, old in out])
        worker = np.concatenate([p for p, f, old in out])
        d = {r[0]: r[2] for r in test}
        report["disjoint"] = dict(
            n=len(d),
            spectra=len(out),
            scores=scores(
                {
                    k: metrics(test, p)[1]
                    for k, p in dict(web=web, worker=worker).items()
                },
                [d[k] for k in sorted(d)],
                "worker",
            ),
        )
        print(
            nuc,
            "disjoint",
            len(d),
            report["disjoint"]["scores"]["worker"]["mean"],
            flush=True,
        )
    (path / "normalized.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    for n in sys.argv[1:]:
        run(n)
