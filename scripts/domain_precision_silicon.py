"""Post-hoc sensitivity to whether training has seen the local Si environment.

These panels have already been scored for the unconditional estimator. The
domain-restricted results are exploratory. Do not promote on this replay.
"""

from collections import Counter
import json
import numpy as np
from rdkit import RDLogger
import torch
from online_api.silicon_kernel import SiliconKernel
from openmolspec.solution_shifts import analyte, site_features
from scripts.evaluate_forward_candidates import interval
from scripts.train_solution_precision import prepare, baseline, macro, ROOT, digest
from scripts.audit_precision_silicon import FOLDER, pool, external


def signatures(row):
    return site_features(analyte(row[1], "29Si")[0], "29Si")[0][1]


def panel(rows, base, model, known, ref):
    y = np.array([r[4] for r in rows])
    orig = baseline(base, rows)
    keys, a = macro(rows, abs(y - orig))
    new = model.predict([(r[1], r[3]) for r in rows])
    pred = orig + model.spec["weight"] * (new - orig)
    _, b = macro(rows, abs(y - pred))
    np.testing.assert_allclose(
        [a.mean(), b.mean()],
        [ref["web"]["mean"], ref["models"]["cv"]["blended"]["mean"]],
        atol=1e-7,
    )
    result = {}
    for radius in [1, 2, 3]:
        supported = np.array([r[-1][0][radius] in known[radius] for r in rows])
        # Keep all observations of a molecule on the same side of the boundary.
        _, mask = macro(rows, supported.astype(float))
        active = mask == 1.0
        gain = np.where(active, a - b, 0.0)

        def subgroup(index):
            if not np.any(index):
                return dict(n=0)
            return dict(
                n=int(sum(index)),
                web=float(a[index].mean()),
                kernel_blend=float(b[index].mean()),
                ci95=interval((a - b)[index], keys[index]),
            )

        result[str(radius)] = dict(
            known=subgroup(active),
            novel=subgroup(~active),
            gated_mae=float((a - gain).mean()),
            ci95=interval(gain, keys),
        )
    print(
        len(keys),
        [
            (
                r,
                v["known"]["n"],
                round(v["gated_mae"], 3),
                np.round(v["ci95"], 3).tolist(),
            )
            for r, v in result.items()
        ],
        flush=True,
    )
    return result


def main():
    base, data = prepare("29Si")
    report = json.loads((ROOT / "results/precision_silicon_audit.json").read_text())
    assert report["spec"] == "cv"
    assert digest(FOLDER / "cv.json") == report["validation"]["cv"]["sha256"]
    spec = json.loads((FOLDER / "cv.json").read_text())
    assert all(digest(FOLDER / r["file"]) == r["sha256"] for r in spec["components"])
    model = SiliconKernel(FOLDER, spec)
    reserved, roles = pool(base)
    ext, src = external(roles)
    assert src == report["external_source"]
    known = [Counter(v) for v in zip(*(signatures(row) for row in data["train"]))]
    out = dict(
        exploratory=True,
        training_identities=spec["identities"],
        sha256=report["validation"]["cv"]["sha256"],
        panels={},
    )
    for role, rows in dict(
        val=data["val"], test=data["test"], reserved=reserved, external=ext
    ).items():
        out["panels"][role] = panel(rows, base, model, known, report["panels"][role])
    (ROOT / "results/precision_silicon_domain.json").write_text(
        json.dumps(out, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
