"""Frozen Si estimator applied to previously unused multi-environment peak lists.

The backbone fits single-environment records. The other records do not provide
atom assignments. Sorting both sets is the minimum total absolute distance.
"""

from collections import Counter
import gzip
import json
import numpy as np
import torch
from rdkit import RDLogger
from online_api.silicon_kernel import SiliconKernel, encode_root
from openmolspec.solution_shifts import analyte, site_features
from scripts.evaluate_forward_candidates import interval
from scripts.train_solution_precision import prepare, baseline, ROOT, digest
from scripts.audit_precision_silicon import FOLDER, pool, external
from scripts.domain_precision_silicon import signatures


def collect(roles, exclude):
    rows, encoded, panels = [], [], []
    skipped = Counter()
    with gzip.open(ROOT / ".runtime/forward-tuning/29Si.jsonl.gz", "rt") as f:
        for key, smi, sc, sites, obs in map(json.loads, f):
            if len(sites) < 2:
                continue
            if key in exclude:
                skipped["used_identity"] += 1
                continue
            mol, _ = analyte(smi, "29Si")
            assert sites == json.loads(json.dumps(site_features(mol, "29Si")))
            seen = set()
            for src, _, sol, peaks, _ in obs:
                if len(sites) != len(peaks):
                    skipped["unequal_peak_counts"] += 1
                    continue
                sig = sol, tuple(sorted(peaks))
                if sig in seen:
                    skipped["duplicate"] += 1
                    continue
                seen.add(sig)
                start = len(rows)
                for group, codes, desc in sites:
                    rows.append((key, smi, group[0], sol, 0.0, None, (codes, desc)))
                    encoded.append(encode_root(mol, group[0], sol))
                panels.append(
                    (
                        key,
                        slice(start, len(rows)),
                        np.sort(peaks),
                        sc or key,
                        roles[key],
                    )
                )
    return rows, encoded, panels, skipped


def evaluate(panels, web, pred, active):
    keys, idx = np.unique([r[0] for r in panels], return_inverse=True)
    scaffold = dict((k, sc) for k, _, _, sc, _ in panels)

    def loss(p):
        v = [abs(np.sort(p[sl]) - y).mean() for _, sl, y, _, _ in panels]
        return np.bincount(idx, weights=v) / np.bincount(idx)

    a = loss(web)

    def stats(p):
        b = loss(p)
        return dict(
            mean=float(b.mean()),
            median=float(np.median(b)),
            improved=int(sum(a - b > 1.0e-8)),
            worse=int(sum(b - a > 1.0e-8)),
            ci95=interval(a - b, keys),
            scaffold_ci95=interval(a - b, [scaffold[k] for k in keys]),
        )

    return dict(
        n=len(keys),
        observations=len(panels),
        roles=Counter(dict((k, role) for k, _, _, _, role in panels).values()),
        n_sites=sum(len(y) for _, _, y, _, _ in panels),
        n_active_sites=int(sum(active[sl].sum() for _, sl, _, _, _ in panels)),
        active_molecules=len({k for k, sl, _, _, _ in panels if active[sl].any()}),
        web=stats(web),
        unconditional=stats(pred),
        known_radius2=stats(np.where(active, pred, web)),
    )


def main():
    base, data = prepare("29Si")
    report = json.loads((ROOT / "results/precision_silicon_audit.json").read_text())
    sha = digest(FOLDER / "cv.json")
    assert report["spec"] == "cv" and sha == report["validation"]["cv"]["sha256"]
    spec = json.loads((FOLDER / "cv.json").read_text())
    assert digest(base / "model.json") == spec["baseline"]
    assert all(digest(FOLDER / r["file"]) == r["sha256"] for r in spec["components"])
    model = SiliconKernel(FOLDER, spec)
    reserved, roles = pool(base)
    ext, _ = external(roles)
    used = {r[0] for part in [*data.values(), reserved, ext] for r in part}
    known = {signatures(row)[2] for row in data["train"]}
    rows, encoded, panels, skipped = collect(roles, used)
    assert not used.intersection(r[0] for r in rows)
    web = baseline(base, rows)
    pred = web + spec["weight"] * (model.predict_encoded(encoded) - web)
    active = np.array([r[-1][0][2] in known for r in rows])
    stats = dict(
        all_unused=evaluate(panels, web, pred, active),
        formal_test=evaluate([p for p in panels if p[-1] == "test"], web, pred, active),
    )
    result = dict(
        sha256=sha, unassigned=True, identity_overlap=0, excluded=skipped, stats=stats
    )
    (ROOT / "results/precision_silicon_multisite.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n"
    )
    print(stats, flush=True)


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
