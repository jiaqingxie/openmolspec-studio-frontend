"""Site- and molecule-level paired metrics, including failed model requests and fallback."""

import json, sys
from collections import Counter
from pathlib import Path
import numpy as np, pandas as pd
from rdkit import RDLogger, Chem
from online_api import precision, hc_service, hc_worker
from openmolspec_bench.peak_evaluation import matching_errors
from scripts.hc_local_panels import to_atom
from scripts.hc_public_panels import WORK, panel, predictions, REF, ROOT, score, digest
from scripts.hc_round_ablation import summarize
from scripts.hc_holdout import records, DEST
from scripts.hc_replay import read


def stats(err):
    arr = np.array(err)
    assert np.isfinite(arr).all()
    return dict(
        n=len(arr),
        mean=float(arr.mean()),
        median=float(np.median(arr)),
        p90=float(np.quantile(arr, 0.9)),
    )


def report(rows, frame, cols):
    x = frame.loc[[r["id"] for r in rows]]
    measures = {k: stats(x[k].dropna()) for k in cols if k in x and len(x[k].dropna())}
    pairs = {}
    for k in cols:
        if k == "candidate" or k not in measures:
            continue
        group = [r for r in rows if np.isfinite(x.loc[r["id"], k])]
        if not group:
            continue
        pair = x.loc[[r["id"] for r in group]]
        pairs[k] = summarize(group, pair["candidate"], pair[k])
    return dict(metrics=measures, paired_gain_vs=pairs)


def published(tag, local=True):
    label = tag.removesuffix("_lines")
    nuc = "1H" if label == "OL500_1H" else "13C"
    rows = panel(label)
    released = {
        2: predictions(label, REF[label]),
        1: predictions(label, "h1_dedicated_r1" if nuc == "1H" else "round1"),
    }
    exclude = set(
        json.loads((WORK / "identities.json").read_text())["panels"][label]["known"]
    )
    kept = [r for r in rows if r["key"] not in exclude]
    df = pd.read_csv(WORK / (tag + "_web.csv"), index_col=0)
    assert len(df) == len(rows) and not df.web.isna().any()
    df["previous_served"] = df.precision.fillna(df.web)
    cols = [
        "candidate",
        "web",
        "precision",
        "previous_served",
        REF[label],
        "csp5",
        "nmrnetpp",
        "round1",
        "h1_dedicated_r1",
    ]
    weight = hc_service.ROUND_ONE[nuc]
    if local:
        raw = {c: read(nuc, c, label) for c in (2, 1)}
    differences = {2: [], 1: []}
    failures = Counter()
    recovered = []
    for i, row in enumerate(rows):
        key = row["id"]
        web = json.loads(
            (
                WORK
                / "cache"
                / label
                / ("basic-" + precision.REVISION)
                / (str(i) + ".json")
            ).read_text()
        )
        assert web["smiles"] == row["smiles"] and web["id"] == key
        atom = web["precision" if nuc == "1H" else "web"]
        sites = [dict(shift_ppm=x, atom_indices=[int(k)]) for k, x in atom.items()]
        mol = Chem.MolFromSmiles(row["smiles"])
        rec = dict(
            smiles=row["smiles"],
            nucleus=nuc,
            sites=sites,
            total_protons=sum(a.GetTotalNumHs() for a in mol.GetAtoms()),
        )
        if local:
            arrays = {c: raw[c][key] for c in raw}
            for c, v in arrays.items():
                if v is not None:
                    differences[c].extend(
                        abs(float(v[k]) - x) for k, x in released[c][key].items()
                    )
        else:
            arrays = {
                c: np.array([d[key].get(j, 0.0) for j in range(mol.GetNumAtoms())])
                for c, d in released.items()
            }
        try:
            if any(y is None for y in arrays.values()):
                raise ValueError("forward_error")
            z = arrays[2] * (1 - weight) + arrays[1] * weight
            new = hc_worker.reconstruct(rec, z, web.get("solvent"))
            value = score(label, row, to_atom(new), label != tag)
            if value is None:
                raise ValueError("score missing")
            if not np.isfinite(df.at[key, "precision"]):
                recovered.append(key)
        except ValueError as e:
            failures[str(e)] += 1
            value = df.at[key, "previous_served"]
        df.at[key, "candidate"] = value
    all_scores = report(rows, df, cols)
    screened = report(kept, df, cols)
    diff = {
        c: dict(
            n=len(v),
            mae=float(np.mean(v)),
            max=float(max(v)),
            p99=float(np.quantile(v, 0.99)),
        )
        for c, v in differences.items()
        if v
    }
    print(
        tag,
        "failures",
        dict(failures),
        "gaps",
        diff,
        "n",
        len(kept),
        "screened",
        {k: round(x["mean"], 6) for k, x in screened["metrics"].items()},
        flush=True,
    )
    return dict(
        total=all_scores,
        screened=screened,
        fallback=dict(failures),
        recovered=len(recovered),
        replication_ppm=diff,
        excluded=len(rows) - len(kept),
    )


def reserve(nuc):
    design = json.loads(DEST.read_text())
    assert (
        digest(DEST)
        == "2c37ac2e649962096f6bb29b999e4b72e8a9fba99796d92722a7a2a83b10133a"
    )
    assert design["gap"] == hc_service.GAPS
    data = records()
    previous = WORK / "cache" / "reserve" / precision.REVISION
    rows = []
    values = {}
    failures = Counter()
    raw = {c: read(nuc, c, "reserve") for c in (1, 2)}
    for r in data:
        key = r["ik14"]
        rec = json.loads((previous / (key + ".json")).read_text())
        assert rec["smiles"] == r["smiles"]
        old = rec[nuc]
        if old["fallback"]:
            failures["previous"] += 1
        out = {k: old[k] for k in ("web", "precision")}
        for k, w in [("second", 0), ("candidate", design["round1_weight"])]:
            try:
                if any(raw[c][key] is None for c in raw):
                    raise ValueError("Missing shift")
                z = raw[2][key] * (1 - w) + raw[1][key] * w
                out[k] = hc_worker.reconstruct(
                    old["precision"] if nuc == "1H" else old["web"], z, None
                )
            except ValueError:
                failures[k] += 1
                out[k] = old["precision"]
        ref = r["h_shifts" if nuc == "1H" else "c_shifts"]
        rows.append(dict(id=key, group=r["scaffold"]))
        values[key] = {
            k: float(
                matching_errors([v["prediction_ppm"]], [ref], design["penalty"][nuc])[0]
            )
            for k, v in out.items()
        }
    df = pd.DataFrame.from_dict(values, orient="index")
    summary = report(rows, df, df.columns)
    print(
        "reserve",
        nuc,
        "fallback",
        dict(failures),
        summary["metrics"],
        summary["paired_gain_vs"]["second"],
        flush=True,
    )
    return dict(**summary, fallback=dict(failures), design_sha=digest(DEST))


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    local = "archive" not in sys.argv
    info = dict(
        input=(
            "recomputed_weights"
            if local
            else "archived_predictions_with_local_site_grouping"
        ),
        revision=hc_service.version(),
        prior=precision.REVISION,
        weight=hc_service.ROUND_ONE,
        panels={},
    )
    for tag in ("OL500", "NP400", "NP400_lines", "OL500_1H"):
        info["panels"][tag] = published(tag, local)
    if local:
        info["wanjuan"] = {n: reserve(n) for n in ("1H", "13C")}
    dst = WORK / ("replayed.json" if local else "preflight.json")
    dst.write_text(json.dumps(info, indent=2, allow_nan=False) + "\n")
