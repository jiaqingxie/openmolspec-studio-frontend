"""Prospective check on rows omitted from the initial comparison for missing third-party predictions."""

import json
import numpy as np
from rdkit import RDLogger, Chem
import torch
from online_api.multi_service import version
from scripts.recent_precision_multi import RECENT, verified, WORK, digest
from scripts.compare_precision_multi import matched, scores
from scripts.replay_worker_multi import get
from openmolspec.solution_shifts import analyte, site_features


def main():
    path = WORK / "19F"
    info = json.loads((path / "recent.json").read_text())
    assert info["sha256"] == digest(path / "recent.jsonl")
    old = {
        json.loads(x)["graph"][0]
        for x in (path / "recent.jsonl").read_text().splitlines()
    }
    from scripts.data_precision_multi import base
    import gzip

    with gzip.open(base("19F") / "identity-splits.tsv.gz", "rt") as f:
        exclude = {x.split()[0] for x in f}
    for name in ("anchors", "public_keys"):
        exclude.update((path / (name + ".txt")).read_text().splitlines())
    pred = {
        (r["smiles"], int(r["rank"])): float(r["pred"])
        for r in verified(RECENT / "19F/ours.csv")
    }
    items = []
    for r in verified(RECENT / "19F_set.csv"):
        s = r["smiles"]
        if r["key"] in old or r["key"] in exclude:
            continue
        try:
            m, idx = analyte(s, "19F")
        except (ValueError, RuntimeError):
            continue
        k = Chem.MolToInchiKey(m)[:14]
        assert k == r["key"]
        groups = [g for g, *_ in site_features(m, "19F")]
        assert len(groups) == int(r["n_classes"])
        ranks = Chem.CanonicalRankAtoms(Chem.MolFromSmiles(s), breakTies=False)
        ref = [pred[s, ranks[idx[g[0]]]] for g in groups]
        row = [k, s, r["si"], groups]
        worker, fail, web = get("19F", row, r["solvent"])
        bounds = [
            (float(t.get("lo", t.get("v"))), float(t.get("hi", t.get("v"))))
            for t in json.loads(r["peaks"])
        ]
        items.append(
            dict(
                k=k,
                si=r["si"],
                worker=worker,
                Simply2D=ref,
                web=web,
                bounds=bounds,
                fallback=fail,
            )
        )
    assert (
        len(items)
        == len({d["k"] for d in items})
        == info["skip"]["incomplete_common_predictions"]
    )
    report = dict(
        revision=version(),
        n=len(items),
        sources=len({d["si"] for d in items}),
        fallback=sum(bool(d["fallback"]) for d in items),
    )
    losses = {
        k: [matched(d[k], d["bounds"]) for d in items]
        for k in ("worker", "Simply2D", "web")
    }
    report["scores"] = scores(losses, [d["si"] for d in items], "worker")
    print(report, flush=True)
    (path / "extra.json").write_text(json.dumps(report, indent=2) + "\n")
    (path / "extra_rows.json").write_text(json.dumps(items) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
