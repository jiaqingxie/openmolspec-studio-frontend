"""Persistent warm worker daemon for low-latency MindSpec model inference.

Reads one JSON request per line on stdin:
  {"module": "online_api.peak_spectrum" | "online_api.phosphorus" | "online_api.transpeaknet" | "online_api.geometry", "inputs": {...}}
Writes one framed JSON response per line on stdout:
  OMS_WARM_V1:{"ok": true, "result": ...}
Loaded models are cached in memory across requests, eliminating Python/torch/RDKit cold starts.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import traceback

_PEAK_CACHE = {}
_SOLUTION_CACHE = {}
_TPN_CACHE = {}
_GEO_CACHE = {}


def _run_peak_spectrum(payload):
    from openmolspec.assigned_shifts import (
        AssignedShiftPredictor,
        PeakSpectrumPredictor,
        _annotate_nmr_integrals,
        merge_peaks,
    )
    from openmolspec_bench.data import sha256

    directory = str(Path(payload["model_dir"]).resolve())
    nucleus = payload["nucleus"]
    if directory not in _PEAK_CACHE:
        cfg = json.loads((Path(directory) / "model.json").read_text())
        if cfg.get("nucleus") != nucleus:
            raise ValueError("Configured checkpoint nucleus differs from the requested nucleus")
        if cfg.get("engine") == "peak_spectrum" or "peak_learning_weight" in cfg:
            pred = PeakSpectrumPredictor(directory)
            mode = "peak_spectrum"
        else:
            pred = AssignedShiftPredictor(directory)
            mode = "assigned_shifts"
        digest = (
            cfg.get("gnn_sha256")
            or cfg.get("booster_sha256")
            or cfg.get("tree_sha256")
            or cfg.get("assigned_sha256")
            or sha256(Path(directory) / "model.json")
        )
        _PEAK_CACHE[directory] = (pred, mode, digest)
    predictor, mode, digest = _PEAK_CACHE[directory]
    if mode == "peak_spectrum":
        record = predictor.predict(payload["smiles"], payload.get("solvent"))
    else:
        sites = predictor.predict(payload["smiles"])
        gap = 0.03 if nucleus == "1H" else 0.25
        peaks = merge_peaks(sites, gap)
        sites, peaks, total_protons = _annotate_nmr_integrals(payload["smiles"], nucleus, sites, peaks)
        record = {
            "smiles": payload["smiles"],
            "nucleus": nucleus,
            "unit": "ppm",
            "atom_index_basis": "zero-based heavy-atom site indices in input SMILES",
            "sites": sites,
            "peaks": peaks,
            "prediction_ppm": [p["shift_ppm"] for p in peaks],
        }
        if total_protons is not None:
            record["total_protons"] = total_protons
            record["integrals"] = [p.get("integral", 1) for p in peaks]
    if not record.get("peaks"):
        raise ValueError("This molecule has no site of the requested nucleus")
    record["atom_indices"] = [p["atom_indices"] for p in record["peaks"]]
    return dict(
        task="nmr.forward." + nucleus,
        model=mode,
        records=[record],
        checkpoint_sha256=digest,
        unit="ppm",
    )


def _run_solution_shift(payload):
    from openmolspec.solution_shifts import SolutionShiftPredictor
    from openmolspec_bench.data import sha256

    directory = str(Path(payload["model_dir"]).resolve())
    nucleus = payload.get("nucleus", "31P")
    if directory not in _SOLUTION_CACHE:
        cfg = json.loads((Path(directory) / "model.json").read_text())
        if cfg.get("nucleus") != nucleus:
            raise ValueError("Configured checkpoint nucleus differs from the requested nucleus")
        pred = SolutionShiftPredictor(directory)
        digest = cfg.get("gnn_sha256") or cfg.get("booster_sha256") or sha256(Path(directory) / "model.json")
        _SOLUTION_CACHE[directory] = (pred, cfg.get("engine", "lightgbm"), digest)
    predictor, engine, digest = _SOLUTION_CACHE[directory]
    record = predictor.predict(payload["smiles"], payload.get("solvent"))
    return dict(
        task="nmr.forward." + nucleus,
        model=engine,
        records=[record],
        checkpoint_sha256=digest,
        unit="ppm",
    )


def _run_transpeaknet(payload):
    import numpy as np
    from rdkit import Chem
    import torch
    from openmolspec_bench.data import sha256
    from openmolspec_bench.transpeaknet import (
        CHECKPOINT_SHA256, SOLVENT_CLASS, assign_peaks, calibrated_prediction,
        default_calibration, load_model, peak_list, predict_sites,
    )

    source = str(Path(payload["source"]).resolve())
    smiles = payload.get("smiles", "")
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None or len(Chem.GetMolFrags(molecule)) != 1:
        raise ValueError("Supply the SMILES of one valid connected molecule")
    molecule = Chem.AddHs(molecule)
    if molecule.GetNumAtoms() > 180:
        raise ValueError("The public HSQC tool supports up to 180 atoms including hydrogen")
    if not any(
        atom.GetAtomicNum() == 6 and any(h.GetAtomicNum() == 1 for h in atom.GetNeighbors())
        for atom in molecule.GetAtoms()
    ):
        raise ValueError("This structure has no protonated carbon for an HSQC match")
    solvent = payload.get("solvent")
    if solvent not in SOLVENT_CLASS:
        raise ValueError("Choose one of the supported solvent classes")

    device = payload.get("device", "cpu")
    cache_key = (source, device)
    if cache_key not in _TPN_CACHE:
        torch.set_num_threads(2)
        model = load_model(source, device=device)
        cal_path = default_calibration()
        cal_data = json.loads(cal_path.read_text())
        cal_sha = sha256(cal_path)
        _TPN_CACHE[cache_key] = (model, cal_data, cal_sha)
    model, cal_data, calibration_sha = _TPN_CACHE[cache_key]
    prediction = predict_sites(model, molecule, solvent)
    prediction = calibrated_prediction(prediction, molecule, solvent, cal_data)
    expected, atom_ids = peak_list(molecule, *prediction)
    measured = np.empty((0, 2))
    matches, unmatched = [], []
    if "hsqc_peaks" in payload and payload["hsqc_peaks"]:
        measured = np.asarray(payload["hsqc_peaks"], dtype=float)
        if measured.ndim != 2 or measured.shape[1] != 2 or not 1 <= len(measured) <= 256 or not np.isfinite(measured).all():
            raise ValueError("Supply 1–256 measured [13C ppm, 1H ppm] cross-peaks")
        matches, unmatched = assign_peaks(measured, expected, atom_ids)
    for index, atom in enumerate(molecule.GetAtoms()):
        atom.SetAtomMapNum(index + 1)
    return {
        "model": "TransPeakNet",
        "calibration_sha256": calibration_sha,
        "checkpoint_sha256": CHECKPOINT_SHA256,
        "solvent": solvent,
        "smiles": smiles,
        "mapped_smiles": Chem.MolToSmiles(molecule, canonical=False),
        "atom_index_basis": "RDKit AddHs on input SMILES, zero based. SMILES map labels are index + 1.",
        "matcher": "One-to-one minimum scaled H/C deviation with unmatched slots (8 ppm C, 0.65 ppm H).",
        "unit": ["13C ppm", "1H ppm"],
        "hsqc_measured": measured.tolist(),
        "hsqc_predicted": [{"carbon_atom_index": i, "ppm": pair.tolist()} for i, pair in zip(atom_ids, expected)],
        "hsqc_assignments": matches,
        "unmatched_peak_indices": unmatched,
    }


def _run_geometry(payload):
    from openmolspec_ui.config import discover_assets
    from openmolspec_ui.chemistry import molecule_from_smiles
    from openmolspec_ui.inference import OpenMolSpecService

    root = str(Path(payload["root"]).resolve())
    device = payload.get("device", "cpu")
    key = (root, device)
    if key not in _GEO_CACHE:
        _GEO_CACHE[key] = OpenMolSpecService(discover_assets(Path(root)), device=device)
    service = _GEO_CACHE[key]
    molecule = molecule_from_smiles(payload["smiles"])
    if molecule.atoms > 80:
        raise ValueError("The public geometry tool supports up to 80 atoms")
    convention = payload.get("reference_profile", "openspec")
    result = service.predict_spectra(molecule, reference_profile=convention, include_nmr=convention == "openspec")
    output = {k: result[k].tolist() for k in ["wavenumber", "ir", "raman", "nmr_h", "nmr_c"] if k in result}
    output["smiles"] = payload["smiles"]
    output["coordinate_method"] = molecule.source
    output["reference_profile"] = convention
    output["model"] = "MindSpec Equiformer-v3"
    output["unit"] = "cm-1"
    return output



def _run_rsi_verify(payload):
    from openmolspec.rsi import verify_closed_loop

    peak_root = Path(payload.get("peak_root") or (Path(__file__).resolve().parents[2] / "runs/peak-models-selected"))

    def _cached_pred(task_name, smi, solv=None):
        nucleus = "1H" if "1H" in task_name else "13C"
        model_dir = peak_root / nucleus
        if not (model_dir / "model.json").is_file():
            alt = Path(__file__).resolve().parents[2] / "runs/forward-tuning" / f"{nucleus}-assigned"
            if (alt / "model.json").is_file():
                model_dir = alt
        return _run_peak_spectrum({
            "model_dir": str(model_dir),
            "nucleus": nucleus,
            "smiles": smi,
            "solvent": solv,
        })

    result = verify_closed_loop(
        payload.get("smiles", ""),
        target_1h=payload.get("target_1h"),
        target_13c=payload.get("target_13c"),
        target_formula=payload.get("target_formula"),
        target_protons=payload.get("target_protons"),
        solvent=payload.get("solvent"),
        predictor=_cached_pred,
    )
    result["task"] = "nmr.verify.closed_loop"
    return result


HANDLERS = {
    "online_api.peak_spectrum": _run_peak_spectrum,
    "online_api.phosphorus": _run_solution_shift,
    "online_api.transpeaknet": _run_transpeaknet,
    "online_api.geometry": _run_geometry,
    "online_api.rsi_verify": _run_rsi_verify,
}


def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
            handler = HANDLERS.get(req["module"])
            if handler is None:
                raise ValueError(f"Unsupported warm worker module: {req['module']}")
            res = handler(req["inputs"])
            out = {"ok": True, "result": res}
        except Exception as exc:
            out = {"ok": False, "error": str(exc), "trace": traceback.format_exc()[-1000:]}
        sys.stdout.write("OMS_WARM_V1:" + json.dumps(out, allow_nan=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
