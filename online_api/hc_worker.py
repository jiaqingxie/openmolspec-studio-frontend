"""Only this worker imports the graph models. Preserve original atom indices and list-only predictions."""

import hashlib
import json
from online_api import warm_worker, precision
from online_api.hc_service import GAPS, ROUND_ONE, version
from online_api.multi_service import DOI


def validate(smiles, nuc):
    from online_api.hc_ensemble import sites

    mol, groups = sites(smiles, nuc)
    if mol.GetNumAtoms() > 128 or any(
        a.GetAtomicNum() <= 1 or a.GetNumRadicalElectrons() for a in mol.GetAtoms()
    ):
        raise ValueError("Outside H/C model scope")
    targets = {
        i for g in groups for i in g if mol.GetAtomWithIdx(i).GetAtomicNum() == 6
    }
    if not targets:
        raise ValueError("No carbon-bound site")
    return mol, groups, targets


def reconstruct(rec, raw, solvent):
    import numpy as np
    from openmolspec.assigned_shifts import merge_peaks, _annotate_nmr_integrals

    s, nuc = rec["smiles"], rec["nucleus"]
    mol, groups, targets = validate(s, nuc)
    if len(raw) != mol.GetNumAtoms() or not np.isfinite(raw).all():
        raise ValueError("Invalid output")
    expected = sorted(i for g in groups for i in g)
    pairs = [
        (i, site["shift_ppm"]) for site in rec["sites"] for i in site["atom_indices"]
    ]
    if sorted(i for i, _ in pairs) != expected:
        raise ValueError("Atom map mismatch")
    base = dict(pairs)
    bounds = (-5, 20) if nuc == "1H" else (-50, 350)
    if any(not bounds[0] <= raw[i] <= bounds[1] for i in targets):
        raise ValueError("Shift out of range")
    sites = []
    for g in groups:
        values = [raw[i] if i in targets else base[i] for i in g]
        sites.append(dict(atom_indices=g, shift_ppm=float(np.mean(values))))
    peaks = merge_peaks(sites, GAPS[nuc])
    sites, peaks, total = _annotate_nmr_integrals(s, nuc, sites, peaks)
    if sorted(i for p in peaks for i in p["atom_indices"]) != expected:
        raise ValueError("Peak indices changed")
    out = dict(
        rec,
        sites=sites,
        peaks=peaks,
        atom_indices=[p["atom_indices"] for p in peaks],
        prediction_ppm=[p["shift_ppm"] for p in peaks],
    )
    if solvent:
        out["solvent"] = solvent
    if total is not None:
        if total != rec["total_protons"]:
            raise ValueError("Proton count changed")
        out.update(
            total_protons=total,
            integrals=[p["integral"] for p in peaks],
            retained_sites=sorted(set(expected) - targets),
        )
    return out


def revise(base, req):
    from online_api import hc_simply as models

    n, s, solvent = req["nucleus"], req["smiles"], req.get("solvent")
    if (
        base["task"] != "nmr.forward." + n
        or base["unit"] != "ppm"
        or len(base["records"]) != 1
    ):
        raise ValueError("Wrong task")
    row = base["records"][0]
    if row["smiles"] != s or row["nucleus"] != n:
        raise ValueError("Mismatched result")
    validate(s, n)
    weight = ROUND_ONE[n]
    raw = models.predict(n, [(s, solvent)], weight)[0]
    out = reconstruct(row, raw, solvent)
    components = {"round2": models.FILES[n][2][1]}
    if weight:
        components["round1"] = models.FILES[n][1][1]
    if n == "1H":
        components["retained"] = base["checkpoint_sha256"]
    signature = hashlib.sha256(
        json.dumps([components, weight, GAPS[n]], sort_keys=True).encode()
    ).hexdigest()
    return dict(
        base,
        records=[out],
        hc_requested=True,
        prediction_profile="hc2",
        prediction_revision=version(),
        model="Simply2D · " + n + (" ensemble" if weight else ""),
        component_sha256=components,
        round1_fraction=weight,
        checkpoint_sha256=signature,
        base_checkpoint_sha256=base["checkpoint_sha256"],
        model_credit="Kratena, Gartlgruber, Fröschl & Gärtner (2026), Simply2D. CC BY 4.0. "
        + DOI
        + ". MindSpec CPU inference, symmetry averaging, round weighting and peak grouping. Non-carbon protons retain prior predictions.",
    )


def dispatch(payload, handler):
    nuc = payload["nucleus"]
    if nuc not in GAPS or payload.get("prediction_profile") != "hc2":
        raise ValueError("Invalid H/C profile")
    clean = {
        k: v
        for k, v in payload.items()
        if k not in ("prediction_profile", "prediction_revision")
    }
    base = handler(clean)

    def previous():
        return precision.dispatch(
            "nmr.forward." + nuc,
            dict(
                clean,
                prediction_profile="precision",
                prediction_revision=precision.REVISION,
            ),
            lambda _: base,
        )

    if nuc == "1H" and clean.get("proton_list") and not clean.get("solvent"):
        return previous()
    if payload.get("prediction_revision") != version():
        return dict(
            previous(),
            hc_requested=True,
            prediction_fallback="candidate_revision_mismatch",
        )
    source = previous() if nuc == "1H" else base
    if source.get("prediction_fallback"):
        return dict(source, hc_requested=True)
    try:
        return revise(source, clean)
    except (
        OSError,
        RuntimeError,
        ValueError,
        ImportError,
        KeyError,
        IndexError,
        TypeError,
    ) as exc:
        older = source if nuc == "1H" else previous()
        return dict(
            older,
            hc_requested=True,
            prediction_fallback="hc_" + type(exc).__name__,
            prior_fallback=older.get("prediction_fallback"),
        )


def peak(payload):
    original = warm_worker._run_peak_spectrum
    if payload.get("prediction_profile") == "hc2":
        return dispatch(payload, original)
    return original(payload)


def hsqc(payload):
    original = warm_worker._run_transpeaknet
    if payload.get("prediction_profile") == "hc2":
        from online_api.hc_geminal import dispatch as correct

        return correct(payload, original)
    return original(payload)


if __name__ == "__main__":
    warm_worker.HANDLERS["online_api.transpeaknet"] = hsqc
    warm_worker.HANDLERS["online_api.peak_spectrum"] = peak
    warm_worker.main()
