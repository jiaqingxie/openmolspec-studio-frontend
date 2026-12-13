"""Regression checks for updating an existing two-proton HSQC pair."""

import pytest
import numpy as np

pytest.importorskip("rdkit")
from online_api import hc_geminal as gem


def test_one_tree():
    node = {
        "split_feature": 0,
        "threshold": 0.1,
        "left_child": {"leaf_value": 0.45},
        "right_child": {"leaf_value": 0.3},
    }
    assert gem.tree_predict([node], [[0.1], [0.15]]).tolist() == [0.45, 0.3]


@pytest.mark.parametrize("flip", [False, True])
def test_center_unchanged(monkeypatch, flip):
    pytest.importorskip("torch_geometric")
    rows = [
        dict(carbon_atom_index=0, ppm=[18.0, 1.2]),
        dict(carbon_atom_index=1, ppm=[59.0, 3.58]),
        dict(carbon_atom_index=1, ppm=[59.0, 3.62]),
    ]
    if flip:
        rows.reverse()
    old = np.array([r["ppm"] for r in rows])
    mask = np.array([r["carbon_atom_index"] == 1 for r in rows])
    monkeypatch.setattr(gem, "trees", lambda: [{"leaf_value": 0.32}])
    candidate, n = gem.positions("CCO", "CDCl3", rows, old)
    assert n == 1
    assert np.array_equal(candidate[~mask], old[~mask])
    assert np.allclose(candidate[mask].mean(0), old[mask].mean(0))
    assert np.allclose(candidate[:, 0], old[:, 0])
    assert np.allclose(np.diff(candidate[mask, 1]), -0.32 if flip else 0.32)
    assert np.array_equal(old, np.array([r["ppm"] for r in rows]))


def test_only_ch2():
    from rdkit import Chem

    with pytest.raises(ValueError):
        gem.describe(Chem.MolFromSmiles("CCO"), 0, 0, 18.0, 1.25, 0.1)


def test_reject_duplicated_carbon():
    pytest.importorskip("torch_geometric")
    rows = [dict(carbon_atom_index=0, ppm=[18.0, 1.2])] * 3
    with pytest.raises(ValueError, match="multiplicity"):
        gem.positions("CCO", "CDCl3", rows, [[18.0, 1.2]] * 3)


def test_single_site_does_not_load_tree(monkeypatch):
    pytest.importorskip("torch_geometric")
    rows = [dict(carbon_atom_index=0, ppm=[18.0, 1.2])]
    monkeypatch.setattr(gem, "trees", lambda: pytest.fail("loaded tree"))
    v, n = gem.positions("CCO", "CDCl3", rows, [[18.0, 1.2]])
    assert n == 0 and np.array_equal(v, [[18.0, 1.2]])


def test_hsqc_summary_shows_all_pairs_and_missing_measured_values():
    from online_api import serve

    predictions = [
        {"carbon_atom_index": 2, "ppm": [41.26, 1.125]},
        {"carbon_atom_index": 2, "ppm": [41.26, 1.355]},
    ]
    out = dict(
        task="nmr.hsqc.transpeaknet",
        prediction_profile="hc2",
        solvent="CDCl3",
        hsqc_predicted=predictions,
        hsqc_measured=[[41.22, 1.1], [188.3, 9.0]],
        hsqc_assignments=[
            dict(peak_index=0, carbon_atom_index=2, predicted_ppm=predictions[0]["ppm"])
        ],
        unmatched_peak_indices=[1],
    )
    for zh in (True, False):
        text = "\n".join(serve._prediction_summary(out["task"], out, "CCCO", zh))
        assert "CCCO" in text and "CDCl3" in text
        assert "| 2 | 41.26 | 1.125 |" in text and "| 2 | 41.26 | 1.355 |" in text
        assert "| 1 | 41.22 / 1.100 | 2 | 41.26 / 1.125 |" in text
        assert "188.30 / 9.000" in text and ("未匹配" if zh else "Unmatched") in text
        assert not any(name in text for name in ("propanol", "丙醇", "类似结构"))
