"""Preview profile never bypasses molecular validation and preserves fallback provenance."""

import pytest
from online_api import multi_service, serve, precision


def payload(**changes):
    return dict(
        dict(
            nucleus="19F",
            smiles="FCCF",
            solvent=None,
            prediction_revision=multi_service.version(),
            prediction_profile="multi",
        ),
        **changes,
    )


def base(p):
    assert "prediction_profile" not in p and "prediction_revision" not in p
    return dict(
        task="nmr.forward." + p["nucleus"],
        records=[
            dict(
                smiles=p["smiles"],
                environments=[
                    dict(atom_indices=[0, 3], prediction_ppm=-121.255),
                    dict(atom_indices=[6], prediction_ppm=-110.09),
                ],
            )
        ],
        unit="ppm",
        checkpoint_sha256="base",
    )


def test_non_opt_in():
    with pytest.raises(ValueError):
        multi_service.dispatch(payload(prediction_profile="baseline"), base)
    with pytest.raises(ValueError):
        multi_service.dispatch(payload(nucleus="1H"), base)
    assert precision.REVISION != multi_service.version()


def test_invalid_molecule():
    def error(p):
        raise ValueError("invalid_structure")

    with pytest.raises(ValueError, match="invalid_structure"):
        multi_service.dispatch(payload(), error)


@pytest.mark.parametrize(
    "rev,expected",
    [
        ("older", "candidate_revision_mismatch"),
        (multi_service.version(), "candidate_OSError"),
    ],
)
def test_missing_model(monkeypatch, rev, expected):
    def missing(b, n):
        raise OSError("not present")

    monkeypatch.setattr(multi_service, "revise", missing)
    monkeypatch.setattr(
        precision,
        "dispatch",
        lambda task, p, handler: dict(handler(p), prediction_profile="baseline"),
    )
    val = multi_service.dispatch(payload(prediction_revision=rev), base)
    assert (
        val["prediction_profile"] == "baseline"
        and val["prediction_fallback"] == expected
    )
    assert val["checkpoint_sha256"] == "base"
    text = "\n".join(
        serve._prediction_summary("nmr.forward.19F", val, "compound", True)
    )
    assert "备用模型" in text and "-121.255 ppm" in text and "Simply2D" not in text


def test_summary_uses_shifts_and_correct_atom_indices():
    val = dict(
        base(dict(nucleus="19F", smiles="FCCF")),
        multi_requested=True,
        model="Simply2D",
        prediction_profile="multi",
    )
    text = "\n".join(
        serve._prediction_summary("nmr.forward.19F", val, "compound", False)
    )
    assert (
        "[0, 3]" in text
        and "-121.255 ppm" in text
        and "-110.090 ppm" in text
        and "Solvent" not in text
    )
    assert multi_service.DOI in text and "CC BY 4.0" in text


def test_single_boron_keeps_previous(monkeypatch):
    def single(p):
        v = base(p)
        v["records"][0]["environments"].pop()
        return v

    monkeypatch.setattr(
        precision,
        "dispatch",
        lambda task, p, handler: {
            "prediction_profile": p["prediction_profile"],
            "prediction_revision": p["prediction_revision"],
        },
    )
    val = multi_service.dispatch(payload(nucleus="11B", smiles="OB(O)O"), single)
    assert val == {
        "prediction_profile": "precision",
        "prediction_revision": precision.REVISION,
    }
