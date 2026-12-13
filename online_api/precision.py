"""Server-controlled prediction profile. Only the worker imports scientific libraries."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARTIFACTS = HERE.parent / ".runtime/accuracy-20261213"
MANIFEST = json.loads((HERE / "precision_models.json").read_text())
REVISION = hashlib.sha256(
    b"".join(
        (HERE / file).read_bytes()
        for file in [
            "precision_models.json",
            "precision.py",
            "carbon_ensemble.py",
            "forward_ensemble.py",
            "ms_ensemble.py",
            "ir_peaks.py",
            "dense_ensemble.py",
            "ei_ensemble.py",
            "forward_features.py",
            "v7_tasks.py",
            "hmbc_ensemble.py",
            "hsqc_ensemble.py",
            "../openmolspec_bench/transpeaknet.py",
            "solution_ensemble.py",
            "hc_ensemble.py",
            "proton_ensemble.py",
            "proton_sites.py",
            "../src/openmolspec/nmrgym_proton.py",
            "../src/openmolspec/nmrgym_analogs.py",
            "hplc_features.py",
            "quantum_ensemble.py",
            "quantum_graph.py",
            "../src/openmolspec/assigned_shifts.py",
            "../src/openmolspec/phosphorus_gnn.py",
            "../src/openmolspec/solution_shifts.py",
            "../src/openmolspec/peak_learning.py",
        ]
    )
).hexdigest()[:16]
TASKS = {
    "nmr.forward.13C": "carbon",
    "chromatography.hplc_rt": "rt",
    "nmr.forward.jcoupling": "j",
    "uvvis.forward": "uv",
    "ms.eims.forward": "ei",
}
if "ir" in MANIFEST["dense"]:
    TASKS["vibrational.exp_ir.forward"] = "ir"
if "1H" in MANIFEST.get("hc", {}):
    TASKS["nmr.forward.1H"] = "proton"
if "quantum" in MANIFEST:
    TASKS.update(
        {"vibrational.dipole": "dipole", "vibrational.polarizability": "polarizability"}
    )
if "hmbc" in MANIFEST:
    TASKS["nmr.hmbc.forward"] = "hmbc"
if "hsqc" in MANIFEST:
    TASKS["nmr.hsqc.transpeaknet"] = "hsqc"
for nucleus in MANIFEST.get("solution", {}):
    TASKS["nmr.forward." + nucleus] = "solution"
NAMES = {
    "rt": "MindSpec HPLC · chemical and method features",
    "uv": "MindSpec UV-Vis · WanJuan + LightGBM",
    "j": "MindSpec J · LightGBM",
    "ei": "MindSpec EI · neural + fragment and neutral loss kernels",
    "ir": "MindSpec IR · experimental ensemble",
}


def check(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("Prediction artifact checksum mismatch")


@lru_cache(maxsize=8)
def candidate(task):
    if task == "carbon":
        check(ARTIFACTS / "inference-only/verified.json", MANIFEST["carbon_weights"])
        with contextlib.redirect_stdout(sys.stderr):
            from online_api.carbon_ensemble import engine

            return engine()
    index = ARTIFACTS / "candidates_sha256.json"
    check(index, MANIFEST["candidates"])
    hashes = json.loads(index.read_text())
    if task == "ei":
        from online_api.ei_ensemble import EICandidate
        from online_api.v7_tasks import CPU_CKPT_DIR

        check(CPU_CKPT_DIR / "mindspec_eims_fwd.pt", MANIFEST["ei_neural"])
        check(ARTIFACTS / "ei_model.npz", hashes["ei_model.npz"])
        return EICandidate(ARTIFACTS)
    from online_api.forward_ensemble import Candidate

    folder = ARTIFACTS / task
    check(folder / "model.json", hashes[task + "/model.json"])
    config = json.loads((folder / "model.json").read_text())
    if config["task"] != task:
        raise ValueError("Wrong prediction model")
    for group in config["trees"]:
        for name in group:
            check(folder / name, hashes[task + "/" + name])
    return Candidate(folder)


@lru_cache(maxsize=8)
def dense_model(task):
    if task not in MANIFEST["dense"]:
        return None
    from online_api.dense_ensemble import Ensemble

    spec = MANIFEST["dense"][task]
    folder = HERE.parent / ".runtime/precision" / spec["stage"] / task
    check(folder / "ensemble.json", spec["sha256"])
    config = json.loads((folder / "ensemble.json").read_text())
    if config["task"] != task:
        raise ValueError("Wrong neural model")
    for part in config["components"]:
        check(folder / part["file"], part["sha256"])
    return Ensemble(folder)


def verified_parts(folder, file, sha):
    check(folder / file, sha)
    spec = json.loads((folder / file).read_text())
    for c in spec["components"]:
        check(folder / c["file"], c["sha256"])
    return spec


@lru_cache(maxsize=2)
def hc_model(nucleus):
    from online_api.hc_ensemble import HCEnsemble

    folder = HERE.parent / ".runtime/precision/hc_graph"
    spec = verified_parts(folder, nucleus + ".json", MANIFEST["hc"][nucleus])
    return HCEnsemble(folder, spec["components"]), spec


@lru_cache(maxsize=3)
def quantum_model(dataset, task):
    from online_api.quantum_ensemble import Quantum

    name = dataset + "_" + task
    folder = HERE.parent / ".runtime/precision/quantum" / name
    spec = verified_parts(folder, "training.json", MANIFEST["quantum"][name])
    if spec["source"] != dataset or spec["task"] != task:
        raise ValueError("Wrong quantum prediction model")
    return Quantum(folder)


@lru_cache(maxsize=2)
def quantum_graph(dataset):
    from online_api.quantum_graph import GraphEnsemble

    folder = HERE.parent / ".runtime/precision/quantum" / (dataset + "_graph")
    spec = verified_parts(folder, "ensemble.json", MANIFEST["graphs"][dataset])
    if spec["source"] != dataset:
        raise ValueError("Wrong graph model")
    return GraphEnsemble(folder, spec["components"]), spec["weights"]


def quantum_result(key, result):
    import numpy as np

    from online_api import v7_tasks as web
    from online_api.forward_features import features
    from online_api.quantum_ensemble import domain, mix, profile_peaks

    smi = result["smiles"]
    dataset = domain(smi)
    if key == "uv" and dataset != "qm9s":
        return dict(
            result,
            tddft_profile="baseline",
            tddft_note="Outside the calibrated QM9S range. The original theoretical bands are extrapolations.",
        )
    if not dataset:
        return dict(
            result,
            prediction_profile="baseline",
            prediction_fallback="outside_quantum_domain",
            benchmark_note="Outside the validated model range. Treat this result as an extrapolation.",
        )
    task = "uv" if key == "uv" else "props"
    x = np.concatenate(features("j", dict(smiles=smi)))[None, :]
    values = quantum_model(dataset, task).predict(x)
    method = "neural ensemble"
    if dataset in MANIFEST.get("graphs", {}):
        graph, weights = quantum_graph(dataset)
        values = mix(task, values, graph.predict([smi], x[:, 2048:]), weights)
        method = "graph + fingerprint ensemble"
    if key == "uv":
        return dict(
            result,
            tddft_main_bands=profile_peaks(
                values[0], web._meta()["qm9s_uvvis_grid_ev"]
            ),
            tddft_profile="precision",
            tddft_model="QM9S " + method,
        )
    source = "QM9S" if dataset == "qm9s" else "Raman-ChEMBL"
    result.update(
        reference_dataset=source,
        model="MindSpec " + key + " · " + source + " " + method,
        benchmark_note="Estimated from "
        + source
        + " calculated molecular properties. Values depend on the reference method and geometry.",
    )
    if key == "dipole":
        result["dipole_moment_debye"] = round(float(values[0, 0]), 3)
    else:
        alpha = max(0.1, float(values[0, 1]))
        result.update(
            isotropic_polarizability_a3=round(alpha, 3),
            isotropic_polarizability_bohr3=round(alpha / 0.14818471, 2),
        )
    return result


@lru_cache(maxsize=4)
def solution_model(nuc):
    from online_api.solution_ensemble import SolutionEnsemble

    folder = HERE.parent / ".runtime/precision/solution" / nuc
    spec = verified_parts(folder, "ensemble.json", MANIFEST["solution"][nuc])
    return SolutionEnsemble(folder, spec), spec


@lru_cache(maxsize=1)
def hmbc_model():
    from online_api.hc_ensemble import HCEnsemble
    from online_api.v7_tasks import CPU_CKPT_DIR

    folder = HERE.parent / ".runtime/precision/hc_2d"
    spec = verified_parts(folder, "ensemble.json", MANIFEST["hmbc"])
    check(CPU_CKPT_DIR / "mindspec_2d_hmbc_cosy_gnn.pt", spec["base"])
    return HCEnsemble(folder, spec["components"]), spec["weight"]


@lru_cache(maxsize=1)
def proton_list_model():
    from online_api.proton_ensemble import ProtonEnsemble

    folder = HERE.parent / ".runtime/precision/proton"
    spec = verified_parts(folder, "ensemble.json", MANIFEST["proton_list"])
    check(folder / "reference/model.json", spec["base"])
    previous = ProtonEnsemble(folder, folder / "reference", spec)
    if "proton_sites" not in MANIFEST:
        return previous
    from online_api.proton_sites import SiteProtons

    sites = folder.parent / "sites"
    config = verified_parts(sites, "ensemble.json", MANIFEST["proton_sites"])
    if (
        config["previous"] != MANIFEST["proton_list"]
        or config["graph"] != MANIFEST["hc"]["1H"]
        or config["reference"] != spec["base"]
    ):
        raise ValueError("Proton site model and backbone do not match")
    return SiteProtons(sites, config, previous, hc_model("1H")[0])


def enhanced(key, payload, original):
    if key == "solution":
        base = original(payload)
        nuc = payload["nucleus"]
        model, spec = solution_model(nuc)
        if base["checkpoint_sha256"] != spec["baseline"]:
            raise ValueError("Solution model changed")
        result = model.revise(base)
        if not result.get("prediction_fallback"):
            result["checkpoint_sha256"] = MANIFEST["solution"][nuc]
        return result
    if key == "hsqc":
        from online_api.hsqc_ensemble import revise

        base = original(payload)
        if MANIFEST["hsqc"]["graph"] != MANIFEST["hmbc"]:
            raise ValueError("HSQC graph mismatch")
        net, _ = hmbc_model()
        return revise(base, net, MANIFEST["hsqc"])
    if key == "hmbc":
        from online_api.hmbc_ensemble import coordinates, revise

        base = original(payload)
        net, weight = hmbc_model()
        atom = (
            coordinates(payload["inputs"]["smiles"].strip(), net)
            if base["peaks"]
            else {}
        )
        return revise(base, atom, weight)

    if key in ("carbon", "proton"):
        nucleus = "13C" if key == "carbon" else "1H"
        base = (
            candidate(key).predict(payload["smiles"])
            if key == "carbon"
            else original(payload)
        )
        if nucleus not in MANIFEST.get("hc", {}):
            return base
        from online_api.hc_ensemble import revise

        net, spec = hc_model(nucleus)
        if key == "proton":
            check(Path(payload["model_dir"]) / "model.json", spec["baseline"])
        elif base["checkpoint_sha256"] != spec["baseline"]:
            raise ValueError("Carbon backbone changed")
        result = revise(base, net, spec, payload.get("solvent"))
        if (
            key == "proton"
            and payload.get("proton_list")
            and not payload.get("solvent")
        ):
            result["nmrgym"] = dict(
                prediction_ppm=proton_list_model().predict(payload["smiles"]),
                model="MindSpec 1H · NMRGym",
                checkpoint_sha256=MANIFEST.get("proton_sites", MANIFEST["proton_list"]),
                note="Unassigned 1H shifts in ppm, including repeated peaks. No integrations or atom IDs.",
            )
        return dict(result, checkpoint_sha256=MANIFEST["hc"][nucleus])
    if key == "ms":
        from online_api.ms_ensemble import combine

        glacier = original(payload)
        try:
            return combine(
                glacier, original(dict(payload, model="iceberg")), MANIFEST["ms"]
            )
        except Exception as error:
            return dict(
                glacier,
                prediction_profile="baseline",
                prediction_fallback=type(error).__name__,
            )
    row = dict(payload["inputs"])
    for field in ("column", "mobile_phase", "solvent"):
        row[field] = str(row.get(field) or "").strip()
    args = dict(row)
    if key == "rt":
        for field in ("column", "mobile_phase"):
            args[field] = row[field] or "unspecified"
    result = original(dict(payload, inputs=args))
    if key in ("dipole", "polarizability"):
        return quantum_result(key, result)
    dense = dense_model(key)
    if key == "ir":
        from online_api.ir_peaks import predict

        result.update(predict(row, dense))
    elif key == "ei":
        result.update(candidate(key).predict(row, base=result))
    else:
        result.update(candidate(key).predict(row, base=result, dense=dense))
    if key == "uv":
        result["experimental_lambda_max_ev"] = round(
            1239.84 / result["experimental_lambda_max_nm"], 3
        )
        result["benchmark_note"] = (
            "Experimental target is the longest reported wavelength. Theoretical bands are predicted separately."
        )
        result = quantum_result(key, result)
    if key == "rt" and (not row["column"] or not row["mobile_phase"]):
        result["condition_note"] = (
            "Missing chromatographic conditions are unknown. Actual retention time can vary widely."
        )
    if key == "j":
        result["benchmark_note"] = (
            "Five distribution quantiles of reported 1H couplings, without pair assignments."
        )
    result["model"] = NAMES[key]
    if dense is not None:
        if key == "rt" and dense.config["weight"] == 1:
            result["model"] = "MindSpec HPLC · neural ensemble"
        elif key != "ir":
            result["model"] += " + neural ensemble"
    return result


def dispatch(task, payload, original):
    key = "ms" if task == "ms.forward.glacier" else TASKS.get(task)
    if not key or payload.get("prediction_profile") != "precision":
        return original(payload)
    request = {
        k: v
        for k, v in payload.items()
        if k not in {"prediction_profile", "prediction_revision"}
    }
    try:
        if payload.get("prediction_revision") != REVISION:
            raise RuntimeError("Worker revision mismatch")
        result = enhanced(key, request, original)
    except Exception as exc:
        # Run the unchanged input validator again. Invalid molecules still fail.
        logging.warning("Precision fallback for %s (%s)", task, type(exc).__name__)
        baseline = original(request)
        return dict(
            baseline,
            prediction_profile="baseline",
            prediction_fallback=type(exc).__name__,
        )
    if result.get("prediction_fallback"):
        return result
    return dict(result, prediction_profile="precision", prediction_revision=REVISION)
