"""Evaluate the actual CPU candidate on recent compounds and held-out disjoint multi-site molecules."""

import json
import sys
import numpy as np
from rdkit import Chem, RDLogger
import torch
from online_api.multi_service import predict, MANIFEST, version
from online_api.simply_model import WORK, digest, load, forward
from openmolspec.solution_shifts import analyte
from scripts.data_precision_multi import read
from scripts.model_precision_multi import metrics
from scripts.compare_precision_multi import matched, scores

SOL = (
    None,
    "CDCl3",
    "DMSO-d6",
    "D2O",
    "CD3OD",
    "C6D6",
    "acetone-d6",
    "CD3CN",
    "THF-d8",
    "CD2Cl2",
    "toluene-d8",
    "other",
)


def runrows(nuc, rows, solvents, prior=None):
    # Reproduce worker canonicalisation and order. Group indices in rows are already local.
    spec = MANIFEST[nuc]
    ans = []
    single = []
    aux = []
    skipped = []
    jobs = []
    for i, (r, sol) in enumerate(zip(rows, solvents)):
        m, _ = analyte(r[1], nuc)
        smi = Chem.MolToSmiles(m)
        back = list(m.GetPropsAsDict(True, True)["_smilesAtomOutputOrder"])
        groups = [[back.index(k) for k in g] for g in r[3]]
        assert Chem.RemoveHs(m).GetNumAtoms() == len(back)
        jobs.append((i, smi, sol, groups))

    def infer(batch):
        try:
            inputs = [(s, sol) for _, s, sol, _ in batch]
            a = forward(load(nuc), inputs)
            b = forward(load(nuc, "scratch"), inputs) if spec["weight"] else a
        except ValueError:
            if len(batch) > 1:
                mid = len(batch) // 2
                infer(batch[:mid])
                infer(batch[mid:])
                return
            i, _, _, gs = batch[0]
            skipped.append(i)
            a = b = [np.full(max(max(g) for g in gs) + 1, float("nan"))]
        for (i, s, sol, gs), x, y in zip(batch, a, b):
            for g in gs:
                single.append(float(x[g].mean()))
                aux.append(float(y[g].mean()))

    for j in range(0, len(jobs), 32):
        infer(jobs[j : j + 32])
    a = np.asarray(single)
    b = np.asarray(aux)
    w = spec["weight"]
    v = a * (1 - w) + b * w
    if spec["multi_only"] and prior is not None:
        v = np.where(
            np.repeat([len(r[3]) > 1 for r in rows], [len(r[3]) for r in rows]),
            v,
            prior,
        )
    return v, a, b, skipped


def public(nuc):
    path = WORK / nuc
    excluded = set()
    for tag in ["public_keys", "anchors"] if nuc == "19F" else ["public_keys"]:
        src = path / (tag + ".txt")
        assert digest(src) == json.loads(src.with_suffix(".json").read_text())["sha256"]
        excluded.update(src.read_text().splitlines())
    f = path / "recent.jsonl"
    assert digest(f) == json.loads((path / "recent.json").read_text())["sha256"]
    data = list(map(json.loads, f.read_text().splitlines()))
    rows = [r["graph"] for r in data]
    preds = dict(np.load(path / "recent_scores.npz", allow_pickle=False))
    v, a, b, skip = runrows(nuc, rows, [r["solvent"] for r in data], preds["previous"])
    print(nuc, "recent unsupported", len(skip), flush=True)
    good = np.array(
        [r[0] not in excluded and i not in skip for i, r in enumerate(rows)]
    )
    groups = np.array([r[2] for r in rows])
    n = np.array([len(r[3]) for r in rows])
    off = np.cumsum(n)[:-1]
    ok = n == [len(r["windows"]) for r in data]
    preds.update(candidate=v, local_finetune=a)
    delta = {}
    for k, z in [("Simply2D", a), ("scratch", b)]:
        if k == "scratch" and not MANIFEST[nuc]["weight"]:
            continue
        diff = abs(z - preds[k])[np.repeat(good, n)]
        delta[k] = dict(n=len(diff), mean=float(diff.mean()), maximum=float(diff.max()))
    losses = {
        k: np.array(
            [
                matched(t, r["windows"]) if np.isfinite(t).all() else np.nan
                for t, r in zip(np.split(p, off), data)
            ]
        )
        for k, p in preds.items()
    }
    report = dict(
        nucleus=nuc,
        revision=version(),
        spec=MANIFEST[nuc],
        panel_sha256=digest(f),
        excluded=len(rows) - int(good.sum()),
        unsupported=skip,
        delta=delta,
        recent={},
    )
    for name, mask in [
        ("all", good),
        ("single", good & (n == 1)),
        ("multi", good & (n > 1)),
        ("exact", good & ok),
        ("multi_exact", good & (n > 1) & ok),
    ]:
        scoreset = scores(
            {k: z[mask] for k, z in losses.items()}, groups[mask], "candidate"
        )
        report["recent"][name] = dict(
            n=int(mask.sum()), sources=len(set(groups[mask])), scores=scoreset
        )
        print(
            nuc,
            name,
            mask.sum(),
            {
                k: round(t["mean"], 4)
                for k, t in scoreset.items()
                if k in ["web", "local", "Simply2D", "candidate", "local_finetune"]
            },
            flush=True,
        )
    np.savez_compressed(
        path / "cpu_replay.npz",
        candidate=v,
        finetune=a,
        scratch=b,
        mask=good,
        source=digest(f),
    )
    if nuc != "11B":
        rows = read(nuc, "test")
        z = np.load(path / "pred_tree.npz")
        mask = np.array([r[0] not in excluded for r in rows])
        take = np.repeat(mask, [len(r[3]) for r in rows])
        rows = [r for r, m in zip(rows, mask) if m]
        v, a, b, skip = runrows(nuc, rows, [SOL[r[4]] for r in rows])
        mask = np.array([i not in skip for i in range(len(rows))])
        kept = np.repeat(mask, [len(r[3]) for r in rows])
        sup = [r for r, m in zip(rows, mask) if m]
        values = dict(
            web=z["web"][take], local=z["selected"][take], candidate=v, local_finetune=a
        )
        losses = {k: metrics(sup, t[kept])[1] for k, t in values.items()}
        scaffold = {r[0]: r[2] for r in sup}
        groups = [scaffold[k] for k in sorted(scaffold)]
        panel = scores(losses, groups, "candidate")
        report["disjoint_multi"] = dict(
            eligible=len(set(r[0] for r in rows)),
            n=len(groups),
            unsupported_records=len(skip),
            scores=panel,
        )
        print(
            nuc,
            "disjoint",
            len(groups),
            {k: round(t["mean"], 4) for k, t in panel.items()},
            flush=True,
        )
    (path / "audit.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    torch.set_num_threads(1)
    RDLogger.DisableLog("rdApp.*")
    for nuc in sys.argv[1:]:
        public(nuc)
