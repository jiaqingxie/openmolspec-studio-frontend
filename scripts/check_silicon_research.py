"""Independent reproduction from per-molecule web calls, plus assigned external probes."""

import json
import gzip
import numpy as np
import torch
from collections import Counter, defaultdict
from rdkit import Chem, RDLogger
from online_api.warm_worker import _run_solution_shift
from online_api.silicon_research import revise, version, ROOT
from openmolspec.solution_shifts import analyte, site_features

BASE = ROOT.parent / "runs/solution-shifts-selected/29Si"
SOLVENTS = (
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


def run(smi, sol):
    b = _run_solution_shift(
        dict(smiles=smi, nucleus="29Si", solvent=SOLVENTS[sol], model_dir=str(BASE))
    )
    new = revise(b)
    old = b["records"][0]
    r = new["records"][0]
    assert old["atom_indices"] == r["atom_indices"]
    assert [e["atom_indices"] for e in r["environments"]] == [
        e["atom_indices"] for e in old["environments"]
    ]
    assert new["unit"] == "ppm"
    if len(old["environments"]) == 1:
        assert old == r and new["prediction_profile"] == "baseline"
    else:
        assert new["prediction_profile"] == "silicon_research"
    return b, new


def external(roles):
    counts = Counter()
    values = []
    for block in (
        (ROOT / ".runtime/forward-tuning/nmrshiftdb2.sd").read_bytes().split(b"$$$$")
    ):
        if b"<Spectrum 29Si " not in block:
            continue
        text = block.decode("latin-1").replace("\r", "").lstrip("\n")
        for part in text.split("<Spectrum 29Si ")[1:]:
            entries = [x for x in part.splitlines()[1].strip().split("|") if x]
            if len(entries) < 2:
                continue
            header = next(
                i
                for i, line in enumerate(text.splitlines())
                if "V2000" in line or "V3000" in line
            )
            mol = Chem.MolFromMolBlock(
                "\n" * (3 - header) + text.split("M  END")[0] + "M  END\n",
                removeHs=False,
            )
            if mol is None:
                counts["unreadable"] += 1
                continue
            truth = {}
            for e in entries:
                y, _, idx = e.split(";")[:3]
                i = int(idx)
                assert mol.GetAtomWithIdx(i).GetAtomicNum() == 14
                truth[i] = float(y)
            for a in mol.GetAtoms():
                a.SetAtomMapNum(a.GetIdx() + 1)
            smi = Chem.MolToSmiles(Chem.RemoveHs(mol))
            original = [
                a.GetAtomMapNum() - 1 for a in Chem.MolFromSmiles(smi).GetAtoms()
            ]
            m, indices = analyte(smi, "29Si")
            sites = site_features(m, "29Si")
            if len(sites) < 2:
                counts["equivalent"] += 1
                continue
            key = Chem.MolToInchiKey(m)[:14]
            if key in roles:
                counts["overlap"] += 1
                continue
            if set(truth) != {original[indices[i]] for g, _, _ in sites for i in g}:
                counts["incomplete"] += 1
                continue
            b, new = run(smi, 0)
            y = [truth[original[i]] for i in b["records"][0]["atom_indices"]]

            def err(x):
                return float(
                    np.abs(np.array(x["records"][0]["prediction_ppm"]) - y).mean()
                )

            values.append(dict(ik14=key, n=len(y), web=err(b), research=err(new)))
    return dict(exclusions=counts, records=values)


def main():
    with gzip.open(BASE / "identity-splits.tsv.gz", "rt") as f:
        roles = dict(line.split() for line in f)
    report = json.loads((ROOT / "results/precision_silicon_crossfit.json").read_text())
    test = defaultdict(list)
    with gzip.open(ROOT / ".runtime/forward-tuning/29Si.jsonl.gz", "rt") as f:
        for key, smi, sc, sites, obs in map(json.loads, f):
            if roles[key] != "test" or len(sites) < 2:
                continue
            seen = set()
            for _, _, sol, peaks, _ in obs:
                sig = (sol, tuple(sorted(peaks)))
                if sig in seen or len(peaks) != len(sites):
                    continue
                seen.add(sig)
                b, new = run(smi, sol)
                test[key].append(
                    [
                        float(
                            np.mean(
                                abs(
                                    np.sort(
                                        [
                                            e["prediction_ppm"]
                                            for e in x["records"][0]["environments"]
                                        ]
                                    )
                                    - np.sort(peaks)
                                )
                            )
                        )
                        for x in (b, new)
                    ]
                )
    mae = np.mean([np.mean(v, axis=0) for v in test.values()], axis=0)
    test_ref = report["panels"]["test"]
    assert len(test) == test_ref["n"]
    np.testing.assert_allclose(
        mae, [test_ref["web"], test_ref["corrected"]["mean"]], atol=1e-4
    )
    print(len(test), mae, flush=True)
    s = "C[Si](C)(C)O[Si](C)(C)O"
    example = run(s, 0)[1]["records"][0]
    run("C[Si](C)(C)C", 0)
    result = dict(
        revision=version(),
        n=len(test),
        mae=mae.tolist(),
        single_unchanged=True,
        example=example,
        external=external(roles),
    )
    print(result["external"], flush=True)
    (ROOT / "results/precision_silicon_worker.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
