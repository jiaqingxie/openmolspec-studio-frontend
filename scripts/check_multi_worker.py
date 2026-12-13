"""Check actual worker dispatch, order, counterions, revision mismatch, validation and fallback."""

import json
import sys
from pathlib import Path
import numpy as np
from rdkit import Chem
import torch
from online_api.multi_service import dispatch, version, MANIFEST
from online_api.warm_worker import _run_solution_shift
from scripts.data_precision_multi import ROOT, WORK, base

EXAMPLES = {
    "19F": "Fc1ccc(C(F)(F)F)cc1",
    "31P": "COP(=O)(O)CP(=O)(O)O",
    "11B": "OB(O)c1ccc(B2OC(C)(C)C(C)(C)O2)cc1",
}


def request(nuc, smi, sol=None, rev=None):
    return dispatch(
        dict(
            model_dir=str(base(nuc)),
            nucleus=nuc,
            smiles=smi,
            solvent=sol,
            prediction_profile="multi",
            prediction_revision=rev or version(),
        ),
        _run_solution_shift,
    )


def check(nuc):
    s = EXAMPLES[nuc]
    r = request(nuc, s)
    print(
        nuc,
        r.get("prediction_profile"),
        r.get("prediction_fallback"),
        r["records"][0]["environments"],
        flush=True,
    )
    assert r["prediction_profile"] == "multi" and r["prediction_revision"] == version()
    rec = r["records"][0]
    assert len(rec["environments"]) == 2 and rec["atom_indices"] == sorted(
        rec["atom_indices"]
    )
    mol = Chem.MolFromSmiles(s)
    x = dict(zip(rec["atom_indices"], rec["prediction_ppm"]))
    changed = []
    for i in range(mol.GetNumAtoms()):
        t = Chem.MolToSmiles(mol, canonical=False, rootedAtAtom=i)
        order = list(mol.GetPropsAsDict(True, True)["_smilesAtomOutputOrder"])
        v = request(nuc, t)
        assert v["prediction_profile"] == "multi"
        row = v["records"][0]
        changed.extend(
            [
                abs(x[order[j]] - p)
                for j, p in zip(row["atom_indices"], row["prediction_ppm"])
            ]
        )
    assert max(changed) < 0.001, max(changed)
    salt = request(nuc, "[Na+]." + s)["records"][0]
    assert salt["atom_indices"] == [i + 1 for i in rec["atom_indices"]]
    np.testing.assert_allclose(salt["prediction_ppm"], rec["prediction_ppm"], atol=1e-5)
    v = request(nuc, s, "CDCl3")
    assert v["prediction_profile"] == "multi" and v["records"][0]["solvent"] == "CDCl3"
    assert v["records"][0]["prediction_ppm"] != rec["prediction_ppm"]
    wrong = request(nuc, s, rev="invalid")
    assert (
        wrong.get("prediction_fallback") == "candidate_revision_mismatch"
        and wrong["prediction_profile"] != "multi"
    )
    for invalid in ("CCO", s + "." + s):
        try:
            request(nuc, invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(invalid)
    single = request(
        nuc, {"19F": "Fc1ccccc1", "31P": "OP(=O)(O)O", "11B": "OB(O)c1ccccc1"}[nuc]
    )
    assert single["prediction_profile"] == (
        "precision" if MANIFEST[nuc]["multi_only"] else "multi"
    )
    return dict(
        example=rec,
        checkpoint_sha256=r["checkpoint_sha256"],
        component_sha256=r["component_sha256"],
        max_permutation_delta=max(changed),
        permutations=mol.GetNumAtoms(),
        counterion=True,
        solvent=True,
        rejected_wrong_revision=True,
        invalid_cases=2,
        single=single["prediction_profile"],
    )


if __name__ == "__main__":
    torch.set_num_threads(1)
    for n in sys.argv[1:]:
        ans = check(n)
        (WORK / n / "worker.json").write_text(
            json.dumps(dict(ans, revision=version()), indent=2) + "\n"
        )
