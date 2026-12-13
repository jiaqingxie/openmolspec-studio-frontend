"""Persistent warm worker daemon for low-latency MindSpec model inference.

Reads one JSON request per line on stdin:
  {"module": "online_api.peak_spectrum" | "online_api.phosphorus" | "online_api.transpeaknet" | "online_api.geometry", "inputs": {...}}
Writes one framed JSON response per line on stdout:
  OMS_WARM_V1:{"ok": true, "result": ...}
Loaded models are cached in memory across requests, eliminating Python/torch/RDKit cold starts.
"""
from __future__ import annotations

import ctypes
import gc
import json
from pathlib import Path
import sys
import traceback



def _diagnose_smiles(smiles: str) -> str:
    try:
        from rdkit import Chem
        s = (smiles or "").strip()
        if not s:
            return "Empty SMILES string."
        m_raw = Chem.MolFromSmiles(s, sanitize=False)
        if m_raw is None:
            return f"Invalid SMILES syntax (cannot parse ring/branch/atoms): {s!r}. Do NOT retry the same invalid SMILES; explain the syntax error to the user."
        try:
            Chem.SanitizeMol(m_raw)
        except Exception as se:
            return f"Invalid SMILES chemical valence/kekulization error ({se}): {s!r}. Do NOT retry the exact same invalid SMILES; clearly explain this valence error to the user and suggest a chemically valid structure for confirmation."
    except Exception:
        pass
    return f"Invalid SMILES: {smiles!r}"

def _trim_memory():
    gc.collect()
    try:
        ctypes.CDLL('libc.so.6').malloc_trim(0)
    except Exception:
        pass

_PEAK_CACHE = {}
_SOLUTION_CACHE = {}
_TPN_CACHE = {}
_GEO_CACHE = {}
_MS_CACHE = {}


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
    try:
        record = predictor.predict(payload["smiles"], payload.get("solvent"))
    except ValueError as exc:
        if str(exc).strip() == "missing_target":
            raise ValueError(f"This molecule contains no {nucleus} atom to predict.") from None
        raise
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
        _trim_memory()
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
    import torch
    from openmolspec_ui.config import discover_assets
    from openmolspec_ui.chemistry import molecule_from_smiles, molecule_from_xyz
    from openmolspec_ui.inference import OpenMolSpecService
    from online_api.coordinates import canonical_xyz, xyz_summary

    root = str(Path(payload["root"]).resolve())
    device = payload.get("device", "cpu")
    key = (root, device)
    first_load = key not in _GEO_CACHE
    if first_load:
        _GEO_CACHE[key] = OpenMolSpecService(discover_assets(Path(root)), device=device)
    service = _GEO_CACHE[key]
    if "xyz" in payload:
        if payload.get("smiles"):
            raise ValueError("Choose either XYZ coordinates or SMILES")
        xyz = canonical_xyz(payload["xyz"])
        molecule = molecule_from_xyz(xyz)
    else:
        molecule = molecule_from_smiles(payload["smiles"])
    if molecule.atoms > 80:
        raise ValueError("The public geometry tool supports up to 80 atoms")
    convention = payload.get("reference_profile", "openspec")
    # Equiformer samples auxiliary axes even in eval mode. Load the networks
    # before seeding so a cold start and a warm call use identical axes.
    if str(device) == "cpu":
        service._load_theoretical_models()
        if convention == "openspec":
            service._load_nmr()
        with torch.random.fork_rng(devices=[]):
            torch.random.default_generator.manual_seed(0)
            result = service.predict_spectra(molecule, reference_profile=convention, include_nmr=convention == "openspec")
    else:
        result = service.predict_spectra(molecule, reference_profile=convention, include_nmr=convention == "openspec")
    if first_load:
        _trim_memory()
    output = {k: result[k].tolist() for k in ["wavenumber", "ir", "raman", "nmr_h", "nmr_c"] if k in result}
    if "xyz" in payload:
        output.update(xyz_summary(xyz))
    else:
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


def _run_ms(payload):
    from types import SimpleNamespace
    import numpy as np
    import torch
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors
    from openmolspec_bench.data import sha256
    from openmolspec_bench.ms import (
        apply_released_profile,
        load_frozen_model,
        released_profile,
    )

    model_name = payload["model"]
    source = Path(payload["source"]).resolve()
    weights = Path(payload["weights"]).resolve()
    device = payload.get("device", "cpu")
    threads = int(payload.get("threads", 2))
    author_baseline = bool(payload.get("author_baseline", False))
    cache_key = (model_name, str(source), str(weights), device, author_baseline)
    if cache_key not in _MS_CACHE:
        if _MS_CACHE:
            _MS_CACHE.clear()
            _trim_memory()
        args = SimpleNamespace(
            model=model_name, source=source, weights=weights,
            device=device, threads=threads, author_baseline=author_baseline,
        )
        model, paths = load_frozen_model(args)
        metadata = [{"name": path.name, "sha256": sha256(path)} for path in paths]
        profile = released_profile(model_name, [item["sha256"] for item in metadata], author_baseline)
        _MS_CACHE[cache_key] = (model, metadata, profile)
        _trim_memory()
    model, metadata, profile = _MS_CACHE[cache_key]
    src_dir = str(source / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    import ms_pred.common as common

    smiles = payload["smiles"]
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None or not molecule.GetNumAtoms() or molecule.GetNumHeavyAtoms() > 100:
        raise ValueError("Require a valid molecule with at most 100 heavy atoms")
    instrument, adduct = payload["instrument"], payload["adduct"]
    if instrument not in common.instrument2onehot_pos:
        raise ValueError(f"Unsupported instrument {instrument!r}; choose from {sorted(common.instrument2onehot_pos)}")
    if adduct not in common.ion2mass:
        raise ValueError(f"Unsupported adduct {adduct!r}; choose from {sorted(common.ion2mass)}")
    ce = common.collision_energy_to_float(str(payload["collision_energy"]))
    if not np.isfinite(ce) or ce < 0:
        raise ValueError("A finite nonnegative collision energy is required")
    precursor = float(payload.get("precursor_mz") or (rdMolDescriptors.CalcExactMolWt(molecule) + common.ion2mass[adduct]))
    with torch.inference_mode():
        if model_name == "glacier":
            prediction = model.predict_mol(smiles, ce, adduct, device, instrument=instrument)["spec"]
        else:
            prediction = model.predict_mol(
                [smiles], [ce], [precursor], [adduct],
                threshold=0.0, device=device, max_nodes=100,
                instrument=[instrument], binned_out=False, canonical_root_smi=True,
            )["spec"][0]
    peaks = prediction.detach().cpu().numpy()
    if peaks.ndim != 2 or peaks.shape[1] != 2 or not np.isfinite(peaks).all():
        raise ValueError("Model produced invalid mass/intensity pairs")
    row = {"smiles": smiles, "adduct": adduct, "instrument": instrument,
           "collision_energy": float(ce), "precursor_mz": precursor}
    peaks, calibration = apply_released_profile(peaks, row, profile, molecule.GetNumHeavyAtoms())
    out = {
        "model": model_name,
        "threads": threads,
        "training_performed": False,
        "inference_mode": "direct_frozen_checkpoint",
        "smiles": Chem.MolToSmiles(molecule, isomericSmiles=True),
        "adduct": adduct,
        "instrument": instrument,
        "collision_energy": float(ce),
        "precursor_mz": precursor,
        "predicted_peaks": peaks.tolist(),
        "checkpoints": metadata,
        "calibration": calibration,
    }
    if payload.get("assumed_defaults"):
        out["assumed_defaults"] = payload["assumed_defaults"]
    return out


def _run_vib_gap(payload):
    from online_api.vibrational_inputs import check_spectra, spectral_channels

    task = payload["task"]
    check_spectra(task, payload, require_all=True)
    from importlib.resources import files
    import numpy as np
    from openmolspec.dataset import sha256
    from openmolspec_ui.config import discover_assets
    from openmolspec_ui.inference import OpenMolSpecService
    from openmolspec_ui.spectra import SpectralInput

    root = str(Path(payload["root"]).resolve())
    device = payload.get("device", "cpu")
    key = (root, device)
    if key not in _GEO_CACHE:
        _GEO_CACHE[key] = OpenMolSpecService(discover_assets(Path(root)), device=device)
    service = _GEO_CACHE[key]

    expected = spectral_channels(task)
    arrays = {}
    for ch in ("ir", "raman", "nmr_h", "nmr_c"):
        val = payload.get(ch)
        arrays[ch] = np.asarray(val, dtype=np.float32) if ch in expected else None

    spectral = SpectralInput(**arrays)
    result = service.predict_gap(spectral)
    dedicated = all(arrays[k] is None or not arrays[k].size for k in ("nmr_h", "nmr_c"))
    weight_paths = (
        [files("openmolspec").joinpath("assets", "gap_vibrational.npz")]
        if dedicated
        else [service.assets.gap_checkpoint]
    )
    result["checkpoints"] = [{"name": p.name, "sha256": sha256(p)} for p in weight_paths if p is not None]
    result.setdefault("inference_mode", "direct_frozen_checkpoint")
    result.update(task=task, training_performed=False, missing_modality_ablation=False)
    if payload.get("smiles"):
        result["smiles"] = payload["smiles"]
    if payload.get("spectrum_source"):
        result["spectrum_source"] = payload["spectrum_source"]
    return result


def _run_v7_task(payload):
    from online_api.v7_tasks import run_v7_task
    return run_v7_task(payload)


def _run_ms_tools(payload):
    from online_api.ms_tools import execute
    return execute(payload, _run_ms)


HANDLERS = {
    "online_api.ms_tools": _run_ms_tools,
    "online_api.peak_spectrum": _run_peak_spectrum,
    "online_api.phosphorus": _run_solution_shift,
    "online_api.transpeaknet": _run_transpeaknet,
    "online_api.geometry": _run_geometry,
    "online_api.vib_gap": _run_vib_gap,
    "online_api.ms": _run_ms,
    "online_api.rsi_verify": _run_rsi_verify,
    "online_api.v7_task": _run_v7_task,
}


def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        req = {}
        try:
            req = json.loads(raw)
            handler = HANDLERS.get(req["module"])
            if handler is None:
                raise ValueError(f"Unsupported warm worker module: {req['module']}")
            payload = req["inputs"]
            if req["module"] == "online_api.phosphorus" and payload.get("prediction_profile") == "multi":
                from online_api.multi_service import dispatch as dispatch_multi
                res = dispatch_multi(payload, handler)
            elif (req["module"] in ("online_api.v7_task", "online_api.peak_spectrum", "online_api.ms", "online_api.phosphorus", "online_api.transpeaknet")
                    and payload.get("prediction_profile") == "precision"):
                from online_api.precision import dispatch
                task = (payload.get("task") if req["module"] == "online_api.v7_task"
                        else "nmr.hsqc.transpeaknet" if req["module"] == "online_api.transpeaknet"
                        else "ms.forward." + payload["model"] if req["module"] == "online_api.ms"
                        else "nmr.forward." + payload["nucleus"])
                res = dispatch(task, payload, handler)
            else:
                res = handler(payload)
            encoded = json.dumps({"ok": True, "result": res}, allow_nan=False)
        except Exception as exc:
            err_msg = str(exc).strip() or f"{type(exc).__name__}: {repr(exc)}"
            if isinstance(req, dict) and any(k in err_msg for k in ("Invalid SMILES", "无法解析该 SMILES", "Require a valid molecule")):
                raw_s = (req.get("inputs") or {}).get("smiles") or ((req.get("inputs") or {}).get("inputs") or {}).get("smiles")
                if isinstance(raw_s, str) and raw_s.strip():
                    err_msg = _diagnose_smiles(raw_s)
            encoded = json.dumps({"ok": False, "error": err_msg, "trace": traceback.format_exc()[-1000:]})
        sys.stdout.write("OMS_WARM_V1:" + encoded + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
