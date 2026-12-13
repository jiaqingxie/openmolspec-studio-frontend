"""Extra connectivity exclusions for 19F anchor data and the published PFAS keys."""

import csv
import json
import re
from rdkit import Chem, RDLogger
from openmolspec.solution_shifts import analyte
from online_api.simply_model import WORK, SRC, digest
from scripts.data_precision_multi import ROOT


def extra():
    RDLogger.DisableLog("rdApp.*")
    dest = WORK / "19F"
    pfas = SRC / "data/heteronuclei/rao_pfas_keys.csv"
    db = ROOT / ".runtime/forward-tuning/nmrshiftdb2.sd"
    assert digest(db) == json.loads((dest / "external.json").read_text())["source"]
    assert (
        digest(pfas) + "  data/heteronuclei/rao_pfas_keys.csv"
        in (SRC / "SHA256SUMS.txt").read_text().splitlines()
    )
    keys = set()
    bad = 0
    with pfas.open() as f:
        for r in csv.DictReader(f):
            keys.add(Chem.MolToInchiKey(Chem.MolFromSmiles(r["cansmi"]))[:14])
    npfas = len(keys)
    for b in db.read_bytes().split(b"$$$$"):
        if b"<Spectrum 19F " not in b:
            continue
        text = b.decode("latin-1").replace("\r", "").lstrip("\n")
        header = next(
            (
                i
                for i, x in enumerate(text.splitlines())
                if "V2000" in x or "V3000" in x
            ),
            None,
        )
        m = (
            None
            if header is None
            else Chem.MolFromMolBlock(
                "\n" * (3 - header) + text.split("M  END")[0] + "M  END\n"
            )
        )
        if m is None:
            bad += 1
            continue
        try:
            m = analyte(Chem.MolToSmiles(m), "19F")[0]
        except ValueError:
            pass
        keys.add(Chem.MolToInchiKey(m)[:14])
    keys.discard("")
    p = dest / "anchors.txt"
    p.write_text("".join(k + "\n" for k in sorted(keys)))
    info = dict(
        db=digest(db),
        pfas=digest(pfas),
        pfas_count=npfas,
        keys=len(keys),
        unresolved=bad,
        sha256=digest(p),
    )
    for role in ("recent", "external", "test"):
        records = map(json.loads, (dest / (role + ".jsonl")).read_text().splitlines())
        rows = {r["graph"][0] if isinstance(r, dict) else r[0] for r in records}
        info[role] = len(rows & keys)
    print(info)
    p.with_suffix(".json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    extra()
