"""Test the public silicon expert on data outside the corresponding published corpus."""

import json
import numpy as np
from rdkit import RDLogger
from rdkit.Chem.Scaffolds import MurckoScaffold
from openmolspec.solution_shifts import analyte
import torch
from scripts.audit_precision_silicon import pool, external, baseline
from scripts.train_solution_precision import macro
from scripts.compare_precision_multi import scores
from scripts.audit_precision_multi import SOL
from scripts.data_precision_multi import base, WORK, digest
from online_api.simply_model import load, forward


def main():
    path = WORK / "29Si"
    keys = path / "public_keys.txt"
    assert digest(keys) == json.loads(keys.with_suffix(".json").read_text())["sha256"]
    exclude = set(keys.read_text().splitlines())
    folder = base("29Si")
    rows, roles = pool(folder)
    ext, src = external(roles)
    model = load("29Si")
    result = dict(db=src, excluded=digest(keys))
    for name, raw in [("pool", rows), ("db", ext)]:
        supported = []
        v = []
        bad = 0
        for r in raw:
            if r[0] in exclude:
                continue
            m, _ = analyte(r[1], "29Si")
            from rdkit import Chem

            smi = Chem.MolToSmiles(m)
            order = list(m.GetPropsAsDict(True, True)["_smilesAtomOutputOrder"])
            try:
                shift = float(forward(model, [(smi, SOL[r[3]])])[0][order.index(r[2])])
            except ValueError:
                bad += 1
                continue
            supported.append(r)
            v.append(shift)
        report = dict(
            rows=len(raw), overlap=sum(r[0] in exclude for r in raw), unsupported=bad
        )
        if supported:
            web = baseline(folder, supported)
            y = np.array([r[4] for r in supported])
            keys, a = macro(supported, abs(y - web))
            _, b = macro(supported, abs(y - v))
            sc = {
                r[0]: MurckoScaffold.MurckoScaffoldSmiles(mol=analyte(r[1], "29Si")[0])
                or r[0]
                for r in supported
            }
            report.update(
                n=len(keys),
                scores=scores(
                    dict(web=a, Simply2D=b), [sc[k] for k in keys], "Simply2D"
                ),
            )
        print(name, report, flush=True)
        result[name] = report
    (path / "probe.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    RDLogger.DisableLog("rdApp.*")
    torch.set_num_threads(1)
    main()
