"""Fit shift predictors that exclude all molecules in the two 2D reference files."""

import hashlib
import json

from rdkit import Chem, RDLogger

from scripts.forward_benchmark_data import DATA, digest
from scripts.train_hc_precision import WORK, examples, train

FOLDER = WORK / "hc_2d"
REFERENCES = ("public_bmrb_2d.jsonl", "public_hsqc_atlas.jsonl")


def reference_keys():
    excluded = set()
    for file in REFERENCES:
        with (DATA / file).open() as f:
            for row in map(json.loads, f):
                excluded.add(row["ik14"])
                mol = Chem.MolFromSmiles(row["smiles"])
                if mol:
                    excluded.add(Chem.MolToInchiKey(mol).split("-")[0])
    return excluded


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    FOLDER.mkdir(exist_ok=True)
    excluded = reference_keys()
    samples = examples(excluded)
    print(len(excluded), {k: len(v) for k, v in samples.items()}, flush=True)
    config = dict(
        excluded=len(excluded),
        excluded_sha256=hashlib.sha256(
            "\n".join(sorted(excluded)).encode()
        ).hexdigest(),
        datasets={name: digest(DATA / name) for name in REFERENCES},
        components=[],
    )
    for w, d, seed in [(128, 5, 1031), (160, 6, 1032), (128, 4, 1033)]:
        config["components"].append(train(samples, w, d, seed, FOLDER))
        (FOLDER / "training.json").write_text(json.dumps(config, indent=2) + "\n")
