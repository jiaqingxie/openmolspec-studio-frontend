"""Fit multi-site P blend on validation only. Secondary analysis after first-stage results."""

import json
import numpy as np
import torch
from scripts.data_precision_multi import read, WORK, digest
from scripts.audit_precision_multi import runrows, SOL
from scripts.model_precision_multi import metrics
from scripts.select_precision_multi import candidates
from scripts.compare_precision_multi import matched, scores
from online_api.multi_service import version


def main():
    nuc = "31P"
    folder = WORK / nuc
    keys = folder / "public_keys.txt"
    assert digest(keys) == json.loads(keys.with_suffix(".json").read_text())["sha256"]
    exclude = set(keys.read_text().splitlines())
    grid = np.arange(11) / 10
    report = dict(initial=version(), exploratory=True)
    for role in ("val", "test"):
        rows = read(nuc, role)
        local = candidates(nuc, rows, None, folder / (role + "_base.npz"))
        use = np.array([r[0] not in exclude for r in rows])
        mask = np.repeat(use, [len(r[3]) for r in rows])
        rows = [r for r, m in zip(rows, use) if m]
        v, a, b, skip = runrows(nuc, rows, [SOL[r[4]] for r in rows])
        ok = np.array([i not in skip for i in range(len(rows))])
        each = np.repeat(ok, [len(r[3]) for r in rows])
        supported = [r for r, m in zip(rows, ok) if m]
        tree = local["trees"][mask]

        def blend(w):
            return (1 - w) * v + w * tree

        if role == "val":
            loss = [float(metrics(supported, blend(w)[each])[1].mean()) for w in grid]
            weight = float(grid[np.argmin(loss)])
            choice = dict(
                n=len(set(r[0] for r in supported)),
                grid=loss,
                local_weight=weight,
                source=digest(folder / "val.jsonl"),
                trees=digest(folder / "trees.json"),
                initial=version(),
                exclusions=digest(keys),
            )
            (folder / "blend.json").write_text(json.dumps(choice, indent=2) + "\n")
            print(choice, flush=True)
            report.update(validation=choice, decision=digest(folder / "blend.json"))
        else:
            candidate = blend(weight)
            sc = {r[0]: r[2] for r in supported}
            vals = dict(
                web=local["web"][mask], local=tree, initial=v, candidate=candidate
            )
            report["test"] = dict(
                n=len(sc),
                scores=scores(
                    {k: metrics(supported, x[each])[1] for k, x in vals.items()},
                    [sc[k] for k in sorted(sc)],
                    "candidate",
                ),
            )
            print(
                "test",
                {k: t["mean"] for k, t in report["test"]["scores"].items()},
                flush=True,
            )
            np.savez_compressed(
                folder / "blend_test.npz",
                **vals,
                ok=ok,
                keys=np.array([r[0] for r in rows]),
            )
    data = list(map(json.loads, (folder / "recent.jsonl").read_text().splitlines()))
    n = np.array([len(r["graph"][3]) for r in data])
    g = np.array([r["graph"][2] for r in data])
    base = np.load(folder / "recent_scores.npz")
    initial = np.load(folder / "cpu_replay.npz")["candidate"]
    blend = np.where(
        np.repeat(n > 1, n), initial * (1 - weight) + weight * base["local"], initial
    )
    for label, mask in [("all", n > 0), ("multi", n > 1)]:
        vals = dict(
            web=base["web"],
            local=base["local"],
            initial=initial,
            candidate=blend,
            Simply2D=base["Simply2D"],
        )
        loss = {
            k: np.array(
                [
                    matched(t, r["windows"])
                    for t, r in zip(np.split(p, np.cumsum(n)[:-1]), data)
                ]
            )[mask]
            for k, p in vals.items()
        }
        report[label] = dict(
            n=int(mask.sum()), scores=scores(loss, g[mask], "candidate")
        )
        print(
            label,
            {k: t["mean"] for k, t in report[label]["scores"].items()},
            flush=True,
        )
    (folder / "blend_report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    torch.set_num_threads(1)
    main()
