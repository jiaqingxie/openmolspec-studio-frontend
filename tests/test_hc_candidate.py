"""Contract tests for the opt-in H/C predictor. Small deterministic fixtures need no data downloads."""

import math
import numpy as np
import pytest
from online_api import precision, serve, hc_service, hc_worker


@pytest.fixture
def models():
    pytest.importorskip("rdkit")
    pytest.importorskip("torch")
    from online_api import hc_simply

    return hc_simply


def req(n="1H", **kwargs):
    p = dict(
        nucleus=n,
        smiles="CCO",
        solvent="CDCl3",
        prediction_profile="hc2",
        prediction_revision=hc_service.version(),
    )
    return dict(p, **kwargs)


def base(p):
    assert "prediction_profile" not in p
    n = p["nucleus"]
    r = dict(
        smiles=p["smiles"],
        nucleus=n,
        unit="ppm",
        sites=[
            dict(atom_indices=[i], shift_ppm=float(i + 1))
            for i in range(3 if n == "1H" else 2)
        ],
    )
    if n == "1H":
        r["total_protons"] = 6
    return dict(
        task="nmr.forward." + n,
        unit="ppm",
        records=[r],
        model="base",
        checkpoint_sha256="abc",
    )


@pytest.fixture
def prior(monkeypatch):
    def old(task, q, handler):
        assert (
            q["prediction_profile"] == "precision"
            and q["prediction_revision"] == precision.REVISION
        )
        d = handler(q)
        if q.get("proton_list"):
            d["nmrgym"] = {"prediction_ppm": [0.3, 0.3, 5.0]}
        return dict(
            d, prediction_profile="precision", prediction_revision=precision.REVISION
        )

    monkeypatch.setattr(precision, "dispatch", old)


@pytest.mark.parametrize(
    "n,x,expected",
    [
        ("1H", [1.234, 3.612, 4.89], [1.234, 3.0, 3.612]),
        ("13C", [18.564, 55.1, 900.0], [18.564, 55.1]),
    ],
)
def test_contract(models, prior, monkeypatch, n, x, expected):
    def predict(nuc, inputs, weight):
        assert (
            nuc == n
            and inputs == [("CCO", "CDCl3")]
            and weight == hc_service.ROUND_ONE[n]
        )
        return [np.array(x)]

    monkeypatch.setattr(models, "predict", predict)
    p = req(n)
    out = hc_worker.dispatch(p, base)
    assert out["prediction_profile"] == "hc2" and not out.get("prediction_fallback")
    assert out["prediction_revision"] == hc_service.version()
    r = out["records"][0]
    assert r["solvent"] == "CDCl3" and r["prediction_ppm"] == expected
    assert r["atom_indices"] == [v["atom_indices"] for v in r["peaks"]]
    if n == "1H":
        assert (
            r["retained_sites"] == [2]
            and sum(r["integrals"]) == r["total_protons"] == 6
        )
        assert r["integrals"] == [3, 1, 2]
    for zh in [True, False]:
        summary = serve._summarize_completed_steps(
            [dict(task=out["task"], status="completed", inputs=p)], [out], zh
        )
        assert "CDCl3" in summary and "Simply2D" in summary
        assert all(
            (f"{v:.3f}" if n == "1H" else f"{v:.2f}") in summary for v in expected
        )
        if not zh:
            assert "原子" not in summary


def test_list_preserved(prior):
    out = hc_worker.dispatch(req(proton_list=True, solvent=None), base)
    assert out["nmrgym"]["prediction_ppm"] == [0.3, 0.3, 5.0]
    assert out["prediction_profile"] == "precision"


def test_bad_smiles_no_retry():
    def bad(p):
        raise ValueError("Invalid SMILES")

    with pytest.raises(ValueError, match="Invalid SMILES"):
        hc_worker.dispatch(req(smiles="bad"), bad)


def test_revision(prior):
    out = hc_worker.dispatch(req("13C", prediction_revision="other"), base)
    assert out["prediction_fallback"] == "candidate_revision_mismatch"
    assert out["prediction_profile"] == "precision"


@pytest.mark.parametrize("raw", [[3.0], [4.0, math.nan, 0.0], [1.0, 1000.0, 3.0]])
def test_bad_model_output(models, prior, monkeypatch, raw):
    monkeypatch.setattr(models, "predict", lambda *_: [np.array(raw)])
    out = hc_worker.dispatch(req("1H"), base)
    assert out["prediction_fallback"] == "hc_ValueError" and out["model"] == "base"


def test_equivalence(models):
    base = dict(
        smiles="CC(C)C",
        nucleus="13C",
        sites=[
            dict(atom_indices=[0, 2, 3], shift_ppm=3.0),
            dict(atom_indices=[1], shift_ppm=5.0),
        ],
    )
    rec = hc_worker.reconstruct(base, [19, 32, 20, 21], None)
    assert rec["atom_indices"] == [[0, 2, 3], [1]] and rec["prediction_ppm"] == [
        20.0,
        32.0,
    ]
    with pytest.raises(ValueError, match="Atom map"):
        hc_worker.reconstruct(
            dict(base, sites=base["sites"][:1]), [19, 32, 20, 21], None
        )


def test_checksum_rejected(models, tmp_path):
    file = tmp_path / "invalid.pt"
    file.write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        models.verify(file, models.FILES["1H"][2][1])


def test_partial_weights(models, monkeypatch, prior):
    def missing(*a):
        raise FileNotFoundError()

    monkeypatch.setattr(models, "predict", missing)
    out = hc_worker.dispatch(req("13C"), base)
    assert (
        out["prediction_profile"] == "precision"
        and out["prediction_fallback"] == "hc_FileNotFoundError"
    )
    assert "回退" in "".join(serve._prediction_summary(out["task"], out, "CCO", True))


def test_outside_scope(models):
    for smi in ("[CH3]", "[2H]C", "C" * 129, "N"):
        with pytest.raises(ValueError):
            hc_worker.validate(smi, "1H")


def test_blend(models, monkeypatch):
    monkeypatch.setattr(models, "load", lambda _, cycle: cycle)
    monkeypatch.setattr(
        models,
        "forward",
        lambda cycle, rows: [np.array([0.0, 4.0 * cycle]) for _ in rows],
    )
    assert models.predict("1H", [("CCO", None)], 0.25)[0].tolist() == [0.0, 7.0]
