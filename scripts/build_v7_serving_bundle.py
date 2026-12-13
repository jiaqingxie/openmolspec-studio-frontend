#!/usr/bin/env python3
"""Build lightweight serving metadata, adapters, and pre-embedded retrieval galleries for MindSpec v1.1.0 MCP."""
import csv, glob, gzip, hashlib, json, math, os, pickle, re, shutil, sys, time
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
import lightgbm as lgb
import torch
import torch.nn as nn
import torch.nn.functional as F
from rdkit import Chem, DataStructs, RDLogger
from rdkit.Chem import AllChem, Descriptors, MACCSkeys, rdMolDescriptors

RDLogger.DisableLog("rdApp.*")
torch.set_num_threads(2)

BASE = Path("/mnt/shared-storage-user/xiejiaqing/OpenMolSpec/studio/.runtime/v7_expansion")
DATA_DIR = BASE / "datasets"
CKPT_DIR = BASE / "checkpoints"
SERVE_DIR = BASE / "serving"
SERVE_DIR.mkdir(parents=True, exist_ok=True)
SEED = 42

t_all = time.time()
meta = {"version": "1.1.0", "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

# ---------- Shared Featurizers (exact match to training scripts) ----------
def mol_fp_w1(smi: str, nbits=1024, radius=2):
    m = Chem.MolFromSmiles(smi)
    if m is None: return np.zeros(nbits + 16, dtype=np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, radius, nBits=nbits)
    arr = np.zeros((nbits,), dtype=np.float32)
    DataStructs.ConvertToNumpyArray(fp, arr)
    desc = np.array([
        Descriptors.MolWt(m) / 500.0, Descriptors.MolLogP(m) / 5.0,
        Descriptors.TPSA(m) / 150.0, Descriptors.NumHDonors(m) / 5.0,
        Descriptors.NumHAcceptors(m) / 10.0, Descriptors.NumRotatableBonds(m) / 10.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0,
        rdMolDescriptors.CalcFractionCSP3(m), m.GetNumHeavyAtoms() / 40.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 7) / 6.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 8) / 8.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 16) / 3.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 9) / 4.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 15) / 3.0,
        sum(1 for a in m.GetAtoms() if a.GetIsAromatic()) / max(1, m.GetNumHeavyAtoms()),
    ], dtype=np.float32)
    return np.concatenate([arr, desc])

def mol_fp_w2(smi: str, nbits=1024):
    m = Chem.MolFromSmiles(smi)
    if m is None: return np.zeros(nbits + 16, dtype=np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, 2, nBits=nbits)
    arr = np.zeros((nbits,), dtype=np.float32); DataStructs.ConvertToNumpyArray(fp, arr)
    desc = np.array([
        Descriptors.MolWt(m) / 500.0, Descriptors.MolLogP(m) / 5.0, Descriptors.TPSA(m) / 150.0,
        Descriptors.NumHDonors(m) / 5.0, Descriptors.NumHAcceptors(m) / 10.0, Descriptors.NumRotatableBonds(m) / 10.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0,
        rdMolDescriptors.CalcFractionCSP3(m), m.GetNumHeavyAtoms() / 40.0,
        sum(1 for a in m.GetAtoms() if a.GetIsAromatic()) / max(1, m.GetNumHeavyAtoms()),
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 7) / 6.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 8) / 8.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 16) / 3.0,
        sum(1 for b in m.GetBonds() if b.GetIsConjugated()) / max(1, m.GetNumBonds()),
        sum(1 for b in m.GetBonds() if b.GetBondTypeAsDouble() >= 2.0) / max(1, m.GetNumBonds()),
    ], dtype=np.float32)
    return np.concatenate([arr, desc])

def mol_morgan_maccs(smi: str, nbits=1024):
    m = Chem.MolFromSmiles(smi)
    if m is None:
        return np.zeros(nbits, dtype=np.float32), np.zeros(167, dtype=np.float32), np.zeros(12, dtype=np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, 2, nBits=nbits)
    a1 = np.zeros((nbits,), dtype=np.float32); DataStructs.ConvertToNumpyArray(fp, a1)
    mc = MACCSkeys.GenMACCSKeys(m)
    a2 = np.zeros((167,), dtype=np.float32); DataStructs.ConvertToNumpyArray(mc, a2)
    desc = np.array([
        Descriptors.MolWt(m) / 500.0, Descriptors.MolLogP(m) / 5.0, Descriptors.TPSA(m) / 150.0,
        Descriptors.NumHDonors(m) / 5.0, Descriptors.NumHAcceptors(m) / 10.0, Descriptors.NumRotatableBonds(m) / 10.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0,
        rdMolDescriptors.CalcFractionCSP3(m), m.GetNumHeavyAtoms() / 40.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() in (7, 8, 16, 15)) / 10.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() in (9, 17, 35, 53)) / 4.0,
    ], dtype=np.float32)
    return a1, a2, desc

ELEMS_F = ["C", "H", "N", "O", "F", "P", "S", "Cl", "Br", "I"]
def formula_to_vec(formula: str):
    v = np.zeros(len(ELEMS_F), dtype=np.float32)
    for el, cnt in re.findall(r"([A-Z][a-z]?)(\d*)", formula or ""):
        if el in ELEMS_F:
            v[ELEMS_F.index(el)] = float(int(cnt) if cnt else 1)
    return v

def mol_vec_eluc(smi: str):
    m = Chem.MolFromSmiles(smi)
    if m is None: return np.zeros(1044, dtype=np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, 2, nBits=1024)
    a = np.zeros((1024,), dtype=np.float32); DataStructs.ConvertToNumpyArray(fp, a)
    f = rdMolDescriptors.CalcMolFormula(m)
    fv = formula_to_vec(f) / 30.0
    mw = rdMolDescriptors.CalcExactMolWt(m)
    desc = np.array([
        mw / 600.0, (mw - math.floor(mw)), Descriptors.MolLogP(m) / 5.0, Descriptors.TPSA(m) / 150.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0,
        rdMolDescriptors.CalcFractionCSP3(m), m.GetNumHeavyAtoms() / 40.0,
        Descriptors.NumHDonors(m) / 5.0, Descriptors.NumHAcceptors(m) / 10.0,
    ], dtype=np.float32)
    return np.concatenate([a, fv, desc])

def coord_features(smi: str, target_z: int):
    m = Chem.MolFromSmiles(smi)
    if m is None: return None
    targets = [a for a in m.GetAtoms() if a.GetAtomicNum() == target_z]
    if not targets: return None
    lig_elems = [1, 5, 6, 7, 8, 9, 14, 15, 16, 17, 34, 35, 50, 53, 78]
    c1 = np.zeros(len(lig_elems) + 6, dtype=np.float32)
    c2 = np.zeros(len(lig_elems), dtype=np.float32)
    env_sig = []
    for a in targets:
        nbs = []
        for b in a.GetBonds():
            nb = b.GetOtherAtom(a); z = nb.GetAtomicNum()
            if z in lig_elems: c1[lig_elems.index(z)] += 1.0 / len(targets)
            nbs.append((z, int(b.GetBondTypeAsDouble())))
            for b2 in nb.GetBonds():
                nb2 = b2.GetOtherAtom(nb)
                if nb2.GetIdx() != a.GetIdx() and nb2.GetAtomicNum() in lig_elems:
                    c2[lig_elems.index(nb2.GetAtomicNum())] += 0.5 / len(targets)
        c1[-6] += a.GetDegree() / (6.0 * len(targets))
        c1[-5] += a.GetFormalCharge() / (4.0 * len(targets))
        c1[-4] += a.GetTotalNumHs() / (4.0 * len(targets))
        c1[-3] += (1.0 if a.IsInRing() else 0.0) / len(targets)
        c1[-2] += (1.0 if a.GetIsAromatic() else 0.0) / len(targets)
        c1[-1] += len(targets) / 4.0
        env_sig.append(tuple(sorted(nbs)))
    fp = mol_fp_w2(smi, 512)
    return np.concatenate([c1, c2, fp]), str(sorted(set(env_sig)))

def lgb_fit(X, y, n_est=350, lr=0.04, num_leaves=31, min_data=8):
    dtr = lgb.Dataset(X, label=y, free_raw_data=False)
    params = {"objective": "regression", "metric": "l1", "learning_rate": lr, "num_leaves": num_leaves,
              "min_data_in_leaf": min_data, "bagging_fraction": 0.8, "bagging_freq": 1, "feature_fraction": 0.7,
              "seed": SEED, "num_threads": 2, "verbose": -1}
    return lgb.train(params, dtr, num_boost_round=n_est)

# ---------- 1. Task #39: 15N normalization + IUPAC-NH3 LightGBM ----------
print("[1/7] Building 15N metadata & IUPAC-NH3 LightGBM...", flush=True)
recs_by_ik = {}
for fn in ("nmrshiftdb_15N.jsonl", "wj_15N.jsonl"):
    p = DATA_DIR / fn
    if not p.exists(): continue
    for line in open(p, encoding="utf-8"):
        r = json.loads(line)
        m = Chem.MolFromSmiles(r["smiles"])
        if m is None or not any(a.GetAtomicNum() == 7 for a in m.GetAtoms()): continue
        sh = [s for s in r["shifts"] if -450.0 <= s <= 600.0]
        if not sh: continue
        r["shifts"] = sorted(sh)
        if r["ik14"] not in recs_by_ik: recs_by_ik[r["ik14"]] = r
recs15 = list(recs_by_ik.values())
for r in recs15:
    h = int(hashlib.sha256(f"v7_15N_merged:{r['scaffold']}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    r["split"] = "test" if h < 0.15 else ("val" if h < 0.25 else "train")
tr15 = [r for r in recs15 if r["split"] == "train"]
glob_med_15n = float(np.median([s for r in tr15 for s in r["shifts"]]))
# IUPAC NH3 standardized shift: CH3NO2 negative scale (< -30 ppm) shifted by +380.5 ppm
X15, y15 = [], []
for r in recs15:
    cf = coord_features(r["smiles"], 7)
    if cf is None: continue
    vals = [s + 380.5 if s < -30.0 else s for s in r["shifts"]]
    X15.append(cf[0]); y15.append(float(np.median(vals)))
m15_lgb = lgb_fit(np.stack(X15), np.array(y15, np.float32), n_est=300, lr=0.04, num_leaves=15, min_data=5)
m15_lgb.save_model(str(SERVE_DIR / "mindspec_nmr_15N_iupac_lgb.txt"))
meta["nmr_15N"] = {"gnn_y_shift": glob_med_15n, "gnn_y_scale": 100.0, "iupac_n": len(X15), "iupac_median": float(np.median(y15))}
print(f"  15N done: gnn_y_shift={glob_med_15n:.2f}, iupac_n={len(X15)}", flush=True)

# ---------- 2. Tasks #53-#55: Heavy Nuclei (195Pt, 119Sn, 77Se, 17O) norm + LGB ----------
print("[2/7] Building heavy nuclei metadata & LightGBM...", flush=True)
heavy_cfg = [
    ("195Pt", 78, ("nmrshiftdb_195Pt.jsonl", "wj_195Pt.jsonl"), -6000.0, 4000.0),
    ("119Sn", 50, ("wj_119Sn.jsonl",), -2000.0, 2000.0),
    ("77Se",  34, ("wj_77Se.jsonl",), -1000.0, 2500.0),
    ("17O",    8, ("nmrshiftdb_17O.jsonl",), -300.0, 1000.0),
]
meta["heavy_nmr"] = {}
for nuc, tz, fns, lo, hi in heavy_cfg:
    by_ik = {}
    for fn in fns:
        p = DATA_DIR / fn
        if not p.exists(): continue
        for line in open(p, encoding="utf-8"):
            r = json.loads(line)
            sh = [s for s in r["shifts"] if lo <= s <= hi]
            if not sh: continue
            cf = coord_features(r["smiles"], tz)
            if cf is None: continue
            if r["ik14"] not in by_ik:
                r["shifts"] = sorted(sh); r["feat"], r["env_key"] = cf; by_ik[r["ik14"]] = r
    recs = list(by_ik.values())
    for r in recs:
        h = int(hashlib.sha256(f"v7_heavy_{nuc}:{r['scaffold']}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        r["split"] = "test" if h < 0.20 else ("val" if h < 0.30 else "train")
    tr = [r for r in recs if r["split"] == "train"]
    y_tr = np.array([float(np.median(r["shifts"])) for r in tr], dtype=np.float32)
    ym, ys = float(y_tr.mean()), float(y_tr.std()) + 1e-6
    X_all = np.stack([r["feat"] for r in tr])
    lgbm = lgb_fit(X_all, y_tr, n_est=300, lr=0.04, num_leaves=15, min_data=5)
    lgbm.save_model(str(SERVE_DIR / f"mindspec_nmr_{nuc}_lgb.txt"))
    meta["heavy_nmr"][nuc] = {"z": tz, "ym": ym, "ys": ys, "n_train": len(tr), "range": [float(y_tr.min()), float(y_tr.max())]}
    print(f"  {nuc}: n_tr={len(tr)} ym={ym:.2f} ys={ys:.2f}", flush=True)

# ---------- 3. Task #50B Exp UV-Vis norm + top_solv & #50A grid_ev ----------
print("[3/7] Building UV-Vis metadata...", flush=True)
uv_rows = [json.loads(l) for l in open(DATA_DIR / "wj_exp_uvvis.jsonl", encoding="utf-8")][:30000]
uv_tr = [r for r in uv_rows if r["split"] == "train"]
top_solv = [k for k, _ in Counter((r.get("solvent") or "").lower() for r in uv_tr).most_common(12)]
y_uv = np.array([r["lambda_max_nm"] for r in uv_tr], dtype=np.float32)
meta["exp_uvvis"] = {"top_solv": top_solv, "ym": float(y_uv.mean()), "ys": float(y_uv.std()) + 1e-6}
uv_npz_p = DATA_DIR / "qm9s_uvvis_25k.npz"
dat_uv = np.load(uv_npz_p, allow_pickle=True)
meta["qm9s_uvvis_grid_ev"] = [round(float(x), 4) for x in dat_uv["grid_ev"].tolist()]
print(f"  UV-Vis done: top_solv={top_solv[:5]}..., ym={meta['exp_uvvis']['ym']:.1f}nm, bins={len(meta['qm9s_uvvis_grid_ev'])}", flush=True)

# ---------- 4. Task #35 NIST Experimental IR Scale+Ridge Adapter ----------
print("[4/7] Fitting Task #35 NIST Experimental IR 1024x1024 Scale+Ridge Adapter...", flush=True)
tmp_nist = "/tmp/nist_ir_build.lmdb"
try:
    shutil.copy2("/mnt/shared-storage-user/xiejiaqing/data/vibench/nist_ir/nist_ir_test.lmdb", tmp_nist)
    import lmdb
    env = lmdb.open(tmp_nist, subdir=False, readonly=True, lock=False)
    dft_list, exp_list = [], []
    with env.begin() as txn:
        for k, v in txn.cursor():
            obj = pickle.loads(v)
            ir_d = np.asarray(obj["ir"], dtype=np.float32).reshape(-1)
            ir_e = np.asarray(obj["exp_ir"], dtype=np.float32).reshape(-1)
            if ir_d.shape == (1024,) and ir_e.shape == (1024,) and np.isfinite(ir_d).all() and np.isfinite(ir_e).all():
                ir_d = ir_d / (np.linalg.norm(ir_d) + 1e-8)
                ir_e = ir_e / (np.linalg.norm(ir_e) + 1e-8)
                dft_list.append(ir_d); exp_list.append(ir_e)
    env.close()
finally:
    if os.path.exists(tmp_nist): os.remove(tmp_nist)

X_nist = np.stack(dft_list); Y_nist = np.stack(exp_list)
n_dev = len(X_nist) // 2
X_dev, Y_dev = X_nist[:n_dev], Y_nist[:n_dev]
X_tst, Y_tst = X_nist[n_dev:], Y_nist[n_dev:]
# Harmonic frequency scaling (0.965x) + L2 Ridge
grid_ir = np.linspace(400.0, 4000.0, 1024, dtype=np.float32)
def scale_ir_batch(arr, factor=0.965):
    scaled_x = grid_ir * factor
    out = np.empty_like(arr)
    for i in range(len(arr)):
        out[i] = np.interp(grid_ir, scaled_x, arr[i], left=0.0, right=0.0)
    return out
X_dev_s = scale_ir_batch(X_dev, 0.965)
X_tst_s = scale_ir_batch(X_tst, 0.965)
mu_x = X_dev_s.mean(0).astype(np.float64); sd_x = (X_dev_s.std(0) + 1e-6).astype(np.float64)
Z_dev = (X_dev_s - mu_x) / sd_x; Z_tst = (X_tst_s - mu_x) / sd_x
y_mu = Y_dev.mean(0).astype(np.float64)
A = Z_dev.T @ Z_dev + 500.0 * np.eye(1024, dtype=np.float64)
W = np.linalg.solve(A, Z_dev.T @ (Y_dev - y_mu))
pred_tst = np.clip((Z_tst @ W + y_mu), 0.0, None)
raw_cos = float(((X_tst * Y_tst).sum(1) / (np.linalg.norm(X_tst, axis=1) * np.linalg.norm(Y_tst, axis=1) + 1e-8)).mean())
cal_cos = float(((pred_tst * Y_tst).sum(1) / (np.linalg.norm(pred_tst, axis=1) * np.linalg.norm(Y_tst, axis=1) + 1e-8)).mean())
np.savez_compressed(SERVE_DIR / "mindspec_nist_ir_adapter.npz",
                    W=W.astype(np.float32), mu_x=mu_x.astype(np.float32),
                    sd_x=sd_x.astype(np.float32), y_mu=y_mu.astype(np.float32), scale_factor=np.float32(0.965))
meta["nist_ir"] = {"n_dev": n_dev, "n_test": len(X_tst), "raw_cos": round(raw_cos, 4), "calibrated_cos": round(cal_cos, 4)}
print(f"  NIST IR Adapter done: raw_cos={raw_cos:.4f} -> cal_cos={cal_cos:.4f}", flush=True)

# ---------- 5. Task #49 Experimental Patent Raman Ridge ----------
print("[5/7] Fitting Task #49 Experimental Patent Raman Ridge...", flush=True)
ram_rows = [json.loads(l) for l in open(DATA_DIR / "wj_exp_raman.jsonl", encoding="utf-8")]
r_grid = np.linspace(100.0, 3500.0, 171, dtype=np.float32)
def peaks_lor(peaks, grid, gamma=25.0):
    p = np.asarray(peaks, dtype=np.float32)
    if len(p) == 0: return np.zeros_like(grid)
    d = grid[:, None] - p[None, :]
    prof = (gamma * gamma / (d * d + gamma * gamma)).sum(axis=1)
    mx = prof.max()
    return (prof / mx if mx > 1e-8 else prof).astype(np.float32)
Xr = np.stack([mol_fp_w2(r["smiles"], 512) for r in ram_rows])
Yr = np.stack([peaks_lor(r["peaks_cm1"], r_grid, 25.0) for r in ram_rows])
rmu = Xr.mean(0); rsd = Xr.std(0) + 1e-6; Zr = (Xr - rmu) / rsd; rym = Yr.mean(0)
Wr = np.linalg.solve(Zr.T @ Zr + 30.0 * np.eye(Zr.shape[1]), Zr.T @ (Yr - rym))
np.savez_compressed(SERVE_DIR / "mindspec_exp_raman_ridge.npz",
                    W=Wr.astype(np.float32), mu_x=rmu.astype(np.float32), sd_x=rsd.astype(np.float32),
                    y_mu=rym.astype(np.float32), grid=r_grid)
print(f"  Exp Raman Ridge done: n={len(ram_rows)}", flush=True)

# ---------- 6. Tasks #33 & #34: Dipole Moment & Isotropic Polarizability (QM9S B3LYP/def2-TZVP) ----------
print("[6/7] Training Dipole Moment & Isotropic Polarizability predictors on QM9S...", flush=True)
qdir = Path("/mnt/shared-storage-user/xiejiaqing/data/qm9s/qm9s_csv")
# Quick unit verification on 000002 (NH3) & 000003 (H2O)
for cid in ("000001", "000002", "000003"):
    with open(qdir / f"{cid}.csv") as f:
        rrows = list(csv.reader(f))
    smi = rrows[1][3]
    dip_v = [float(x) for x in rrows[4][1:4]]
    pol_v = [float(x) for x in rrows[7][1:7]]
    mu_norm = math.sqrt(sum(v*v for v in dip_v))
    alpha_bohr3 = (pol_v[0] + pol_v[2] + pol_v[5]) / 3.0
    print(f"  Check QM9S {cid} ({smi}): ||mu||={mu_norm:.3f} D, alpha={alpha_bohr3:.3f} Bohr^3 ({alpha_bohr3*0.148185:.3f} A^3)", flush=True)

X_dp, y_dip, y_pol = [], [], []
# Deterministic stride across 130,000 QM9S CSVs -> 6,000 diverse molecules
for idx in range(1, 130001, 21):
    fp_csv = qdir / f"{idx:06d}.csv"
    if not fp_csv.exists(): continue
    try:
        with open(fp_csv) as f:
            r0 = f.readline(); r1 = f.readline(); r2 = f.readline(); r3 = f.readline(); r4 = f.readline()
            r5 = f.readline(); r6 = f.readline(); r7 = f.readline()
        smi = r1.split(",")[3].strip()
        dip_parts = r4.split(",")[1:4]
        pol_parts = r7.split(",")[1:7]
        mu_norm = math.sqrt(sum(float(x)**2 for x in dip_parts))
        alpha_a3 = ((float(pol_parts[0]) + float(pol_parts[2]) + float(pol_parts[5])) / 3.0) * 0.14818471
        if not (0.0 <= mu_norm <= 20.0 and 0.5 <= alpha_a3 <= 50.0): continue
        m = Chem.MolFromSmiles(smi)
        if m is None: continue
        X_dp.append(mol_fp_w2(smi, 512))
        y_dip.append(mu_norm); y_pol.append(alpha_a3)
    except Exception:
        continue
    if len(X_dp) >= 5500: break
X_dp = np.stack(X_dp); y_dip = np.array(y_dip, np.float32); y_pol = np.array(y_pol, np.float32)
n_tr_dp = int(0.9 * len(X_dp))
m_dip = lgb_fit(X_dp[:n_tr_dp], y_dip[:n_tr_dp], n_est=450, lr=0.05, num_leaves=63, min_data=12)
m_pol = lgb_fit(X_dp[:n_tr_dp], y_pol[:n_tr_dp], n_est=450, lr=0.05, num_leaves=63, min_data=12)
dip_mae = float(np.mean(np.abs(m_dip.predict(X_dp[n_tr_dp:]) - y_dip[n_tr_dp:])))
pol_mae = float(np.mean(np.abs(m_pol.predict(X_dp[n_tr_dp:]) - y_pol[n_tr_dp:])))
m_dip.save_model(str(SERVE_DIR / "mindspec_dipole_lgb.txt"))
m_pol.save_model(str(SERVE_DIR / "mindspec_polarizability_lgb.txt"))
meta["dipole_polar"] = {"n_train": n_tr_dp, "n_val": len(X_dp) - n_tr_dp, "dipole_val_mae_D": round(dip_mae, 4), "polar_val_mae_A3": round(pol_mae, 4)}
print(f"  Dipole/Polar done: n={len(X_dp)} | Dipole val MAE={dip_mae:.3f} D | Polar val MAE={pol_mae:.3f} A^3", flush=True)

# ---------- 7. Formula Pool (#47A) + Compact Pre-Embedded Galleries ----------
print("[7/7] Building Formula Pool (#47A) & Compact Pre-Embedded Galleries...", flush=True)
el_rows = [json.loads(l) for l in open(DATA_DIR / "wj_paired_nmr_mz.jsonl", encoding="utf-8")]
all_f = {}
for r in el_rows:
    f = r["formula"]
    if f not in all_f:
        all_f[f] = (float(r["exact_mass"]), formula_to_vec(f))
f_names = sorted(all_f.keys())
f_masses = np.array([all_f[f][0] for f in f_names], dtype=np.float64)
f_vecs = np.stack([all_f[f][1] for f in f_names], axis=0).astype(np.float32)

# Helper dual-encoder classes for gallery embedding
class DualEncoder2D(nn.Module):
    def __init__(self, s_dim, m_dim, emb=256):
        super().__init__()
        self.s_enc = nn.Sequential(nn.Linear(s_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.m_enc = nn.Sequential(nn.Linear(m_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.logit_scale = nn.Parameter(torch.tensor(math.log(14.0)))

class DualEnc(nn.Module):
    def __init__(self, s_dim, m_dim, emb=256):
        super().__init__()
        self.se = nn.Sequential(nn.Linear(s_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.me = nn.Sequential(nn.Linear(m_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.scale = nn.Parameter(torch.tensor(math.log(14.0)))

class MultiSpecDual(nn.Module):
    def __init__(self, s_dim, m_dim, emb=256):
        super().__init__()
        self.s_enc = nn.Sequential(nn.Linear(s_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.m_enc = nn.Sequential(nn.Linear(m_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.scale = nn.Parameter(torch.tensor(math.log(14.0)))

class ForwardNMRVerifier(nn.Module):
    def __init__(self, m_dim, s_dim, hid=512):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(m_dim, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Dropout(0.15), nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Linear(hid, s_dim))

gal_arrays = {"f_masses": f_masses, "f_vecs": f_vecs}
gal_meta = {"f_names": f_names}

with torch.no_grad():
    # (a) HSQC-Atlas gallery (1,024 test compounds)
    ha_rows = [json.loads(l) for l in open(DATA_DIR / "public_hsqc_atlas.jsonl", encoding="utf-8")]
    ha_gal = [r for r in ha_rows if r["split"] == "test"][:1024]
    M_ha = np.stack([mol_fp_w1(r["smiles"], 1024) for r in ha_gal])
    d_ha = DualEncoder2D(717, 1040, 256)
    d_ha.load_state_dict(torch.load(CKPT_DIR / "mindspec_retrieve_2d_hsqc.pt", map_location="cpu", weights_only=True))
    d_ha.eval()
    gal_arrays["hsqc_me"] = F.normalize(d_ha.m_enc(torch.tensor(M_ha)), dim=-1).numpy().astype(np.float16)
    gal_meta["hsqc_smiles"] = [r["smiles"] for r in ha_gal]

    # (b) EI-MS MassBank gallery (all ~975 compounds)
    ei_rows = [json.loads(l) for l in open(DATA_DIR / "massbank_eims.jsonl", encoding="utf-8")][:1000]
    M_ei = np.stack([np.concatenate(mol_morgan_maccs(r["smiles"], 1024)) for r in ei_rows])
    d_ei = DualEnc(500, 1203, 256)
    d_ei.load_state_dict(torch.load(CKPT_DIR / "mindspec_eims_ret.pt", map_location="cpu", weights_only=True))
    d_ei.eval()
    gal_arrays["eims_me"] = F.normalize(d_ei.me(torch.tensor(M_ei)), dim=-1).numpy().astype(np.float16)
    gal_meta["eims_smiles"] = [r["smiles"] for r in ei_rows]

    # (c) Exp Patent IR gallery (1,500 unseen test compounds)
    ir_rows = [json.loads(l) for l in open(DATA_DIR / "wj_exp_ir.jsonl", encoding="utf-8")]
    ir_gal = [r for r in ir_rows if r["split"] == "test"][:1500]
    M_ir = np.stack([mol_fp_w2(r["smiles"], 1024) for r in ir_gal])
    d_ir = DualEnc(181, 1040, 256)
    d_ir.load_state_dict(torch.load(CKPT_DIR / "mindspec_exp_ir_ret.pt", map_location="cpu", weights_only=True))
    d_ir.eval()
    gal_arrays["exp_ir_me"] = F.normalize(d_ir.me(torch.tensor(M_ir)), dim=-1).numpy().astype(np.float16)
    gal_meta["exp_ir_smiles"] = [r["smiles"] for r in ir_gal]

    # (d) QM9S UV-Vis gallery (1,500 test compounds)
    idx_uv_te = np.where(dat_uv["splits"] == "test")[0][:1500]
    uv_smis = [str(dat_uv["smiles"][i]) for i in idx_uv_te]
    M_uv = np.stack([mol_fp_w2(s, 1024) for s in uv_smis])
    d_uv = DualEnc(len(dat_uv["grid_ev"]), 1040, 256)
    d_uv.load_state_dict(torch.load(CKPT_DIR / "mindspec_uvvis_qm9s_ret.pt", map_location="cpu", weights_only=True))
    d_uv.eval()
    gal_arrays["uvvis_me"] = F.normalize(d_uv.me(torch.tensor(M_uv)), dim=-1).numpy().astype(np.float16)
    gal_meta["uvvis_smiles"] = uv_smis

    # (e) MultiSpec Joint Elucidation gallery (1,500 unseen test compounds)
    el_gal = [r for r in el_rows if r["split"] == "test"][:1500]
    M_el = np.stack([mol_vec_eluc(r["smiles"]) for r in el_gal])
    d_el = MultiSpecDual(376, 1044, 256)
    d_el.load_state_dict(torch.load(CKPT_DIR / "mindspec_elucidate_1h_13c_mz.pt", map_location="cpu", weights_only=True))
    d_el.eval()
    fwd_v = ForwardNMRVerifier(1044, 358, 512)
    fwd_v.load_state_dict(torch.load(CKPT_DIR / "mindspec_elucidate_fwd_verifier.pt", map_location="cpu", weights_only=True))
    fwd_v.eval()
    gal_arrays["eluc_me"] = F.normalize(d_el.m_enc(torch.tensor(M_el)), dim=-1).numpy().astype(np.float16)
    gal_arrays["eluc_fwd"] = F.normalize(fwd_v.net(torch.tensor(M_el)), dim=-1).numpy().astype(np.float16)
    gal_arrays["eluc_mw"] = np.array([float(r["exact_mass"]) for r in el_gal], dtype=np.float32)
    gal_meta["eluc_smiles"] = [r["smiles"] for r in el_gal]
    gal_meta["eluc_formulas"] = [r["formula"] for r in el_gal]

    # (f) MassSpecGym MS/MS Fingerprint gallery (1,500 unseen test compounds for ms.retrieval.ultrams / ms.fingerprint.predict!)
    ms_gal = []
    seen_ms = set()
    with gzip.open(DATA_DIR / "massspecgym_clean.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["fold"] == "test" and r["ik14"] not in seen_ms:
                seen_ms.add(r["ik14"]); ms_gal.append(r)
                if len(ms_gal) >= 1500: break
    ms_bits = np.stack([np.concatenate(mol_morgan_maccs(r["smiles"], 1024)[:2]) for r in ms_gal])
    gal_arrays["ms_fp_bits"] = np.packbits(ms_bits.astype(np.uint8), axis=1)
    gal_arrays["ms_fp_mw"] = np.array([float(r["parent_mass"]) for r in ms_gal], dtype=np.float32)
    gal_meta["ms_fp_smiles"] = [r["smiles"] for r in ms_gal]
    gal_meta["ms_fp_formulas"] = [r["formula"] for r in ms_gal]

np.savez_compressed(SERVE_DIR / "v7_galleries.npz", **gal_arrays)
(SERVE_DIR / "v7_galleries_meta.json").write_text(json.dumps(gal_meta, ensure_ascii=False), encoding="utf-8")
(SERVE_DIR / "v7_meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"=== ALL SERVING ARTIFACTS BUILT IN {time.time()-t_all:.1f}s ===", flush=True)
for f in sorted(SERVE_DIR.iterdir()):
    print(f"  {f.name}: {f.stat().st_size/1024:.1f} KB")
