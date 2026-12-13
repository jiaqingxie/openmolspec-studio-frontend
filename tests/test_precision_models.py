"""Server-side activation, fallback, cache isolation, and prediction interface."""

import asyncio
from collections import OrderedDict
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from online_api import precision, serve

RT = "chromatography.hplc_rt"
PROFILE = dict(prediction_profile="precision", prediction_revision=precision.REVISION)


def test_worker_profile_only_selected_by_service(monkeypatch):
    baseline = Mock(return_value={"task": RT})
    payload = dict(task=RT, inputs=dict(smiles="CCO", **PROFILE))
    monkeypatch.setattr(precision, "enhanced", Mock(side_effect=AssertionError))
    assert precision.dispatch(RT, payload, baseline) == {"task": RT}
    precision.enhanced.assert_not_called()
    assert precision.dispatch("unknown", dict(payload, **PROFILE), baseline) == {
        "task": RT
    }


def test_mismatch_falls_back_without_masking_input_errors(monkeypatch):
    baseline = Mock(return_value={"task": RT})
    payload = dict(task=RT, inputs={"smiles": "CCO"}, **PROFILE)
    payload["prediction_revision"] = "wrong"
    result = precision.dispatch(RT, payload, baseline)
    assert result["prediction_profile"] == "baseline" and result["prediction_fallback"]
    assert baseline.call_args.args[0] == dict(task=RT, inputs={"smiles": "CCO"})
    monkeypatch.setattr(precision, "enhanced", Mock(side_effect=FileNotFoundError))
    payload.update(PROFILE)
    assert (
        precision.dispatch(RT, payload, baseline)["prediction_fallback"]
        == "FileNotFoundError"
    )
    baseline.side_effect = ValueError("Invalid SMILES")
    with pytest.raises(ValueError, match="Invalid SMILES"):
        precision.dispatch(RT, payload, baseline)


def test_cache_separates_revisions_and_never_stores_fallback():
    service = object.__new__(serve.Service)
    service.args = SimpleNamespace(solution_python="python")
    service._result_cache = OrderedDict()
    service._profile_options = {}
    service.lock = Lock()
    service.event = Mock()
    service.local_worker = Mock(
        side_effect=[
            {"model": "old"},
            {"model": "fallback", "prediction_fallback": "RuntimeError"},
            dict(model="new", **PROFILE),
            dict(
                model="next", prediction_revision="next", prediction_profile="precision"
            ),
        ]
    )

    def get():
        return asyncio.run(
            service.tool(None, "test", {"task": RT, "inputs": {"smiles": "CCO"}})
        )["model"]

    assert get() == get() == "old"
    service._profile_options[RT] = PROFILE.copy()
    assert get() == "fallback"
    assert get() == get() == "new"
    service._profile_options[RT]["prediction_revision"] = "next"
    assert get() == "next"
    assert service.local_worker.call_count == 4
    assert len(service._result_cache) == 3


def test_checksum(tmp_path):
    f = tmp_path / "tree"
    f.write_text("changed")
    with pytest.raises(ValueError, match="checksum"):
        precision.check(f, "invalid")


@pytest.mark.parametrize("task", list(precision.TASKS))
def test_installed_precision_result(task):
    pytest.importorskip("rdkit")
    if not (precision.ARTIFACTS / "candidates_sha256.json").is_file():
        pytest.skip("Optional model files")
    if task == "nmr.forward.13C":
        pytest.skip("Covered separately by check_precision_carbon.py")
    if task == "nmr.hsqc.transpeaknet":
        import json
        import os
        import subprocess

        root = precision.HERE.parent
        python = root.parents[1] / "openmolspec-studio-portable/.venv/bin/python"
        if not python.exists():
            pytest.skip("Separate TransPeakNet Python environment")
        inputs = dict(
            source=str(root / ".runtime/transpeaknet-source"),
            smiles="CCO",
            solvent="CDCl3",
            hsqc_peaks=[[58, 3.65], [18, 1.2], [175, 8.4]],
            **PROFILE,
        )
        raw = subprocess.run(
            [str(python), "-m", "online_api.warm_worker"],
            input=json.dumps(dict(module="online_api.transpeaknet", inputs=inputs))
            + "\n",
            text=True,
            capture_output=True,
            cwd=root,
            timeout=240,
            check=True,
            env={**os.environ, "PYTHONPATH": "src:."},
        )
        packet = json.loads(
            next(
                line.split(":", 1)[1]
                for line in raw.stdout.splitlines()
                if line.startswith("OMS_WARM_V1:")
            )
        )
        assert packet["ok"], packet
        result = packet["result"]
        assert (
            result["prediction_profile"] == "precision"
            and result["prediction_revision"] == precision.REVISION
        )
        assert result["unmatched_peak_indices"] == [2]
        assert len(result["hsqc_assignments"]) == 2
        for row in result["hsqc_assignments"]:
            assert any(
                p["carbon_atom_index"] == row["carbon_atom_index"]
                and p["ppm"] == row["predicted_ppm"]
                for p in result["hsqc_predicted"]
            )
        return
    if task == "nmr.forward.1H":
        from online_api.warm_worker import _run_peak_spectrum

        root = precision.HERE.parents[1] / "runs/peak-models-selected/1H"
        req = dict(
            model_dir=str(root), nucleus="1H", smiles="CCO", solvent="CDCl3", **PROFILE
        )
        base = _run_peak_spectrum(req)
        result = precision.dispatch(task, req, _run_peak_spectrum)
        assert result["prediction_profile"] == "precision"
        row = result["records"][0]
        assert row.keys() >= base["records"][0].keys()
        assert sum(row["integrals"]) == row["total_protons"] == 6
        assert sorted(i for group in row["atom_indices"] for i in group) == [0, 1, 2]
        assert [p["shift_ppm"] for p in row["peaks"]] == row["prediction_ppm"]
        assert [p["atom_indices"] for p in row["peaks"]] == row["atom_indices"]
        return
    if task.startswith("nmr.forward.") and task.split(".")[
        -1
    ] in precision.MANIFEST.get("solution", {}):
        from online_api.warm_worker import _run_solution_shift

        nucleus = task.split(".")[-1]
        root = precision.HERE.parents[1] / "runs/solution-shifts-selected" / nucleus
        req = dict(
            model_dir=str(root),
            nucleus=nucleus,
            solvent="CDCl3",
            smiles={
                "11B": "OB(O)c1ccccc1",
                "19F": "FC(F)(F)c1ccccc1",
                "29Si": "C[Si](C)(C)C",
                "31P": "OP(=O)(O)O",
            }[nucleus],
            **PROFILE,
        )
        result = precision.dispatch(task, req, _run_solution_shift)
        assert result["prediction_profile"] == "precision"
        row = result["records"][0]
        assert row["prediction_ppm"] == [
            row["environments"][0]["prediction_ppm"]
        ] * len(row["atom_indices"])
        return
    from online_api.warm_worker import _run_v7_task

    row = {"smiles": "CCOc1ccc(C(=O)C)cc1"}
    req = dict(task=task, inputs=row, **PROFILE)
    base = _run_v7_task(req)
    result = precision.dispatch(task, req, _run_v7_task)
    assert (
        result["prediction_profile"] == "precision"
        and result["prediction_revision"] == precision.REVISION
    )
    assert result.keys() >= base.keys()
    assert result["smiles"] == base["smiles"] and result["task"] == task
    if task == "uvvis.forward":
        assert result["experimental_lambda_max_ev"] == round(
            1239.84 / result["experimental_lambda_max_nm"], 3
        )
    if task == RT:
        assert result["column"] == result["mobile_phase"] == "unspecified"
        assert 0 <= result["retention_time_min"] <= 67
    if task == "nmr.forward.jcoupling":
        values = list(result["j_quantiles_hz"].values())
        assert values == sorted(values) and len(values) == 5
    if task == "ms.eims.forward":
        assert result["peaks"][0]["mz"] == result["base_peak_mz"]
    if task == "vibrational.exp_ir.forward":
        assert [r["wavenumber_cm1"] for r in result["major_bands"]] == result[
            "peaks_cm1"
        ]

    if task in ("vibrational.dipole", "vibrational.polarizability"):
        assert result["reference_dataset"] == "Raman-ChEMBL"
    if task == "nmr.hmbc.forward":
        assert result["num_correlations"] == base["num_correlations"]
        for a, b in zip(result["peaks"], base["peaks"]):
            assert all(a[k] == b[k] for k in ("h_atom_idx", "c_atom_idx", "j_bonds"))


@pytest.mark.parametrize(
    ("smiles", "expected"),
    [
        ("CCO", "qm9s"),
        ("CC(=O)Oc1ccccc1C(=O)O", "chembl"),
        ("C[NH3+]", None),
        ("CCO.O", None),
        ("ClCCl", None),
        ("C", None),
        ("CC[CH2]", None),
    ],
)
def test_quantum_domain(smiles, expected):
    pytest.importorskip("rdkit")
    from online_api.quantum_ensemble import domain

    assert domain(smiles) == expected


def test_quantum_worker():
    pytest.importorskip("rdkit")
    if not (precision.HERE.parent / ".runtime/precision/quantum").exists():
        pytest.skip("Optional model files")
    from online_api.warm_worker import _run_v7_task

    def predict(task, smiles):
        return precision.dispatch(
            task, dict(task=task, inputs=dict(smiles=smiles), **PROFILE), _run_v7_task
        )

    for task in ("vibrational.dipole", "vibrational.polarizability"):
        assert predict(task, "CCO")["reference_dataset"] == "QM9S"
        assert (
            predict(task, "CC[O-]")["prediction_fallback"] == "outside_quantum_domain"
        )
    small = predict("uvvis.forward", "CCO")
    assert small["tddft_main_bands"] and small["tddft_profile"] == "precision"
    outside = predict("uvvis.forward", "CC(=O)Oc1ccccc1C(=O)O")
    assert (
        outside["tddft_profile"] == "baseline"
        and outside["prediction_profile"] == "precision"
    )
    assert (
        outside["tddft_main_bands"]
        == _run_v7_task(
            dict(task="uvvis.forward", inputs={"smiles": outside["smiles"]})
        )["tddft_main_bands"]
    )


@pytest.mark.parametrize(
    "prompt",
    [
        "预测乙醇的氢谱，按 NMRGym 输出未指认峰表",
        "Predict unassigned 1H NMR of ethanol in NMRGym format",
    ],
)
def test_unassigned_is_not_an_assignment_request(prompt, monkeypatch):
    from scripts.harness_triples import INTENTS

    svc = object.__new__(serve.Service)
    svc.enabled_tasks = set(INTENTS)
    svc.event = Mock()
    monkeypatch.setattr(serve, "_resolve_name_pubchem", lambda name: None)
    assert svc._analyze_harness_input("test", prompt, True)["steps"] == [
        ("nmr.forward.1H", dict(smiles="CCO"))
    ]


def test_unassigned_proton_supplement():
    import json

    from online_api.warm_worker import _run_peak_spectrum

    pytest.importorskip("rdkit")
    if not (precision.HERE.parent / ".runtime/precision/proton/ensemble.json").exists():
        pytest.skip("Optional specialist")
    task = "nmr.forward.1H"
    root = precision.HERE.parents[1] / "runs/peak-models-selected/1H"
    req = dict(
        model_dir=str(root), nucleus="1H", smiles="CC(=O)Oc1ccccc1C(=O)O", **PROFILE
    )
    base = precision.dispatch(task, req, _run_peak_spectrum)
    extra = precision.dispatch(task, dict(req, proton_list=True), _run_peak_spectrum)
    assert extra["records"] == base["records"] and "nmrgym" not in base
    special = extra["nmrgym"]
    assert special["prediction_ppm"] and special["prediction_ppm"] == sorted(
        special["prediction_ppm"]
    )
    assert special["checkpoint_sha256"] == precision.MANIFEST.get(
        "proton_sites", precision.MANIFEST["proton_list"]
    )
    text = serve.model_tool_message(dict(task=task, completed=True, result=extra))
    assert json.loads(text)["result"]["prediction_ppm"] == special["prediction_ppm"]
    assert "integrals" not in text
    assert "NMRGym" in serve._prediction_summary(task, extra, "aspirin", False)[0]
    fixed = precision.dispatch(
        task, dict(req, proton_list=True, solvent="CDCl3"), _run_peak_spectrum
    )
    assert "nmrgym" not in fixed and fixed["prediction_profile"] == "precision"


def test_unassigned_list_rendering():
    values = dict(
        **PROFILE, records=[{}], nmrgym={"prediction_ppm": [1.2345, 1.2345, 5.123]}
    )
    outcome = dict(task="nmr.forward.1H", status="completed", inputs={"smiles": "CCO"})
    for zh in [True, False]:
        text = serve._summarize_completed_steps([outcome], [values], zh)
        assert text.count("1.234") == 2 and "5.123 ppm" in text
        assert (
            "NMRGym" in text
            and "integral" not in text
            and "原子" not in text
            and "Hz" not in text
        )
