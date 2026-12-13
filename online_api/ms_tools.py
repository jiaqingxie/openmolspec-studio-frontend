"""Public, bounded MS/MS jobs. All model loading stays in the serial MS worker."""
from functools import lru_cache
import importlib.util
import json
import math
from pathlib import Path
import os
import re

PREDICT = "ms.forward.mechfragms"
GENERATE = "ms.generation.casmi"
SEARCH = {"ms.retrieval.iceberg", "ms.retrieval.glacier"}
PRIVATE = {PREDICT, GENERATE}
TASKS = PRIVATE | SEARCH
DELTA = {"[M+H]+": 1.00727647, "[M-H]-": -1.00727647,
         "[M+Na]+": 22.989218, "[M+NH4]+": 18.033823}
CONDITIONS = ["adduct", "collision_energy", "instrument"]
QUERY = ["peaks", "precursor_mz", "formula", "top_k", "tolerance_ppm"]
FIELDS = {PREDICT: ["smiles"] + CONDITIONS,
          GENERATE: QUERY + ["adduct", "collision_energy"],
          **{t: QUERY + CONDITIONS + ["candidates", "mass_tolerance_da"] for t in SEARCH}}
TITLES = {PREDICT: "MechFragMS · SMILES → MS/MS",
          GENERATE: "CASMI · MS/MS → de novo structures",
          **{t: t.split(".")[-1].upper() + " · MS/MS candidate search" for t in SEARCH}}
CATALOG = [dict(task=t, title=TITLES[t], modalities=["MS/MS"], domain="experimental",
                inputs=FIELDS[t]) for t in sorted(TASKS)]


def revision(task):
    # Separate built-in and custom model/index revisions in the shared cache.
    paths = [__file__, os.getenv("MINDSPEC_MS_PLUGIN" if task in PRIVATE else "MINDSPEC_MS_INDEX")]
    return str([Path(p).stat().st_mtime_ns for p in paths if p and Path(p).is_file()])


class InputError(ValueError):
    """Messages safe to display to callers."""


def number(x, lo, hi, label):
    if type(x) not in (int, float) or not lo <= x <= hi:
        raise InputError(f"{label} must be between {lo} and {hi}")
    return float(x)


def structure(s):
    if not isinstance(s, str) or not 1 <= len(s) <= 256 or re.search(r"[.\s|*>]", s):
        raise InputError("Supply one connected SMILES per structure (max 256 characters)")
    return s


def validate(task, raw):
    if not isinstance(task, str) or task not in TASKS or not isinstance(raw, dict) or raw.keys() - set(FIELDS[task]):
        raise InputError("Unsupported MS task or input field")
    p = dict(raw)
    if not isinstance(p.setdefault("adduct", "[M+H]+"), str) or p["adduct"] not in DELTA:
        raise InputError("Use [M+H]+, [M+Na]+, [M+NH4]+ or [M-H]-")
    if task != GENERATE and p.setdefault("instrument", "Orbitrap") not in ("Orbitrap", "QTOF"):
        raise InputError("Use Orbitrap or QTOF")
    p["collision_energy"] = number(p.get("collision_energy", 30), 5, 120, "collision_energy")
    if task == PREDICT:
        structure(p.get("smiles"))
        return p
    peaks = p.get("peaks")
    if not isinstance(peaks, list) or not 1 <= len(peaks) <= 512:
        raise InputError("Supply up to 512 [m/z, intensity] pairs")
    for peak in peaks:
        if not isinstance(peak, list) or len(peak) != 2:
            raise InputError("Expected [m/z, intensity] pairs")
        number(peak[0], 0.001, 1500, "m/z")
        number(peak[1], 0, 1e15, "intensity")
    if not any(i for _, i in peaks):
        raise InputError("Spectrum has no positive peaks")
    if task == GENERATE and sum(10 < m < 1499 and i > 0 for m, i in peaks) < 2:
        raise InputError("CASMI requires two positive peaks between 10 and 1499 m/z")
    if type(p.setdefault("top_k", 5)) is not int or not 1 <= p["top_k"] <= 10:
        raise InputError("top_k must be an integer from 1 to 10")
    if "formula" in p and (not isinstance(p["formula"], str) or not re.fullmatch(r"[A-Za-z0-9]{1,80}", p["formula"])):
        raise InputError("Invalid molecular formula")
    p["tolerance_ppm"] = number(p.get("tolerance_ppm", 10), 0.1, 100, "tolerance_ppm")
    if task in SEARCH:
        p["mass_tolerance_da"] = number(p.get("mass_tolerance_da", 0.02), 0.0001, 0.5, "mass_tolerance_da")
        if "candidates" in p:
            c = p["candidates"]
            if not isinstance(c, list) or not 1 <= len(c) <= 32:
                raise InputError("Provide 1–32 candidate SMILES")
            for s in c:
                structure(s)
    if "precursor_mz" in p or "candidates" not in p:
        p["precursor_mz"] = number(p.get("precursor_mz"), 51, 1500, "precursor_mz")
    return p


def submission(body):
    if not isinstance(body, dict) or set(body) != {"task", "inputs"}:
        raise InputError("Supply task and inputs")
    return dict(kind="tool", task=body["task"], inputs=validate(body["task"], body["inputs"]))


def cosine(a, b, tol):
    """Greedy one-to-one peak matches in descending dot product order."""
    a = [(x, i) for x, i in a if i > 0]
    b = [(x, i) for x, i in b if i > 0]
    norm = math.sqrt(sum(i*i for _, i in a) * sum(j*j for _, j in b))
    pairs = [(i*j, -abs(x-y), u, v) for u, (x, i) in enumerate(a)
             for v, (y, j) in enumerate(b) if abs(x-y) <= tol + 1e-10]
    left, right, dot = set(), set(), 0.
    for product, _, u, v in sorted(pairs, reverse=True):
        if u not in left and v not in right:
            dot += product
            left.add(u)
            right.add(v)
    return min(dot / norm, 1.) if norm else 0., len(left)


@lru_cache(maxsize=1)
def engine():
    spec = importlib.util.spec_from_file_location("_ms_provider", os.environ["MINDSPEC_MS_PLUGIN"])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def describe(s):
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors as rd
    mol = Chem.MolFromSmiles(s)
    if not mol or not 1 <= mol.GetNumHeavyAtoms() <= 100 or Chem.GetFormalCharge(mol):
        raise InputError("Use a valid neutral molecule with 1–100 heavy atoms")
    return Chem.MolToSmiles(mol), rd.CalcMolFormula(mol), rd.CalcExactMolWt(mol)


@lru_cache(maxsize=1)
def library():
    path = Path(os.getenv("MINDSPEC_MS_INDEX", ""))
    if path.is_file():
        return json.loads(path.read_text())
    from online_api.v7_tasks import _galleries
    _, meta = _galleries()
    rows = []
    for raw in meta["ms_fp_smiles"]:
        try:
            s, formula, mass = describe(raw)
        except InputError:
            continue
        rows.append((mass, s, formula))
    return rows


def search_pool(p, mass):
    if "candidates" in p:
        return p["candidates"], "provided"
    rows = sorted((abs(mass - m), s) for m, s, f in library()
                  if abs(mass - m) <= mass*p["tolerance_ppm"]/1e6
                  and (not p.get("formula") or f == p["formula"]))
    return [s for _, s in rows], "MassSpecGym"


def run(task, p, payload, forward):
    delta = DELTA[p["adduct"]]
    cond = {k: p[k] for k in CONDITIONS if k in p}
    out = dict(task=task, **cond)
    if task == PREDICT:
        s, formula, mass = describe(p["smiles"])
        if mass + delta > 1500:
            raise InputError("Precursor exceeds 1500 m/z")
        peaks = [[float(x), float(y)] for x, y in engine().predict(p)
                 if 0 < x <= 1500 and 0 < y <= 1]
        if not peaks:
            raise InputError("No fragments predicted under these conditions")
        return dict(out, model="MechFragMS", smiles=s, formula=formula,
                    precursor_mz=round(mass+delta, 6), predicted_peaks=peaks)
    mass = p["precursor_mz"] - delta if "precursor_mz" in p else None
    if mass is not None:
        out.update(precursor_mz=p["precursor_mz"], tolerance_ppm=p["tolerance_ppm"])
    rows, seen = [], set()
    if task == GENERATE:
        out.update(model="CASMI", source="de novo", score_type="fingerprint ranking")
        pool = engine().generate(p)
    else:
        model = task.rsplit(".", 1)[1]
        smiles, source = search_pool(p, mass)
        out.update(model=model.upper(), source=source, pool_size=len(smiles),
                   score_type="cosine", mass_tolerance_da=p["mass_tolerance_da"])
        pool = [(s, None) for s in smiles]
    failed = 0
    for raw, score in pool:
        try:
            s, formula, mw = describe(raw)
        except InputError:
            if out["source"] == "provided":
                raise
            continue
        if s in seen or p.get("formula", formula) != formula:
            continue
        seen.add(s)
        row = dict(smiles=s, formula=formula, exact_mass=round(mw, 6))
        if mass is not None:
            ppm = (mw - mass) / mass * 1e6
            if abs(ppm) > p["tolerance_ppm"]:
                continue
            row["mass_error_ppm"] = round(ppm, 3)
        if task in SEARCH:
            if len(rows) + failed >= 32:
                break
            try:
                res = forward(dict(source=payload["source"], weights=payload["weights"],
                                   model=model, smiles=s, threads=2, device="cpu", **cond))
                score, row["matched_peaks"] = cosine(p["peaks"], res["predicted_peaks"], p["mass_tolerance_da"])
            except Exception:
                failed += 1
                continue
        if math.isfinite(score):
            rows.append(dict(row, score=round(float(score), 7)))
    if failed and not rows:
        raise InputError("No candidate could be scored. Check structures and instrument conditions.")
    rows.sort(key=lambda r: (-r["score"], r["smiles"]))
    ranked = [dict(row, rank=i+1) for i, row in enumerate(rows[:p["top_k"]])]
    key = "candidates" if task == GENERATE else "top_k"
    return dict(out, scored_count=len(rows), failed_count=failed, **{key: ranked})


def execute(payload, forward):
    task = payload["task"]
    p = validate(task, payload["inputs"])
    try:
        return run(task, p, payload, forward)
    except InputError:
        raise
    except Exception:
        raise InputError("MS inference unavailable for these inputs. Check the conditions or try again later.") from None
