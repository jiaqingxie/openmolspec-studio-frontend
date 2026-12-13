"""Molecular invariance, unknown features and validation boundaries."""

import numpy as np
import pytest
from online_api.silicon_kernel import encode, matrix, distances, affinity


def test_si_order_and_counterion():
    a = encode("Cl[Si](OC)(C)C", 1)
    b = encode("CO[Si](C)(C)Cl", 1)
    assert a == b
    assert encode("C[Si](C)(C)[O-].[Na+]", 1) == encode("[Na+].[O-][Si](C)(C)C", 1)
    assert a != encode("Cl[Si](OC)(C)C", 5)


def test_mixed_environments_are_rejected():
    with pytest.raises(ValueError, match="one distinct"):
        encode("C[Si](C)(C)O[Si](O)(C)C", 1)
    assert len(encode("C[Si](C)(C)O[Si](C)(C)C", 1)) == 3


def test_unseen_features_do_not_collapse_distance():
    a, n, v = matrix([dict(a=1.0)])
    b, m, _ = matrix([dict(a=1.0, new=1.0), dict(a=1.0)], v)
    d = distances(b, m, a, n)
    np.testing.assert_allclose(d.ravel(), [np.sqrt(2 / 3), 0.0])
    for name in ("laplace", "joint", "rbf"):
        k = affinity([d], name, 1.0)
        assert 0 < k[0, 0] < k[1, 0] == 1.0


@pytest.mark.parametrize("zh", [True, False])
def test_silicon_summary_lists_only_calculated_assignments(zh):
    from online_api.serve import _summarize_completed_steps

    key = "nmr.forward.29Si"
    smi = "C[Si](C)(C)O[Si](C)(C)O"
    record = {
        "solvent": None,
        "environments": [
            {"prediction_ppm": 7.951324, "atom_indices": [1]},
            {"prediction_ppm": -11.318881, "atom_indices": [5]},
        ],
    }
    value = {"task": key, "prediction_profile": "silicon_research", "records": [record]}
    row = {"task": key, "status": "completed", "inputs": {"smiles": smi}}
    answer = _summarize_completed_steps([row], [value], zh)
    assert "`[1]` · δ **7.951 ppm**" in answer and "`[5]` · δ **-11.319 ppm**" in answer
    assert smi in answer and "CDCl" not in answer
    assert ("试验模型" if zh else "experimental") in answer
    assert ("对称" if zh else "symmetric") not in answer
    record["solvent"] = "CDCl3"
    plain = _summarize_completed_steps(
        [row], [dict(value, prediction_profile="baseline")], zh
    )
    assert (
        "CDCl3" in plain
        and "试验模型" not in plain
        and "experimental multi" not in plain
    )
