"""Regression tests for structure-only predictions and optional local artifacts."""
import json

import numpy as np
import pytest

pytest.importorskip("rdkit")
from online_api.forward_ensemble import Candidate, transform
from online_api.forward_features import conditions, features
from scripts.benchmark_ei_spectra import EICandidate, peak_list
from scripts.evaluate_forward_candidates import interval
from scripts.forward_benchmark_data import DATA, OUT, records, target
from scripts.replicate_hplc import minutes


def test_missing_and_explicit_conditions():
    assert conditions("rt", {}) == conditions("rt", {"column": " ", "mobile_phase": None})
    assert conditions("rt", {}) != conditions("rt", {"column": "C18"})
    assert conditions("uv", {"solvent": "MeOH"}) == conditions("uv", {"solvent": "methanol"})
    assert conditions("j", {"solvent": "ethanol"}) == []


def test_time_units():
    assert minutes("60 sec") == minutes("1 min.") == 1
    assert minutes("1 to 2 min") is None
    assert minutes("5.1") is None
    assert minutes("0.1 min") is None


@pytest.mark.parametrize("task", ["j", "rt", "uv"])
def test_no_target_input(task):
    row = dict(smiles="c1ccccc1C=O", column="C18")
    contaminated = dict(row, rt_min=17, lambda_max_nm=330, j_all=[4, 8], year=2000,
                        scaffold="test", split="val", ik14="XYZ")
    for a, b in zip(features(task, row), features(task, contaminated)):
        np.testing.assert_array_equal(a, b)


def test_quantiles_and_intervals():
    assert target("j", {"j_all": [0.1, 3, 26]}) is None
    np.testing.assert_allclose(target("j", {"j_all": [2, 10]}), [2, 4, 6, 8, 10])
    np.testing.assert_allclose(transform("j", np.array([[6, 0., 2, 27, 5]])), [[.2, 2, 5, 6, 22]])
    assert interval([1., 1., 1.], ["x", "x", "y"]) == [1., 1.]


def test_ei_window_and_count():
    p = peak_list(np.ones((2, 500)), np.array([18, 500]))
    assert np.count_nonzero(p[0]) == 9
    assert np.count_nonzero(p[1]) == 35


@pytest.mark.parametrize("task", ["rt", "j", "uv"])
def test_single_prediction_matches_saved_batch(task):
    if not (OUT / f"{task}_paired.npz").exists():
        pytest.skip("Optional local experiment artifacts not available")
    model = Candidate(OUT / task)
    rows = {r["ik14"]: r for r, _ in records(task) if r["split"] != "train"}
    with np.load(OUT / f"{task}_paired.npz") as data:
        idx = np.where(data["split"] == "test")[0]
        for i in np.random.default_rng(42).choice(idx, 30, replace=False):
            r = rows[data["ik14"][i]]
            row = {k: r[k] for k in ("smiles", "solvent", "column", "mobile_phase") if k in r}
            value = next(iter(model.predict(row).values()))
            vector = list(value.values()) if task == "j" else [value]
            np.testing.assert_array_equal(vector, data["candidate"][i])


def test_ei_replay():
    if not (OUT / "ei_model.npz").exists():
        pytest.skip("Optional EI model not available")
    rows = [r for r in map(json.loads, (DATA / "massbank_eims.jsonl").read_text().splitlines())
            if r["split"] != "train"]
    model = EICandidate()
    with np.load(OUT / "ei_paired.npz") as data:
        for i in np.where(data["split"] == "test")[0]:
            p = model.predict({"smiles": rows[i]["smiles"]})
            vector = np.zeros(500)
            for peak in p["peaks"]:
                vector[peak["mz"]-15] = peak["intensity"]
            np.testing.assert_allclose(vector, data["candidate"][i], atol=1.e-7, rtol=0)
