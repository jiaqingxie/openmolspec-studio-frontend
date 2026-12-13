"""Build the optional local search index from the cleaned MassSpecGym records."""
import argparse
import gzip
import json
from pathlib import Path

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors as rd


def build(source, dest):
    rows = {}
    with gzip.open(source, "rt") as stream:
        for line in stream:
            r = json.loads(line)
            key = r["ik14"]
            if key in rows or len(r["smiles"]) > 256 or "." in r["smiles"]:
                continue
            mol = Chem.MolFromSmiles(r["smiles"])
            if not mol or Chem.GetFormalCharge(mol) or mol.GetNumHeavyAtoms() > 100:
                continue
            rows[key] = (rd.CalcExactMolWt(mol), Chem.MolToSmiles(mol), rd.CalcMolFormula(mol))
    dest.write_text(json.dumps(sorted(rows.values()), separators=(",", ":")))
    print(f"Indexed {len(rows)} unique molecular connectivities")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.source, args.destination)
