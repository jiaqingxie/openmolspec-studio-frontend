"""Properties of the unassigned site-list specialist."""

import numpy as np
import pytest

pytest.importorskip("rdkit")
from online_api.proton_sites import decode_sites, features, spectrum
from scripts.fit_precision_sites import align


def test_one_split_does_not_duplicate_both_positions():
    s = decode_sites(
        np.array([2.0, 7.0]),
        np.array([[0.97, 0.75], [0.89, 0.01]]),
        np.array([0.3, 0.4]),
        3,
    )
    np.testing.assert_allclose(s, [1.85, 2.15, 7.0])


def test_sites_keep_a_wide_gap_and_only_split_valid_pairs():
    x = np.array(
        [
            [2.0, 0.98, 0.75, 0.3, 0.0, 2.0, 2.0, 1, 0, 0],
            [7.0, 0.95, 0.01, 0.4, 0.0, 7.0, 7.0, 1, 0, 0],
        ]
    )
    for value in [10, 2]:
        p = spectrum(
            x,
            value,
            np.array([2.0, 4.5, 7.0]),
            value,
            count_weight=1.0,
            shift_weight=0.0,
            spread_scale=1.0,
            curve_weight=1.0,
            limit_pairs=True,
        )
        np.testing.assert_allclose(p, [2.0, 7.0])
    p = spectrum(
        x,
        1,
        np.array([4.5]),
        1,
        count_weight=1.0,
        shift_weight=0.0,
        spread_scale=1.0,
        curve_weight=1.0,
    )
    np.testing.assert_allclose(p, [2.0], atol=1e-5)


def test_batch_molecule_boundaries():
    rng = np.random.default_rng(454)
    counts = np.array([1, 7, 9, 3])
    x = rng.normal(size=(counts.sum(), 15)).astype(np.float32)
    shift = rng.normal(size=(len(x), 4)).astype(np.float32)
    flat, summaries, anchors = features(x, shift, counts)
    start = 0
    for j, n in enumerate(counts):
        k = slice(start, start + n)
        a, b, c = features(x[k], shift[k], counts[j : j + 1])
        np.testing.assert_allclose(flat[k], a, atol=1e-5)
        np.testing.assert_allclose(summaries[j], b[0], atol=1e-5)
        np.testing.assert_allclose(anchors[k], c)
        start += n


def test_outlier_never_used_as_site_target():
    a = np.zeros((2, 41))
    a[:, 0] = 1
    z = align(a, np.array([2.0, 7.0]), [2], [3], np.array([2.0, 7.0, 870.0]))
    np.testing.assert_allclose(z[:, 0], [2.0, 7.0])
    assert np.isnan(z[:, 1]).all()


def test_strictly_repeated_labels_remain_unassigned():
    v = decode_sites(np.array([2.0]), np.array([[0.95, 0.01]]), np.array([0.02]), 4)
    np.testing.assert_allclose(v, [1.99, 2.0, 2.0, 2.01])


def test_specialist_backbone_mismatch_is_rejected(monkeypatch):
    from online_api import precision, proton_ensemble

    if "proton_sites" not in precision.MANIFEST:
        pytest.skip("Site specialist not selected")
    monkeypatch.setattr(
        precision,
        "verified_parts",
        lambda folder, name, sha: {"base": "abc", "previous": "wrong"},
    )
    monkeypatch.setattr(precision, "check", lambda path, sha: None)
    monkeypatch.setattr(proton_ensemble, "ProtonEnsemble", lambda *args: None)
    with pytest.raises(ValueError, match="backbone"):
        precision.proton_list_model.__wrapped__()
