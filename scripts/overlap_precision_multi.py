"""Conservative exclusion against the full target-nucleus corpus, even held-out rows."""

import csv
import json
import sys
import hashlib
import zipfile
import io
from pathlib import Path
from rdkit import Chem, RDLogger
from openmolspec.solution_shifts import analyte
from online_api.simply_model import digest, SRC, WORK, NAMES


def extract(nuc):
    symbol = NAMES[nuc]
    path = WORK / nuc / "public_keys.txt"
    path.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(SRC / "index.bin") as z:
        name = next(
            x
            for x in z.namelist()
            if x.startswith(f"data/heteronuclei/corpora/{symbol}_")
        )
        content = z.read(name)
    checksum = hashlib.sha256(content).hexdigest()
    assert (
        digest(SRC / "SHA256SUMS.txt")
        == "64ea640532d3789b7df59bd47ed385c22c83eee402b3538f29254a6a07e278bd"
    )
    assert checksum + "  " + name in (SRC / "SHA256SUMS.txt").read_text().splitlines()
    rows = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    keys = set()
    seen = set()
    bad = 0
    for i, r in enumerate(rows):
        s = r.get("cansmi") or r.get("smiles") or r["smiles_raw"]
        if s in seen:
            continue
        seen.add(s)
        try:
            mol = analyte(s, nuc)[0]
        except (RuntimeError, ValueError):
            mol = Chem.MolFromSmiles(s)
        if mol is None:
            bad += 1
            continue
        key = Chem.MolToInchiKey(mol)[:14]
        if len(key) != 14:
            bad += 1
            continue
        keys.add(key)
    path.write_text("".join(k + "\n" for k in sorted(keys)))
    info = dict(
        source=name,
        records=i + 1,
        unique_smiles=len(seen),
        unresolved=bad,
        keys=len(keys),
        sha256=digest(path),
        source_sha256=checksum,
        overlap={},
    )
    for tag in ("val", "test", "external", "recent"):
        f = path.parent / (tag + ".jsonl")
        if not f.exists():
            continue
        data = list(map(json.loads, f.read_text().splitlines()))
        ref = {r["graph"][0] if isinstance(r, dict) else r[0] for r in data}
        info["overlap"][tag] = dict(
            n=len(ref), excluded=len(ref & keys), kept=len(ref - keys)
        )
    print(nuc, info, flush=True)
    path.with_suffix(".json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    for nuc in sys.argv[1:]:
        extract(nuc)
