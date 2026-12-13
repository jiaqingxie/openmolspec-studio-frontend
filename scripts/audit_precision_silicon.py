"""Evaluate the frozen silicon blend on identity-disjoint test and reserved data."""

from collections import Counter
import json
import gzip
import numpy as np
import torch
from rdkit import RDLogger, Chem
from rdkit.Chem.Scaffolds import MurckoScaffold
from online_api.silicon_kernel import SiliconKernel
from openmolspec.solution_shifts import analyte, site_features
from scripts.evaluate_forward_candidates import interval
from scripts.train_solution_precision import prepare, baseline, macro, ROOT, digest
from scripts.select_precision_silicon import FOLDER


def pool(base):
    with gzip.open(base / "identity-splits.tsv.gz", "rt") as f:
        roles = dict(line.split() for line in f)
    rows = []
    with gzip.open(ROOT / ".runtime/forward-tuning/29Si.jsonl.gz", "rt") as f:
        for key, smi, _, sites, obs in map(json.loads, f):
            if roles[key] != "pool" or len(sites) != 1:
                continue
            group, codes, descriptors = sites[0]
            for src, r, sol, peaks, _ in obs:
                if src == "legacy" and r == "pool" and len(peaks) == 1:
                    rows.append(
                        (key, smi, group[0], sol, peaks[0], None, (codes, descriptors))
                    )
    assert len(rows) == len(set(r[0] for r in rows)) == 443
    return rows, roles


def external(roles):
    path = ROOT / ".runtime/forward-tuning/nmrshiftdb2.sd"
    stats = Counter()
    rows = []
    with path.open("rb") as f:
        for block in f.read().split(b"$$$$"):
            if b"<Spectrum 29Si " not in block:
                continue
            text = block.decode("latin-1").replace("\r", "").lstrip("\n")
            # The title may itself be empty. The counts line must follow three header lines.
            lines = text.splitlines()
            header = next(
                (
                    i
                    for i, line in enumerate(lines)
                    if "V2000" in line or "V3000" in line
                ),
                None,
            )
            if header is None:
                stats["unreadable"] += 1
                continue
            mol = Chem.MolFromMolBlock(
                "\n" * (3 - header) + text.split("M  END")[0] + "M  END\n",
                removeHs=False,
            )
            if mol is None:
                stats["unreadable"] += 1
                continue
            for part in text.split("<Spectrum 29Si ")[1:]:
                entries = [x for x in part.splitlines()[1].strip().split("|") if x]
                if len(entries) != 1:
                    stats["multiple_signals"] += 1
                    continue
                value, _, idx = entries[0].split(";")[:3]
                if (
                    not idx.isdigit()
                    or int(idx) >= mol.GetNumAtoms()
                    or mol.GetAtomWithIdx(int(idx)).GetAtomicNum() != 14
                ):
                    stats["assignment"] += 1
                    continue
                try:
                    smi = Chem.MolToSmiles(Chem.RemoveHs(mol))
                    m, _ = analyte(smi, "29Si")
                    key = Chem.MolToInchiKey(m)[:14]
                    sites = site_features(m, "29Si")
                    if len(sites) != 1 or len(key) != 14:
                        raise ValueError()
                except (ValueError, RuntimeError):
                    stats["unsupported"] += 1
                    continue
                if key in roles:
                    stats["overlap"] += 1
                    continue
                group, codes, descriptors = sites[0]
                rows.append(
                    (key, smi, group[0], 0, float(value), None, (codes, descriptors))
                )
    return rows, dict(source=digest(path), excluded=stats)


def evaluate(base, models, selected, rows, train):
    y = np.array([r[4] for r in rows])
    orig = baseline(base, rows)
    keys, a = macro(rows, abs(y - orig))
    sc = {
        r[0]: MurckoScaffold.MurckoScaffoldSmiles(mol=analyte(r[1], "29Si")[0]) or r[0]
        for r in rows
    }
    scaffolds = [sc[k] for k in keys]
    assert not set(keys).intersection(train)

    def stats(x):
        return dict(
            mean=float(x.mean()),
            median=float(np.median(x)),
            p90=float(np.quantile(x, 0.90)),
            max=float(x.max()),
        )

    result = dict(
        identities=len(keys),
        observations=len(y),
        scaffolds=len(set(scaffolds)),
        web=stats(a),
        models={},
    )
    for name, m in models.items():
        new = m.predict([(r[1], r[3]) for r in rows])
        pred = orig + m.spec["weight"] * (new - orig)
        _, b = macro(rows, abs(y - pred))
        delta = a - b
        result["models"][name] = dict(
            blended=stats(b),
            kernel=stats(macro(rows, abs(y - new))[1]),
            gain=float(delta.mean()),
            improved=int(sum(delta > 0)),
            identity_ci95=interval(delta, keys),
            scaffold_ci95=interval(delta, scaffolds),
        )
    print(len(keys), result["web"], result["models"][selected], flush=True)
    return result


def main():
    base, data = prepare("29Si")
    report = json.loads((FOLDER / "decision.json").read_text())
    chosen = report["spec"]
    models = {}
    for k, r in report["validation"].items():
        path = FOLDER / (k + ".json")
        assert digest(path) == r["sha256"]
        spec = json.loads(path.read_text())
        assert digest(base / "model.json") == spec["baseline"]
        assert all(
            digest(FOLDER / m["file"]) == m["sha256"] for m in spec["components"]
        )
        models[k] = SiliconKernel(FOLDER, spec)
    reserved, roles = pool(base)
    train = set(r[0] for r in data["train"])
    ext, report["external_source"] = external(roles)
    print("external", len(ext), report["external_source"], flush=True)
    panels = dict(val=data["val"], test=data["test"], reserved=reserved)
    if ext:
        panels["external"] = ext
    report["panels"] = {}
    seen = set(train)
    for role, rows in panels.items():
        res = evaluate(base, models, chosen, rows, train)
        assert not seen.intersection(r[0] for r in rows)
        seen.update(r[0] for r in rows)
        if role == "val":
            for name, item in res["models"].items():
                np.testing.assert_allclose(
                    item["blended"]["mean"],
                    report["validation"][name]["selected"],
                    atol=1e-7,
                )
        report["panels"][role] = res
    report["split"] = digest(base / "identity-splits.tsv.gz")
    report["decision"] = digest(FOLDER / "decision.json")
    report["support_upgrade"] = all(
        report["panels"][role]["models"][chosen]["identity_ci95"][0] > 0
        for role in ["test", "reserved"]
    )
    (ROOT / "results/precision_silicon_audit.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
