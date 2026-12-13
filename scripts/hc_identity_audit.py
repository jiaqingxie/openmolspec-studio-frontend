"""Compare local structure sources with every benchmark in the TU Wien release."""

import gzip, json
from collections import Counter
from rdkit import Chem, RDLogger
from scripts.hc_public_panels import panel, ROOT, WORK, FILES, digest


def main():
    source = ROOT / ".runtime/forward-tuning"
    assigned = source / "hc-assigned.jsonl.gz"
    manifest = json.loads((source / "hc-peak-learning/manifest.json").read_text())
    assert (
        digest(assigned)
        == manifest["inputs"][".runtime/forward-tuning/hc-assigned.jsonl.gz"]
    )
    with gzip.open(assigned, "rt") as f:
        assigned_keys = {r[0] for r in map(json.loads, f) if r[1] == "train"}
    nmrgym = set()
    skipped = 0
    for role in ["train", "val"]:
        name = "../data/nmrgym_only/" + role + ".jsonl"
        assert digest(ROOT / name) == manifest["inputs"][name]
        with (ROOT / name).open() as f:
            for r in map(json.loads, f):
                key = Chem.InchiToInchiKey(r["inchi"]) if r.get("inchi") else ""
                if not key:
                    mol = Chem.MolFromSmiles(r["smiles"])
                    if mol is not None:
                        key = Chem.MolToInchiKey(mol)
                if key:
                    nmrgym.add(key[:14])
                else:
                    skipped += 1
    result = {}
    for label in FILES:
        rows = panel(label)
        keys = set(r["key"] for r in rows)
        stats = dict(
            n=len(rows),
            unique=len(keys),
            assigned=len(keys & assigned_keys),
            nmrgym=len(keys & nmrgym),
            known=sorted(keys & (assigned_keys | nmrgym)),
        )
        result[label] = stats
        print(label, {k: v for k, v in stats.items() if k != "known"}, flush=True)
    info = dict(
        source=manifest["inputs"],
        assigned=len(assigned_keys),
        nmrgym=len(nmrgym),
        unresolved=skipped,
        panels=result,
    )
    (WORK / "identities.json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    main()
