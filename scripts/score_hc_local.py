"""Score cached web predictions against published scores without filling any missing predictions."""

import json, sys
import numpy as np
import pandas as pd
from rdkit import RDLogger
from scripts.hc_public_panels import WORK, FILES, REF, panel, score, author
from scripts.hc_local_panels import local
from online_api.precision import REVISION


def evaluate(label, fold=False, lines=False):
    tag = label + ("_lines" if lines else "")
    rows = panel(label)
    sources = local(label, "basic")
    if fold and label != "OL500_1H":
        sources.update(local(label, "fold"))
    scores = pd.read_csv(WORK / (tag + "_public.csv"), index_col=0)
    assert set(scores.index) == {r["id"] for r in rows}
    for name, d in sources.items():
        scores[name] = pd.Series(
            {r["id"]: score(label, r, d.get(r["id"]), lines) for r in rows}, dtype=float
        )
    excluded = set()
    if (WORK / "identities.json").exists():
        excluded = set(
            json.loads((WORK / "identities.json").read_text())["panels"][label]["known"]
        )
    common = [r["id"] for r in rows if r["key"] not in excluded]
    ref = REF[label]
    comps = ["web", "precision", ref, "csp5", "nmrnet", "nmrnetpp", "graph", "round1"]
    out = dict(
        revision=REVISION,
        reference=ref,
        total=len(rows),
        known_excluded=len(rows) - len(common),
        results={},
    )
    for key in comps:
        if key not in scores:
            continue
        x = scores[key].loc[common].dropna()
        if len(x) == 0:
            continue
        out["results"][key] = dict(
            n=len(x),
            mean=float(x.mean()),
            median=float(x.median()),
            p90=float(x.quantile(0.9)),
            paired=author().paired(x, scores[ref]),
        )
    print(
        tag,
        "excluded",
        out["known_excluded"],
        [(k, v["n"], round(v["mean"], 4)) for k, v in out["results"].items()],
        flush=True,
    )
    scores.to_csv(WORK / (tag + "_web.csv"))
    (WORK / (tag + "_web.json")).write_text(json.dumps(out, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    for name in sys.argv[1:]:
        if name == "fold":
            continue
        evaluate(name, "fold" in sys.argv)
        if name == "NP400":
            evaluate(name, "fold" in sys.argv, True)
