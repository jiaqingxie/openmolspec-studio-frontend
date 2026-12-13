"""MindSpec v1.1.0 Full-Spectrum Local Task Engine (Tasks #22, #31, #33-#38, #39-#56).

Memory-safe, LRU-cached, pure-CPU PyTorch + LightGBM + Physics inference module
executed inside the MindSpec warm worker (azr Python environment).
"""
from __future__ import annotations

import ctypes
import gc
import json
import math
import os
import re
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import nnls
from scipy.signal import find_peaks, savgol_filter
from scipy.sparse import csc_matrix, diags
from scipy.sparse.linalg import spsolve
import torch
import torch.nn as nn
import torch.nn.functional as F
from rdkit import Chem, DataStructs, RDLogger
from rdkit.Chem import AllChem, Descriptors, MACCSkeys, rdMolDescriptors

RDLogger.DisableLog("rdApp.*")
torch.set_num_threads(2)

STUDIO_ROOT = Path(__file__).resolve().parents[1]
SERVE_DIR = STUDIO_ROOT / ".runtime" / "v7_expansion" / "serving"
CPU_CKPT_DIR = SERVE_DIR / "checkpoints_cpu"
MAGMA_ROOT = Path("/mnt/shared-storage-user/xiejiaqing/MassSpecGym-MAGMA-annotation")

# ---------------------------------------------------------------------------
# Memory-bounded LRU cache (at most 4 lightweight v7 checkpoints in RAM)
# ---------------------------------------------------------------------------
_MODEL_LRU: OrderedDict[str, Any] = OrderedDict()
_MAX_LRU = 4
_META_CACHE: dict[str, Any] | None = None
_GAL_NPZ_CACHE: Any = None
_GAL_META_CACHE: dict[str, Any] | None = None


def _trim_mem() -> None:
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


def _meta() -> dict[str, Any]:
    global _META_CACHE
    if _META_CACHE is None:
        _META_CACHE = json.loads((SERVE_DIR / "v7_meta.json").read_text(encoding="utf-8"))
    return _META_CACHE


def _galleries():
    global _GAL_NPZ_CACHE, _GAL_META_CACHE
    if _GAL_NPZ_CACHE is None:
        _GAL_NPZ_CACHE = dict(np.load(SERVE_DIR / "v7_galleries.npz", allow_pickle=False))
        _GAL_META_CACHE = json.loads((SERVE_DIR / "v7_galleries_meta.json").read_text(encoding="utf-8"))
    return _GAL_NPZ_CACHE, _GAL_META_CACHE


def _lru_get(key: str, loader):
    if key in _MODEL_LRU:
        _MODEL_LRU.move_to_end(key)
        return _MODEL_LRU[key]
    obj = loader()
    _MODEL_LRU[key] = obj
    while len(_MODEL_LRU) > _MAX_LRU:
        _MODEL_LRU.popitem(last=False)
        _trim_mem()
    return obj


def _load_cpu_state(filename: str):
    return torch.load(CPU_CKPT_DIR / filename, map_location="cpu", weights_only=True)


def _load_lgb(filename: str):
    import lightgbm as lgb
    return lgb.Booster(model_file=str(SERVE_DIR / filename))


# ---------------------------------------------------------------------------
# Exact Model Definitions matching the 29 v1.1.0 trained checkpoints
# ---------------------------------------------------------------------------
class CompactShiftGNN(nn.Module):
    def __init__(self, in_dim=32, hid=128):
        super().__init__()
        self.in_proj = nn.Linear(in_dim, hid)
        self.layers = nn.ModuleList([
            nn.Sequential(nn.Linear(hid * 2, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Linear(hid, hid))
            for _ in range(3)
        ])
        self.head = nn.Sequential(nn.Linear(hid, hid // 2), nn.SiLU(), nn.Linear(hid // 2, 1))

    def forward(self, X, A):
        h = F.silu(self.in_proj(X))
        for layer in self.layers:
            h = h + layer(torch.cat([h, A @ h], dim=-1))
        return self.head(h).squeeze(-1)


class JResNetMLP(nn.Module):
    def __init__(self, in_dim, out_dim=5, hid=384):
        super().__init__()
        self.inp = nn.Sequential(nn.Linear(in_dim, hid), nn.LayerNorm(hid), nn.SiLU())
        self.b1 = nn.Sequential(nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Dropout(0.1), nn.Linear(hid, hid))
        self.b2 = nn.Sequential(nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Dropout(0.1), nn.Linear(hid, hid))
        self.out = nn.Linear(hid, out_dim)

    def forward(self, x):
        h = self.inp(x)
        h = h + self.b1(h)
        h = h + self.b2(h)
        return self.out(h)


class DualShift2DGNN(nn.Module):
    def __init__(self, in_dim=32, hid=128):
        super().__init__()
        self.inp = nn.Linear(in_dim, hid)
        self.layers = nn.ModuleList([
            nn.Sequential(nn.Linear(hid * 2, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Linear(hid, hid))
            for _ in range(3)
        ])
        self.h_head = nn.Sequential(nn.Linear(hid, hid // 2), nn.SiLU(), nn.Linear(hid // 2, 1))
        self.c_head = nn.Sequential(nn.Linear(hid, hid // 2), nn.SiLU(), nn.Linear(hid // 2, 1))

    def forward(self, X, A):
        h = F.silu(self.inp(X))
        for layer in self.layers:
            h = h + layer(torch.cat([h, A @ h], dim=-1))
        return self.h_head(h).squeeze(-1) * 3.0 + 4.0, self.c_head(h).squeeze(-1) * 50.0 + 80.0


class DualEncoder2D(nn.Module):
    def __init__(self, s_dim, m_dim, emb=256):
        super().__init__()
        self.s_enc = nn.Sequential(nn.Linear(s_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.m_enc = nn.Sequential(nn.Linear(m_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.logit_scale = nn.Parameter(torch.tensor(math.log(14.0)))


class ResSpecMLP(nn.Module):
    def __init__(self, in_dim, out_dim, hid=512, n_blocks=3, drop=0.15):
        super().__init__()
        self.inp = nn.Sequential(nn.Linear(in_dim, hid), nn.LayerNorm(hid), nn.SiLU())
        self.blocks = nn.ModuleList([
            nn.Sequential(nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Dropout(drop), nn.Linear(hid, hid))
            for _ in range(n_blocks)
        ])
        self.head = nn.Linear(hid, out_dim)

    def forward(self, x):
        h = self.inp(x)
        for b in self.blocks:
            h = h + b(h)
        return self.head(h)


class ContrastiveDual(nn.Module):
    def __init__(self, s_dim, m_dim, emb=256):
        super().__init__()
        self.se = nn.Sequential(nn.Linear(s_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.me = nn.Sequential(nn.Linear(m_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.scale = nn.Parameter(torch.tensor(math.log(14.0)))


class MultiSpecDualEncoder(nn.Module):
    def __init__(self, s_dim, m_dim, emb=256):
        super().__init__()
        self.s_enc = nn.Sequential(nn.Linear(s_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.m_enc = nn.Sequential(nn.Linear(m_dim, 512), nn.LayerNorm(512), nn.SiLU(), nn.Dropout(0.15), nn.Linear(512, 384), nn.LayerNorm(384), nn.SiLU(), nn.Linear(384, emb))
        self.scale = nn.Parameter(torch.tensor(math.log(14.0)))


class FormulaPredictorNet(nn.Module):
    def __init__(self, in_dim, out_dim=10, hid=384):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Dropout(0.15),
            nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Dropout(0.1),
            nn.Linear(hid, out_dim),
        )

    def forward(self, x):
        return F.softplus(self.net(x))


class ForwardNMRVerifier(nn.Module):
    def __init__(self, m_dim, s_dim, hid=512):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(m_dim, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Dropout(0.15),
            nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(),
            nn.Linear(hid, s_dim),
        )

    def forward(self, m):
        return self.net(m)


class Spectral2SmilesTransformer(nn.Module):
    def __init__(self, vocab_size, d_model=256, nhead=8, enc_layers=4, dec_layers=4, max_len=100):
        super().__init__()
        self.d_model = d_model
        self.max_len = max_len
        self.peak_proj = nn.Sequential(nn.Linear(5, d_model), nn.LayerNorm(d_model), nn.SiLU(), nn.Linear(d_model, d_model))
        self.cond_proj = nn.Sequential(nn.Linear(11, d_model), nn.LayerNorm(d_model), nn.SiLU(), nn.Linear(d_model, d_model))
        enc_layer = nn.TransformerEncoderLayer(d_model, nhead, d_model * 4, dropout=0.1, batch_first=True, norm_first=True)
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=enc_layers)
        self.tok_emb = nn.Embedding(vocab_size, d_model, padding_idx=0)
        self.pos_emb = nn.Embedding(max_len + 2, d_model)
        dec_layer = nn.TransformerDecoderLayer(d_model, nhead, d_model * 4, dropout=0.1, batch_first=True, norm_first=True)
        self.decoder = nn.TransformerDecoder(dec_layer, num_layers=dec_layers)
        self.lm_head = nn.Linear(d_model, vocab_size)

    def encode(self, pk_feats, pk_pad, cond_vec):
        h_pk = self.peak_proj(pk_feats)
        h_c = self.cond_proj(cond_vec).unsqueeze(1)
        src = torch.cat([h_c, h_pk], dim=1)
        pad = torch.cat([torch.zeros((pk_pad.size(0), 1), dtype=torch.bool), pk_pad], dim=1)
        return self.encoder(src, src_key_padding_mask=pad), pad


class SignalResUNet1D(nn.Module):
    def __init__(self, ch=48):
        super().__init__()
        self.stem = nn.Conv1d(1, ch, 7, padding=3)
        self.blocks = nn.ModuleList([
            nn.Sequential(
                nn.Conv1d(ch, ch, 5, padding=2 * d, dilation=d), nn.GroupNorm(8, ch), nn.SiLU(),
                nn.Conv1d(ch, ch, 5, padding=2 * d, dilation=d), nn.GroupNorm(8, ch),
            ) for d in (1, 2, 4, 8, 16, 4, 1)
        ])
        self.denoise_head = nn.Conv1d(ch, 1, 3, padding=1)
        self.peak_head = nn.Conv1d(ch, 1, 3, padding=1)

    def forward(self, x):
        h = F.silu(self.stem(x))
        for b in self.blocks:
            h = F.silu(h + b(h))
        return F.relu(self.denoise_head(h)), self.peak_head(h)


def _load_res_mlp(filename: str) -> ResSpecMLP:
    def _build():
        st = _load_cpu_state(filename)
        in_dim = st["inp.0.weight"].shape[1]
        hid = st["inp.0.weight"].shape[0]
        out_dim = st["head.weight"].shape[0]
        n_blocks = len({int(k.split(".")[1]) for k in st if k.startswith("blocks.")})
        net = ResSpecMLP(in_dim, out_dim, hid=hid, n_blocks=n_blocks, drop=0.0)
        net.load_state_dict(st)
        net.eval()
        return net
    return _lru_get(f"res:{filename}", _build)


# ---------------------------------------------------------------------------
# Chemistry & Spectrum Featurizers (exact match to v7 training)
# ---------------------------------------------------------------------------
ELEM_LIST = [1, 5, 6, 7, 8, 9, 14, 15, 16, 17, 34, 35, 50, 53, 78]
ELEMS_F = ["C", "H", "N", "O", "F", "P", "S", "Cl", "Br", "I"]


def _req_mol(smiles: str):
    if not isinstance(smiles, str) or not smiles.strip():
        raise ValueError("Provide a valid molecular SMILES string in 'smiles'")
    m = Chem.MolFromSmiles(smiles.strip())
    if m is None:
        raise ValueError(f"Invalid SMILES: {smiles!r}")
    return m, Chem.MolToSmiles(m, canonical=True)


def _atom_features(atom):
    z = atom.GetAtomicNum()
    oh = [1.0 if z == e else 0.0 for e in ELEM_LIST] + [1.0 if z not in ELEM_LIST else 0.0]
    hyb = int(atom.GetHybridization())
    hyb_oh = [1.0 if hyb == h else 0.0 for h in (1, 2, 3, 4, 5)]
    return oh + hyb_oh + [
        atom.GetDegree() / 6.0, atom.GetTotalNumHs() / 4.0, atom.GetFormalCharge() / 2.0,
        1.0 if atom.GetIsAromatic() else 0.0, 1.0 if atom.IsInRing() else 0.0,
        1.0 if atom.IsInRingSize(3) else 0.0, 1.0 if atom.IsInRingSize(5) else 0.0, 1.0 if atom.IsInRingSize(6) else 0.0,
        atom.GetMass() / 100.0,
        sum(1 for nb in atom.GetNeighbors() if nb.GetAtomicNum() in (7, 8, 9, 17, 35)) / 4.0,
        sum(1 for nb in atom.GetNeighbors() if nb.GetIsAromatic()) / 4.0,
    ]


def _mol_fp_w1(smi: str, nbits=1024):
    m = Chem.MolFromSmiles(smi)
    if m is None:
        return np.zeros(nbits + 16, dtype=np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, 2, nBits=nbits)
    arr = np.zeros((nbits,), dtype=np.float32)
    DataStructs.ConvertToNumpyArray(fp, arr)
    desc = np.array([
        Descriptors.MolWt(m) / 500.0, Descriptors.MolLogP(m) / 5.0, Descriptors.TPSA(m) / 150.0,
        Descriptors.NumHDonors(m) / 5.0, Descriptors.NumHAcceptors(m) / 10.0, Descriptors.NumRotatableBonds(m) / 10.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0, rdMolDescriptors.CalcFractionCSP3(m),
        m.GetNumHeavyAtoms() / 40.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 7) / 6.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 8) / 8.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 16) / 3.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 9) / 4.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 15) / 3.0,
        sum(1 for a in m.GetAtoms() if a.GetIsAromatic()) / max(1, m.GetNumHeavyAtoms()),
    ], dtype=np.float32)
    return np.concatenate([arr, desc])


def _mol_fp_w2(smi: str, nbits=1024):
    m = Chem.MolFromSmiles(smi)
    if m is None:
        return np.zeros(nbits + 16, dtype=np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, 2, nBits=nbits)
    arr = np.zeros((nbits,), dtype=np.float32)
    DataStructs.ConvertToNumpyArray(fp, arr)
    desc = np.array([
        Descriptors.MolWt(m) / 500.0, Descriptors.MolLogP(m) / 5.0, Descriptors.TPSA(m) / 150.0,
        Descriptors.NumHDonors(m) / 5.0, Descriptors.NumHAcceptors(m) / 10.0, Descriptors.NumRotatableBonds(m) / 10.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0, rdMolDescriptors.CalcFractionCSP3(m),
        m.GetNumHeavyAtoms() / 40.0,
        sum(1 for a in m.GetAtoms() if a.GetIsAromatic()) / max(1, m.GetNumHeavyAtoms()),
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 7) / 6.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 8) / 8.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() == 16) / 3.0,
        sum(1 for b in m.GetBonds() if b.GetIsConjugated()) / max(1, m.GetNumBonds()),
        sum(1 for b in m.GetBonds() if b.GetBondTypeAsDouble() >= 2.0) / max(1, m.GetNumBonds()),
    ], dtype=np.float32)
    return np.concatenate([arr, desc])


def _mol_morgan_maccs(smi: str, nbits=1024):
    m = Chem.MolFromSmiles(smi)
    if m is None:
        return np.zeros(nbits, np.float32), np.zeros(167, np.float32), np.zeros(12, np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, 2, nBits=nbits)
    a1 = np.zeros((nbits,), np.float32)
    DataStructs.ConvertToNumpyArray(fp, a1)
    mc = MACCSkeys.GenMACCSKeys(m)
    a2 = np.zeros((167,), np.float32)
    DataStructs.ConvertToNumpyArray(mc, a2)
    desc = np.array([
        Descriptors.MolWt(m) / 500.0, Descriptors.MolLogP(m) / 5.0, Descriptors.TPSA(m) / 150.0,
        Descriptors.NumHDonors(m) / 5.0, Descriptors.NumHAcceptors(m) / 10.0, Descriptors.NumRotatableBonds(m) / 10.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0, rdMolDescriptors.CalcFractionCSP3(m),
        m.GetNumHeavyAtoms() / 40.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() in (7, 8, 16, 15)) / 10.0,
        sum(1 for a in m.GetAtoms() if a.GetAtomicNum() in (9, 17, 35, 53)) / 4.0,
    ], dtype=np.float32)
    return a1, a2, desc


def _formula_to_vec(formula: str):
    v = np.zeros(len(ELEMS_F), dtype=np.float32)
    for el, cnt in re.findall(r"([A-Z][a-z]?)(\d*)", formula or ""):
        if el in ELEMS_F:
            v[ELEMS_F.index(el)] = float(int(cnt) if cnt else 1)
    return v


def _mol_vec_eluc(smi: str):
    m = Chem.MolFromSmiles(smi)
    if m is None:
        return np.zeros(1044, dtype=np.float32)
    fp = AllChem.GetMorganFingerprintAsBitVect(m, 2, nBits=1024)
    a = np.zeros((1024,), dtype=np.float32)
    DataStructs.ConvertToNumpyArray(fp, a)
    fv = _formula_to_vec(rdMolDescriptors.CalcMolFormula(m)) / 30.0
    mw = rdMolDescriptors.CalcExactMolWt(m)
    desc = np.array([
        mw / 600.0, (mw - math.floor(mw)), Descriptors.MolLogP(m) / 5.0, Descriptors.TPSA(m) / 150.0,
        Descriptors.RingCount(m) / 5.0, Descriptors.NumAromaticRings(m) / 4.0, rdMolDescriptors.CalcFractionCSP3(m),
        m.GetNumHeavyAtoms() / 40.0, Descriptors.NumHDonors(m) / 5.0, Descriptors.NumHAcceptors(m) / 10.0,
    ], dtype=np.float32)
    return np.concatenate([a, fv, desc])


def _coord_features(smi: str, target_z: int):
    m = Chem.MolFromSmiles(smi)
    if m is None:
        return None
    targets = [a for a in m.GetAtoms() if a.GetAtomicNum() == target_z]
    if not targets:
        return None
    c1 = np.zeros(len(ELEM_LIST) + 6, dtype=np.float32)
    c2 = np.zeros(len(ELEM_LIST), dtype=np.float32)
    for a in targets:
        for b in a.GetBonds():
            nb = b.GetOtherAtom(a)
            z = nb.GetAtomicNum()
            if z in ELEM_LIST:
                c1[ELEM_LIST.index(z)] += 1.0 / len(targets)
            for b2 in nb.GetBonds():
                nb2 = b2.GetOtherAtom(nb)
                if nb2.GetIdx() != a.GetIdx() and nb2.GetAtomicNum() in ELEM_LIST:
                    c2[ELEM_LIST.index(nb2.GetAtomicNum())] += 0.5 / len(targets)
        c1[-6] += a.GetDegree() / (6.0 * len(targets))
        c1[-5] += a.GetFormalCharge() / (4.0 * len(targets))
        c1[-4] += a.GetTotalNumHs() / (4.0 * len(targets))
        c1[-3] += (1.0 if a.IsInRing() else 0.0) / len(targets)
        c1[-2] += (1.0 if a.GetIsAromatic() else 0.0) / len(targets)
        c1[-1] += len(targets) / 4.0
    fp = _mol_fp_w2(smi, 512)
    return np.concatenate([c1, c2, fp]), [a.GetIdx() for a in targets]


def _parse_ms_peaks(raw) -> list[tuple[float, float]]:
    if not raw:
        return []
    out = []
    if isinstance(raw, dict):
        mzs = raw.get("mz") or raw.get("mzs") or []
        ints = raw.get("intensity") or raw.get("intensities") or [1.0] * len(mzs)
        for m, i in zip(mzs, ints):
            out.append((float(m), float(i)))
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                m = item.get("mz") if "mz" in item else item.get("m_z")
                i = item.get("intensity", item.get("rel_intensity", item.get("inten", 1.0)))
                if m is not None:
                    out.append((float(m), float(i)))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                out.append((float(item[0]), float(item[1])))
            elif isinstance(item, (int, float)):
                out.append((float(item), 1.0))
    if not out:
        return []
    mx = max(i for _, i in out)
    if mx > 1.5:
        out = [(m, i / mx) for m, i in out]
    return sorted(out, key=lambda x: -x[1])


def _bin_peaks_1da(peaks, mz_min=15.0, mz_max=515.0):
    nb = int(round(mz_max - mz_min))
    v = np.zeros(nb, dtype=np.float32)
    for mz, inten in peaks:
        idx = int(round(mz - mz_min))
        if 0 <= idx < nb:
            v[idx] = max(v[idx], float(inten))
    return v


def _bin_peaks_multiscale(peaks, parent_mass, adduct="[M+H]+", instrument="Orbitrap"):
    v_mz = np.zeros(500, dtype=np.float32)
    v_nl = np.zeros(400, dtype=np.float32)
    pm = float(parent_mass) if parent_mass and float(parent_mass) > 10 else max([p[0] for p in peaks] + [100.0])
    for mz, inten in peaks:
        s_i = math.sqrt(max(0.0, float(inten)))
        b1 = int(round(mz - 20.0))
        if 0 <= b1 < 500:
            v_mz[b1] = max(v_mz[b1], s_i)
        nl = pm + (1.00728 if "H" in str(adduct) else 22.9892) - mz
        b2 = int(round(nl))
        if 0 <= b2 < 400:
            v_nl[b2] = max(v_nl[b2], s_i)
    v_mz /= (np.linalg.norm(v_mz) + 1e-6)
    v_nl /= (np.linalg.norm(v_nl) + 1e-6)
    meta_v = np.array([
        pm / 600.0, len(peaks) / 64.0,
        1.0 if "Na" in str(adduct) else 0.0,
        1.0 if "qtof" in str(instrument).lower() else 0.0,
        max([p[0] for p in peaks] + [0.0]) / 600.0,
        np.mean([p[0] for p in peaks]) / 400.0 if peaks else 0.0,
    ], dtype=np.float32)
    return np.concatenate([v_mz, v_nl, meta_v])


def _peaks_to_lorentzian(peaks, grid, gamma=25.0):
    p = np.asarray(peaks, dtype=np.float32)
    if len(p) == 0:
        return np.zeros_like(grid, dtype=np.float32)
    diff = grid[:, None] - p[None, :]
    prof = (gamma * gamma / (diff * diff + gamma * gamma)).sum(axis=1)
    mx = prof.max()
    return (prof / mx if mx > 1e-8 else prof).astype(np.float32)


def _nmr_h_vec(h_sh):
    arr = np.asarray(h_sh, dtype=np.float32)
    h1, _ = np.histogram(arr, bins=120, range=(0.0, 12.0))
    h_sm = np.convolve(h1.astype(np.float32), np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="same").astype(np.float32)
    regs = np.array([
        (arr < 2.5).sum(), ((arr >= 2.5) & (arr < 5.0)).sum(),
        ((arr >= 5.0) & (arr < 6.5)).sum(), ((arr >= 6.5) & (arr < 9.0)).sum(),
        (arr >= 9.0).sum(), len(arr), arr.mean() if len(arr) else 0.0, arr.max() if len(arr) else 0.0,
    ], dtype=np.float32) / 15.0
    return np.concatenate([h_sm / (np.linalg.norm(h_sm) + 1e-6), regs]).astype(np.float32)


def _nmr_c_vec(c_sh):
    arr = np.asarray(c_sh, dtype=np.float32)
    c1, _ = np.histogram(arr, bins=220, range=(0.0, 220.0))
    c_sm = np.convolve(c1.astype(np.float32), np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="same").astype(np.float32)
    regs = np.array([
        (arr < 50.0).sum(), ((arr >= 50.0) & (arr < 95.0)).sum(),
        ((arr >= 95.0) & (arr < 155.0)).sum(), (arr >= 155.0).sum(),
        len(arr), arr.mean() / 100.0 if len(arr) else 0.0, arr.max() / 200.0 if len(arr) else 0.0,
        ((arr >= 165.0) & (arr <= 185.0)).sum(), ((arr >= 185.0) & (arr <= 220.0)).sum(),
        ((arr >= 155.0) & (arr <= 165.0)).sum(),
    ], dtype=np.float32) / 15.0
    return np.concatenate([c_sm / (np.linalg.norm(c_sm) + 1e-6), regs]).astype(np.float32)


def _mz_vec(mz, ms_type=""):
    m = float(mz)
    frac = m - math.floor(m)
    is_hrms = 1.0 if "hrms" in (ms_type or "").lower() else 0.0
    enc = [
        m / 600.0, math.log1p(m) / 8.0, frac,
        math.sin(2 * math.pi * frac), math.cos(2 * math.pi * frac),
        math.sin(4 * math.pi * frac), math.cos(4 * math.pi * frac), is_hrms,
    ]
    for s in (10.0, 25.0, 50.0, 100.0, 200.0):
        enc.extend([math.sin(m / s), math.cos(m / s)])
    return np.array(enc, dtype=np.float32)


def _float_list(val) -> list[float]:
    if val is None:
        return []
    if isinstance(val, (int, float)):
        return [float(val)]
    if isinstance(val, list):
        out = []
        for x in val:
            if isinstance(x, (int, float)):
                out.append(float(x))
            elif isinstance(x, dict):
                for k in ("ppm", "shift", "shift_ppm", "chemical_shift", "cm1", "wavenumber", "value"):
                    if k in x and x[k] is not None:
                        out.append(float(x[k]))
                        break
        return out
    return []


# Curated human-readable MACCS substructure labels (1-indexed keys)
MACCS_NAMES = {
    19: "7-membered ring", 24: "N-O bond", 25: "N-C(N)=N (guanidine/amidine)", 36: "S-heterocycle",
    38: "N-C(C)N", 42: "Fluorine (F)", 53: "Q-H-Q-H (2+ heteroatom H)", 54: "Q-H...Q-H (3-bond)",
    57: "O-heterocycle", 62: "Aromatic/cyclic double bond", 65: "C-N aromatic", 66: "Quaternary C (C(C)(C)(C))",
    69: "Q-Q-H", 72: "O-A-O", 74: "CH3-A-CH3", 75: "A-N(A)-A (tertiary N)", 76: "C=C(A)A", 77: "N-A-N",
    79: "N-A-A-N", 80: "N-A-A-A-N", 82: "A-CH2-Q-H", 83: "5-membered ring", 84: "NH2 (primary amine)",
    85: "C-N(C)C", 86: "CH2-Q-CH2", 87: "Halogen on ring/chain", 88: "Sulfur (S)", 89: "O-A-A-A-O",
    90: "Q-H-A-A-CH2-A", 92: "O-C(N)-C (amide/carbamate)", 93: "Q-CH3 (methoxy/N-methyl)", 95: "N-A-A-O",
    96: "5-membered ring", 97: "N-A-A-A-O", 98: "6-membered heterocycle", 99: "C=C alkene",
    100: "A-CH2-N", 101: "8+ membered ring", 103: "Chlorine (Cl)", 104: "Q-H-A-CH2-A", 105: "Ring-A-Ring",
    107: "Halogen (F/Cl/Br/I)", 108: "CH3-A-A-A-CH2", 109: "A-CH2-O", 110: "N-C-O", 111: "N-A-CH2-A",
    112: "4-connected atom", 113: "O-aromatic (phenol/aryl ether)", 114: "CH3-CH2- (ethyl)",
    115: "CH3-A-CH2", 116: "CH3-A-A-CH2", 117: "N-A-O", 118: "CH2-A-CH2 (2+)", 120: "2+ heterocycles",
    121: "Nitrogen heterocycle", 122: "A-N(A)A (3-coord N)", 123: "O-C-O (ester/acid/acetal)",
    125: "2+ aromatic rings", 126: "A-O-A (ether/ester)", 127: "2+ A-O-A", 128: "A-CH2-A-A-A-CH2-A",
    131: "2+ Q-H (OH/NH)", 132: "O-A-CH2-A", 133: "Aromatic-N (aniline/azaarene)", 134: "Halogen",
    135: "Aromatic-N (non-ring)", 136: "2+ O=A (carbonyl/sulfonyl)", 137: "Heterocycle",
    138: "2+ Q-CH2-A", 139: "Hydroxyl (-OH)", 140: "4+ Oxygens", 141: "3+ CH3 groups",
    142: "2+ Nitrogens", 143: "A-O-A (non-ring)", 144: "Ring-A-A-Ring", 145: "2+ 6-membered rings",
    146: "3+ Oxygens", 147: "A-CH2-CH2-A", 148: "A-Q(A)-A", 149: "2+ CH3 groups",
    150: "A-A=A-A", 151: "NH (amine/amide)", 152: "O-C(C)-C", 153: "Q-CH2-A", 154: "Carbonyl (C=O)",
    155: "A-CH2-A", 156: "N-A(A)A", 157: "C-O single bond", 158: "C-N single bond", 159: "2+ Oxygens",
    160: "Methyl (-CH3)", 161: "Nitrogen (N)", 162: "Aromatic ring", 163: "6-membered ring",
    164: "Oxygen (O)", 165: "Ring present",
}


def _ir_band_label(wn: float) -> str:
    if wn >= 3200:
        return "O-H / N-H stretch"
    if 2800 <= wn < 3200:
        return "C-H stretch (aromatic/aliphatic)"
    if 2100 <= wn < 2300:
        return "C≡N / C≡C stretch"
    if 1640 <= wn <= 1820:
        return "C=O carbonyl stretch"
    if 1450 <= wn < 1640:
        return "Aromatic C=C / N-H bend"
    if 1000 <= wn < 1350:
        return "C-O / C-N / C-F stretch"
    return "Fingerprint / out-of-plane bend"


# ---------------------------------------------------------------------------
# Individual Task Implementations
# ---------------------------------------------------------------------------
def _task_nmr_15n(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    cf = _coord_features(can, 7)
    if cf is None:
        raise ValueError(f"Molecule {can} contains no nitrogen (N) atoms for 15N NMR prediction")
    feat, n_idxs = cf
    # GNN per-site shift
    n = m.GetNumAtoms()
    X = np.array([_atom_features(a) for a in m.GetAtoms()], dtype=np.float32)
    adj = np.eye(n, dtype=np.float32)
    for b in m.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        w = 1.5 if b.GetIsAromatic() else float(b.GetBondTypeAsDouble())
        adj[u, v] = w
        adj[v, u] = w
    adj = adj / np.maximum(adj.sum(1, keepdims=True), 1e-6)
    ranks = list(Chem.CanonicalRankAtoms(m, breakTies=False))
    groups = defaultdict(list)
    for idx in n_idxs:
        groups[ranks[idx]].append(idx)

    gnn = _lru_get("nmr15n_gnn", lambda: _init_gnn15())
    lgb_iupac = _lru_get("nmr15n_lgb", lambda: _load_lgb("mindspec_nmr_15N_iupac_lgb.txt"))
    m15 = _meta()["nmr_15N"]
    with torch.no_grad():
        raw_out = gnn(torch.tensor(X), torch.tensor(adj)) * m15["gnn_y_scale"] + m15["gnn_y_shift"]
    lgb_med = float(lgb_iupac.predict(feat[None, :])[0])
    sites = []
    for grp in groups.values():
        g_val = float(raw_out[grp].mean().item())
        # Standardize GNN output onto IUPAC liquid NH3 scale if negative CH3NO2 branch
        g_nh3 = g_val + 380.5 if g_val < -30.0 else g_val
        hyb = 0.65 * lgb_med + 0.35 * g_nh3
        sites.append({
            "atom_indices": grp,
            "shift_ppm_nh3": round(hyb, 2),
            "shift_ppm_ch3no2": round(hyb - 380.5, 2),
            "gnn_ppm": round(g_nh3, 2),
            "iupac_lgb_ppm": round(lgb_med, 2),
        })
    return {
        "task": "nmr.forward.15N",
        "smiles": can,
        "nucleus": "15N",
        "reference_scale": "IUPAC liquid NH3 (0 ppm); CH3NO2 = delta(NH3) - 380.5 ppm",
        "model": "MindSpec-15N (IUPAC-Standardized LightGBM + CompactShiftGNN)",
        "peaks_ppm": [s["shift_ppm_nh3"] for s in sites],
        "sites": sites,
    }


def _init_gnn15():
    net = CompactShiftGNN(32, 128)
    net.load_state_dict(_load_cpu_state("mindspec_nmr_15N_gnn.pt"))
    net.eval()
    return net


def _task_jcoupling(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    fp = _mol_fp_w1(can, 1024)
    def _load_j():
        st = _load_cpu_state("mindspec_jcoupling_1h_exp.pt")
        net = JResNetMLP(st["inp.0.weight"].shape[1], st["out.weight"].shape[0], st["inp.0.weight"].shape[0])
        net.load_state_dict(st)
        net.eval()
        return net
    net = _lru_get("jcoupling_1h", _load_j)
    with torch.no_grad():
        q = np.clip(net(torch.tensor(fp[None, :])).squeeze(0).numpy(), 0.2, 22.0)
    q_sorted = np.sort(q)
    # Count vicinal H-C-C-H pairs (3J_HH) and aromatic ortho/meta patterns
    ch = [a.GetIdx() for a in m.GetAtoms() if a.GetAtomicNum() == 6 and a.GetTotalNumHs() > 0]
    dmat = Chem.GetDistanceMatrix(m)
    vic_pairs = sum(1 for i in ch for j in ch if i < j and int(dmat[i, j]) == 1)
    arom_ortho = sum(1 for i in ch for j in ch if i < j and int(dmat[i, j]) == 1 and m.GetAtomWithIdx(i).GetIsAromatic() and m.GetAtomWithIdx(j).GetIsAromatic())
    return {
        "task": "nmr.forward.jcoupling",
        "smiles": can,
        "model": "MindSpec-JCoupling-ResNet (WanJuan Exp 1H Multiplet J-Spectrum)",
        "unit": "Hz",
        "j_quantiles_hz": {
            "j_min": round(float(q_sorted[0]), 2),
            "j_q25": round(float(q_sorted[1]), 2),
            "j_median": round(float(q_sorted[2]), 2),
            "j_q75": round(float(q_sorted[3]), 2),
            "j_max": round(float(q_sorted[4]), 2),
        },
        "vicinal_3j_hh_pairs": int(vic_pairs),
        "aromatic_ortho_pairs": int(arom_ortho),
        "benchmark_note": "Task #40B experimental 1H multiplet J-distribution (Q-MAE 1.44 Hz on WanJuan held-out test).",
    }


def _load_2d_gnn():
    net = DualShift2DGNN(32, 128)
    net.load_state_dict(_load_cpu_state("mindspec_2d_hmbc_cosy_gnn.pt"))
    net.eval()
    return net


def _hmbc_cosy_graph(m):
    n = m.GetNumAtoms()
    dmat = Chem.GetDistanceMatrix(m)
    X = np.array([_atom_features(a) for a in m.GetAtoms()], dtype=np.float32)
    adj = np.eye(n, dtype=np.float32)
    for b in m.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        adj[u, v] = 1.0
        adj[v, u] = 1.0
    adj = adj / np.maximum(adj.sum(1, keepdims=True), 1e-6)
    ranks = list(Chem.CanonicalRankAtoms(m, breakTies=False))
    c_atoms = [a.GetIdx() for a in m.GetAtoms() if a.GetAtomicNum() == 6]
    ch_atoms = [a.GetIdx() for a in m.GetAtoms() if a.GetAtomicNum() == 6 and a.GetTotalNumHs() > 0]
    hmbc_pairs = set()
    for hi in ch_atoms:
        for ci in c_atoms:
            d = int(dmat[hi, ci])
            if d in (1, 2):
                hmbc_pairs.add((ranks[hi], ranks[ci], hi, ci, d + 1))
    seen_rc, hmbc_uniq = set(), []
    for rh, rc, hi, ci, nbond in sorted(hmbc_pairs):
        if (rh, rc) not in seen_rc:
            seen_rc.add((rh, rc))
            hmbc_uniq.append((hi, ci, nbond))
    seen_hh, cosy_uniq = set(), []
    for hi in ch_atoms:
        for hj in ch_atoms:
            if hi < hj and int(dmat[hi, hj]) == 1:
                key = (min(ranks[hi], ranks[hj]), max(ranks[hi], ranks[hj]))
                if key not in seen_hh:
                    seen_hh.add(key)
                    cosy_uniq.append((hi, hj))
    return X, adj, hmbc_uniq, cosy_uniq


def _task_hmbc_forward(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    X, adj, hmbc_uniq, _ = _hmbc_cosy_graph(m)
    net = _lru_get("gnn_2d", _load_2d_gnn)
    with torch.no_grad():
        hp, cp = net(torch.tensor(X), torch.tensor(adj))
        hp, cp = hp.numpy(), cp.numpy()
    peaks = [
        {"h_ppm": round(float(hp[hi]), 2), "c_ppm": round(float(cp[ci]), 1), "h_atom_idx": int(hi), "c_atom_idx": int(ci), "j_bonds": f"{nb}J_CH"}
        for hi, ci, nb in hmbc_uniq
    ]
    return {
        "task": "nmr.hmbc.forward",
        "smiles": can,
        "model": "MindSpec-HMBC-GNN (170k params, public BMRB 2D experimental)",
        "num_correlations": len(peaks),
        "peaks": peaks[:80],
    }


def _task_cosy_forward(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    X, adj, _, cosy_uniq = _hmbc_cosy_graph(m)
    net = _lru_get("gnn_2d", _load_2d_gnn)
    with torch.no_grad():
        hp, _ = net(torch.tensor(X), torch.tensor(adj))
        hp = hp.numpy()
    peaks = []
    for a, b in cosy_uniq:
        h1, h2 = sorted([float(hp[a]), float(hp[b])])
        peaks.append({"h1_ppm": round(h1, 2), "h2_ppm": round(h2, 2), "atom1_idx": int(a), "atom2_idx": int(b), "coupling": "3J_HH"})
    return {
        "task": "nmr.cosy.forward",
        "smiles": can,
        "model": "MindSpec-2D-GNN (public BMRB COSY/TOCSY)",
        "num_cross_peaks": len(peaks),
        "peaks": peaks[:80],
    }


def _task_hsqc_retrieval(inp: dict[str, Any]) -> dict[str, Any]:
    raw_peaks = inp.get("peaks") or inp.get("hsqc_peaks") or []
    # The public hsqc_peaks array follows TransPeakNet's [13C, 1H] order.
    carbon_first = not inp.get("peaks")
    peaks = []
    for p in raw_peaks:
        if isinstance(p, dict):
            h = p.get("h") if "h" in p else p.get("h_ppm", p.get("H", p.get("dH")))
            c = p.get("c") if "c" in p else p.get("c_ppm", p.get("C", p.get("dC")))
            ct = p.get("ct") or p.get("carbon_type") or p.get("multiplicity") or ""
            if h is not None and c is not None:
                peaks.append({"h": float(h), "c": float(c), "ct": str(ct)})
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            h, c = float(p[0]), float(p[1])
            if carbon_first or (h > 20 and c <= 20):
                h, c = c, h
            peaks.append({"h": h, "c": c, "ct": str(p[2]) if len(p) > 2 else ""})
    if not peaks:
        raise ValueError("Provide 2D HSQC peaks as [{'h': 7.26, 'c': 128.5}, ...] or [[h, c], ...]")
    grid = np.zeros((24, 25), dtype=np.float32)
    h_vals, c_vals = [], []
    ct_cnt = np.zeros(4, dtype=np.float32)
    for p in peaks:
        h, c = p["h"], p["c"]
        h_vals.append(h); c_vals.append(c)
        hi = min(23, max(0, int(h / 0.5)))
        ci = min(24, max(0, int(c / 8.0)))
        grid[hi, ci] += 1.0
        for dh in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if (dh or dc) and 0 <= hi + dh < 24 and 0 <= ci + dc < 25:
                    grid[hi + dh, ci + dc] += 0.25
        ct = p["ct"].upper()
        if "CH3" in ct: ct_cnt[0] += 1
        elif "CH2" in ct: ct_cnt[1] += 1
        elif "CH" in ct: ct_cnt[2] += 1
        else: ct_cnt[3] += 1
    h_hist, _ = np.histogram(h_vals, bins=48, range=(0.0, 12.0))
    c_hist, _ = np.histogram(c_vals, bins=64, range=(0.0, 200.0))
    s_vec = np.concatenate([grid.ravel(), h_hist.astype(np.float32), c_hist.astype(np.float32), ct_cnt / 10.0, np.array([len(peaks) / 30.0], dtype=np.float32)]).astype(np.float32)
    s_vec = (s_vec / (np.linalg.norm(s_vec) + 1e-6)).astype(np.float32)

    def _load_ret2d():
        st = _load_cpu_state("mindspec_retrieve_2d_hsqc.pt")
        net = DualEncoder2D(st["s_enc.0.weight"].shape[1], st["m_enc.0.weight"].shape[1], 256)
        net.load_state_dict(st); net.eval()
        return net
    net = _lru_get("ret_2d_hsqc", _load_ret2d)
    top_k = max(1, min(20, int(inp.get("top_k", 10))))
    cands = inp.get("candidates")
    with torch.no_grad():
        se = F.normalize(net.s_enc(torch.tensor(s_vec[None, :])), dim=-1).numpy()[0]
        if cands and isinstance(cands, list):
            M = np.stack([_mol_fp_w1(str(s), 1024) for s in cands])
            me = F.normalize(net.m_enc(torch.tensor(M)), dim=-1).numpy()
            smis = [str(s) for s in cands]
            source = "user_candidates"
        else:
            gal, gmeta = _galleries()
            me = gal["hsqc_me"].astype(np.float32)
            smis = gmeta["hsqc_smiles"]
            source = f"HSQC-Atlas CC-BY-4.0 gallery ({len(smis)} compounds)"
    scores = me @ se
    order = np.argsort(-scores)[:top_k]
    ranked = [{"rank": r + 1, "smiles": smis[i], "score": round(float(scores[i]), 4)} for r, i in enumerate(order)]
    return {"task": "nmr.hsqc.retrieval", "model": "MindSpec-Retrieve-2D (HSQC-Atlas)", "gallery": source, "num_query_peaks": len(peaks), "top_k": ranked}


def _task_eims_forward(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    mw = rdMolDescriptors.CalcExactMolWt(m)
    feat = np.concatenate(_mol_morgan_maccs(can, 1024))
    net = _load_res_mlp("mindspec_eims_fwd.pt")
    mzs = np.arange(15, 515, dtype=np.float32)
    mask = (mzs <= mw + 5.0).astype(np.float32)
    with torch.no_grad():
        pred = (F.softplus(net(torch.tensor(feat[None, :]))).squeeze(0).numpy() ** 2) * mask
    mx = float(pred.max())
    if mx > 1e-8:
        pred = pred / mx
    order = np.argsort(-pred)
    peaks = [{"mz": int(mzs[i]), "intensity": round(float(pred[i]), 4)} for i in order if pred[i] >= 0.02][:35]
    return {
        "task": "ms.eims.forward",
        "smiles": can,
        "ionization": "70 eV EI (GC-MS)",
        "exact_mass": round(float(mw), 4),
        "model": "MindSpec-EIMS-Fwd (MassBank 70 eV GC-EI-MS)",
        "base_peak_mz": peaks[0]["mz"] if peaks else None,
        "peaks": peaks,
    }


def _task_eims_retrieval(inp: dict[str, Any]) -> dict[str, Any]:
    peaks = _parse_ms_peaks(inp.get("peaks"))
    if not peaks:
        raise ValueError("Provide 70 eV EI-MS peaks as [[mz, intensity], ...] or [{'mz': ..., 'intensity': ...}]")
    spec = _bin_peaks_1da(peaks, 15.0, 515.0)
    def _load_eiret():
        st = _load_cpu_state("mindspec_eims_ret.pt")
        net = ContrastiveDual(st["se.0.weight"].shape[1], st["me.0.weight"].shape[1], 256)
        net.load_state_dict(st); net.eval()
        return net
    net = _lru_get("eims_ret", _load_eiret)
    top_k = max(1, min(20, int(inp.get("top_k", 10))))
    cands = inp.get("candidates")
    with torch.no_grad():
        se = F.normalize(net.se(torch.tensor(np.sqrt(spec)[None, :])), dim=-1).numpy()[0]
        if cands and isinstance(cands, list):
            M = np.stack([np.concatenate(_mol_morgan_maccs(str(s), 1024)) for s in cands])
            me = F.normalize(net.me(torch.tensor(M)), dim=-1).numpy()
            smis = [str(s) for s in cands]
            source = "user_candidates"
        else:
            gal, gmeta = _galleries()
            me = gal["eims_me"].astype(np.float32)
            smis = gmeta["eims_smiles"]
            source = f"MassBank 70 eV GC-EI gallery ({len(smis)} compounds)"
    scores = me @ se
    order = np.argsort(-scores)[:top_k]
    ranked = [{"rank": r + 1, "smiles": smis[i], "score": round(float(scores[i]), 4)} for r, i in enumerate(order)]
    return {"task": "ms.eims.retrieval", "model": "MindSpec-EIMS-Ret (MassBank 70 eV)", "gallery": source, "num_query_peaks": len(peaks), "top_k": ranked}


def _predict_ms_fp_probs(peaks, parent_mass, adduct="[M+H]+", instrument="Orbitrap") -> np.ndarray:
    x = _bin_peaks_multiscale(peaks, parent_mass, adduct=adduct, instrument=instrument)
    net = _load_res_mlp("mindspec_ms_fp.pt")
    with torch.no_grad():
        probs = torch.sigmoid(net(torch.tensor(x[None, :]))).squeeze(0).numpy()
    return probs


def _task_ms_fingerprint(inp: dict[str, Any]) -> dict[str, Any]:
    peaks = _parse_ms_peaks(inp.get("peaks"))
    if not peaks:
        raise ValueError("Provide MS/MS peaks as [[mz, intensity], ...] or [{'mz': ..., 'intensity': ...}]")
    pm = inp.get("parent_mass") or inp.get("precursor_mz") or max(p[0] for p in peaks)
    adduct = str(inp.get("adduct") or "[M+H]+")
    instrument = str(inp.get("instrument") or "Orbitrap")
    probs = _predict_ms_fp_probs(peaks, pm, adduct, instrument)
    morgan = probs[:1024]
    maccs = probs[1024:]
    top_subs = []
    for idx in np.argsort(-maccs):
        p_val = float(maccs[idx])
        if p_val < 0.45:
            break
        if int(idx) in MACCS_NAMES:
            top_subs.append({"maccs_key": int(idx), "substructure": MACCS_NAMES[int(idx)], "probability": round(p_val, 4)})
        if len(top_subs) >= 18:
            break
    active_morgan = [int(i) for i in np.where(morgan >= 0.5)[0]]
    return {
        "task": "ms.fingerprint.predict",
        "model": "MindSpec-MS-FP (6.34M, MassSpecGym Official Split, MACCS AUROC 0.705)",
        "parent_mass": round(float(pm), 4),
        "adduct": adduct,
        "instrument": instrument,
        "predicted_substructures": top_subs,
        "active_morgan_bits_count": len(active_morgan),
        "top_morgan_bits": active_morgan[:30],
    }


def _task_ms_retrieval_ultrams(inp: dict[str, Any]) -> dict[str, Any]:
    peaks = _parse_ms_peaks(inp.get("peaks"))
    if not peaks:
        raise ValueError("Provide MS/MS peaks as [[mz, intensity], ...] for spectral library search")
    pm = inp.get("parent_mass") or inp.get("precursor_mz")
    adduct = str(inp.get("adduct") or "[M+H]+")
    instrument = str(inp.get("instrument") or "Orbitrap")
    mass_tol = float(inp.get("mass_tolerance_da", 1.0))
    top_k = max(1, min(20, int(inp.get("top_k", 10))))
    probs = _predict_ms_fp_probs(peaks, pm, adduct, instrument)
    pn = probs / (np.linalg.norm(probs) + 1e-8)

    cands = inp.get("candidates")
    if cands and isinstance(cands, list):
        C = np.stack([np.concatenate(_mol_morgan_maccs(str(s), 1024)[:2]) for s in cands])
        Cn = C / (np.linalg.norm(C, axis=1, keepdims=True) + 1e-8)
        scores = Cn @ pn
        order = np.argsort(-scores)[:top_k]
        ranked = [{"rank": r + 1, "smiles": str(cands[i]), "score": round(float(scores[i]), 4)} for r, i in enumerate(order)]
        source = "user_candidates"
    else:
        gal, gmeta = _galleries()
        bits = np.unpackbits(gal["ms_fp_bits"], axis=1)[:, :1191].astype(np.float32)
        mws = gal["ms_fp_mw"]
        smis = gmeta["ms_fp_smiles"]
        forms = gmeta["ms_fp_formulas"]
        if pm is not None and float(pm) > 10:
            pm_f = float(pm)
            mask = (np.abs(mws - pm_f) <= mass_tol) | (np.abs(mws + 1.00728 - pm_f) <= mass_tol) | (np.abs(mws - 1.00728 - pm_f) <= mass_tol)
            idxs = np.where(mask)[0]
            if len(idxs) < 5:
                idxs = np.argsort(np.abs(mws - pm_f))[:50]
        else:
            idxs = np.arange(len(smis))
        sub = bits[idxs]
        sub_n = sub / (np.linalg.norm(sub, axis=1, keepdims=True) + 1e-8)
        sc = sub_n @ pn
        ord_sub = np.argsort(-sc)[:top_k]
        ranked = [
            {"rank": r + 1, "smiles": smis[idxs[j]], "formula": forms[idxs[j]], "parent_mass": round(float(mws[idxs[j]]), 4), "score": round(float(sc[j]), 4)}
            for r, j in enumerate(ord_sub)
        ]
        source = f"MassSpecGym MS/MS gallery ({len(smis)} compounds, matched pool={len(idxs)})"
    return {
        "task": "ms.retrieval.ultrams",
        "model": "MindSpec Dual-Polarity MS/MS Spec2FP Search",
        "adduct": adduct,
        "instrument": instrument,
        "gallery": source,
        "top_k": ranked,
    }


def _task_ms_denovo(inp: dict[str, Any]) -> dict[str, Any]:
    peaks = _parse_ms_peaks(inp.get("peaks"))
    if not peaks:
        raise ValueError("Provide MS/MS peaks as [[mz, intensity], ...] for de novo SMILES generation")
    pm = float(inp.get("parent_mass") or inp.get("precursor_mz") or max(p[0] for p in peaks))
    adduct = str(inp.get("adduct") or "[M+H]+")
    formula = str(inp.get("formula") or "").strip()
    n_samples = max(1, min(8, int(inp.get("num_candidates", 5))))

    def _load_denovo():
        ck = _load_cpu_state("mindspec_ms_denovo.pt")
        itos = ck["itos"]
        model = Spectral2SmilesTransformer(len(itos), d_model=256, nhead=8, enc_layers=4, dec_layers=4, max_len=100)
        model.load_state_dict(ck["state"])
        model.eval()
        return model, itos
    model, itos = _lru_get("ms_denovo", _load_denovo)
    BOS, EOS = 1, 2
    MAX_P = 48
    pf = np.zeros((1, MAX_P, 5), dtype=np.float32)
    pp = np.ones((1, MAX_P), dtype=bool)
    add_f = 1.0 if "Na" in adduct else 0.0
    for j, (mz, inten) in enumerate(peaks[:MAX_P]):
        nl = max(0.0, pm + 1.007 - mz)
        pf[0, j] = [mz / 1000.0, math.log1p(mz) / 8.0, math.sqrt(max(0.0, inten)), nl / 1000.0, add_f]
        pp[0, j] = False
    if pp[0].all():
        pp[0, 0] = False
    elems9 = ["C", "H", "N", "O", "S", "P", "F", "Cl", "Br"]
    cv = np.zeros((1, 11), dtype=np.float32)
    cv[0, 9] = pm / 500.0
    if formula:
        cv[0, 10] = 1.0
        for el, cnt in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
            if el in elems9:
                cv[0, elems9.index(el)] = float(int(cnt) if cnt else 1) / 30.0

    cands = []
    seen = set()
    torch.manual_seed(42)
    with torch.no_grad():
        mem, mem_pad = model.encode(torch.tensor(pf), torch.tensor(pp), torch.tensor(cv))
        for k_idx in range(n_samples):
            temp = 0.0 if k_idx == 0 else 0.75
            ys = torch.tensor([[BOS]], dtype=torch.long)
            for _ in range(96):
                T = ys.size(1)
                pos = torch.arange(T).unsqueeze(0)
                x = model.tok_emb(ys) + model.pos_emb(pos)
                causal = nn.Transformer.generate_square_subsequent_mask(T)
                dec = model.decoder(x, mem, tgt_mask=causal, memory_key_padding_mask=mem_pad)
                logits = model.lm_head(dec[:, -1, :])
                if temp == 0.0:
                    nxt = logits.argmax(dim=-1, keepdim=True)
                else:
                    probs = F.softmax(logits / temp, dim=-1)
                    nxt = torch.multinomial(probs, 1)
                ys = torch.cat([ys, nxt], dim=1)
                if int(nxt.item()) == EOS:
                    break
            toks = [itos[t] for t in ys[0, 1:].tolist() if t not in (0, BOS, EOS)]
            smi = "".join(toks)
            mol = Chem.MolFromSmiles(smi) if smi else None
            can = Chem.MolToSmiles(mol, canonical=True) if mol is not None else smi
            if can not in seen:
                seen.add(can)
                cands.append({
                    "smiles": can,
                    "valid": mol is not None,
                    "formula": rdMolDescriptors.CalcMolFormula(mol) if mol is not None else None,
                    "exact_mass": round(rdMolDescriptors.CalcExactMolWt(mol), 4) if mol is not None else None,
                    "mode": "greedy" if k_idx == 0 else f"sample_{k_idx}",
                })
    return {
        "task": "ms.generation.denovo",
        "model": "MindSpec-MS-Gen (7.56M Peak-Transformer, MassSpecGym Official Split)",
        "conditioned_formula": formula or None,
        "parent_mass": round(pm, 4),
        "candidates": cands,
    }


def _task_ms_xinst(inp: dict[str, Any]) -> dict[str, Any]:
    peaks = _parse_ms_peaks(inp.get("peaks"))
    if not peaks:
        raise ValueError("Provide MS/MS peaks as [[mz, intensity], ...] for cross-instrument transfer")
    src = str(inp.get("source_instrument") or inp.get("from_instrument") or "QTOF").strip().lower()
    tgt = str(inp.get("target_instrument") or inp.get("to_instrument") or ("Orbitrap" if "qtof" in src else "QTOF")).strip().lower()
    if "qtof" in src and "orb" in tgt:
        tag, direction = "qtof2orb", "QTOF -> Orbitrap"
    elif "orb" in src and "qtof" in tgt:
        tag, direction = "orb2qtof", "Orbitrap -> QTOF"
    else:
        tag, direction = ("qtof2orb", "QTOF -> Orbitrap") if "qtof" in src else ("orb2qtof", "Orbitrap -> QTOF")
    spec = _bin_peaks_1da(peaks, 20.0, 520.0)
    xb = torch.tensor(np.sqrt(spec)[None, :], dtype=torch.float32)
    net = _load_res_mlp(f"mindspec_xinst_{tag}.pt")
    with torch.no_grad():
        out = (F.relu(xb + 0.5 * net(xb)).squeeze(0).numpy()) ** 2
    mx = float(out.max())
    if mx > 1e-8:
        out = out / mx
    mzs = np.arange(20, 520)
    order = np.argsort(-out)
    t_peaks = [{"mz": int(mzs[i]), "intensity": round(float(out[i]), 4)} for i in order if out[i] >= 0.02][:35]
    cos_raw_trans = float(np.dot(spec, out) / (np.linalg.norm(spec) * np.linalg.norm(out) + 1e-8))
    return {
        "task": "ms.transfer.cross_instrument",
        "direction": direction,
        "model": f"MindSpec-MS-XInst ({tag})",
        "input_vs_transferred_cosine": round(cos_raw_trans, 4),
        "transferred_peaks": t_peaks,
    }


def _magma_value(value):
    """MAGMa marks unmatched peaks with NaN masses and infinite errors."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return round(value, 4) if math.isfinite(value) else None
    if isinstance(value, (list, tuple, set, np.ndarray)):
        return [_magma_value(item) for item in list(value)[:20]]
    return value if isinstance(value, (int, str, bool)) else None


def _task_magma(inp: dict[str, Any]) -> dict[str, Any]:
    _, can = _req_mol(inp.get("smiles", ""))
    peaks = _parse_ms_peaks(inp.get("peaks"))
    if not peaks:
        raise ValueError("Provide MS/MS peaks as [[mz, intensity], ...] (or call ms.forward.glacier first) for MAGMa substructure annotation")
    adduct = str(inp.get("adduct") or "[M+H]+")
    ppm = float(inp.get("ppm_threshold", 15.0))
    if str(MAGMA_ROOT) not in sys.path:
        sys.path.insert(0, str(MAGMA_ROOT))
    from fragments.magma.op.Magma4MassSpecGYm import run_magma
    mzs = np.array([p[0] for p in peaks[:30]], dtype=np.float64)
    ints = np.array([p[1] for p in peaks[:30]], dtype=np.float64)
    engine, df = run_magma(can, mzs, ints, ppm_threshold=ppm, adduct=adduct, max_tree_depth=3, max_broken_bonds=5, verbose=False)
    annotated = []
    if df is not None and len(df) > 0:
        for _, row in df.head(25).iterrows():
            annotated.append({col: _magma_value(row[col]) for col in df.columns})
    return {
        "task": "ms.annotation.magma",
        "smiles": can,
        "adduct": adduct,
        "ppm_threshold": ppm,
        "model": "MAGMa v8 Substructure Fragmentation Tree",
        "num_input_peaks": len(mzs),
        "num_annotated_peaks": sum((row.get("n_matches") or 0) > 0 for row in annotated),
        "annotations": annotated,
    }


def _task_multispec_formula(inp: dict[str, Any]) -> dict[str, Any]:
    h_sh = _float_list(inp.get("h_shifts") or inp.get("peaks_1h") or inp.get("nmr_h"))
    c_sh = _float_list(inp.get("c_shifts") or inp.get("peaks_13c") or inp.get("nmr_c"))
    mz = inp.get("measured_mz") or inp.get("exact_mass") or inp.get("precursor_mz") or inp.get("mz")
    ms_type = str(inp.get("ms_type") or "HRMS")
    if not h_sh and not c_sh and mz is None:
        raise ValueError("Provide at least h_shifts, c_shifts, and/or measured_mz")
    hv = _nmr_h_vec(h_sh)
    cv = _nmr_c_vec(c_sh)
    has_mz = mz is not None
    if has_mz:
        zv = _mz_vec(float(mz), ms_type)
        x = np.concatenate([hv, cv, zv])
        ckpt_name = "mindspec_formula_joint_nmr_mz.pt"
    else:
        x = np.concatenate([hv, cv])
        ckpt_name = "mindspec_formula_nmr_only.pt"

    def _load_fnet():
        st = _load_cpu_state(ckpt_name)
        net = FormulaPredictorNet(st["net.0.weight"].shape[1], 10, st["net.0.weight"].shape[0])
        net.load_state_dict(st); net.eval()
        return net
    net = _lru_get(f"fnet:{ckpt_name}", _load_fnet)
    with torch.no_grad():
        pred_counts = net(torch.tensor(x[None, :])).squeeze(0).numpy()

    gal, gmeta = _galleries()
    f_names = gmeta["f_names"]
    f_masses = gal["f_masses"]
    f_vecs = gal["f_vecs"]
    adduct_shifts = np.array([0.0, 1.00728, -1.00728, 22.98922])
    top_k = max(1, min(15, int(inp.get("top_k", 10))))
    if has_mz:
        mz_f = float(mz)
        tol = float(inp.get("mass_tolerance_da", 0.05 if "hrms" in ms_type.lower() else 0.5))
        m_dist = np.min(np.abs(f_masses[:, None] + adduct_shifts[None, :] - mz_f), axis=1)
        cands = np.where(m_dist <= tol)[0]
        if len(cands) < 10:
            cands = np.argsort(m_dist)[:50]
    else:
        cands = np.arange(len(f_names))
        m_dist = np.zeros(len(f_names))
        tol = 0.5
    diff = np.abs(f_vecs[cands] - pred_counts[None, :])
    w = np.array([1.5, 0.5, 2.0, 1.8, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5])
    sc = (diff * w[None, :]).sum(axis=1)
    if has_mz:
        sc = sc + 5.0 * (m_dist[cands] / max(tol, 0.01))
    order = np.argsort(sc)[:top_k]
    ranked = [
        {"rank": r + 1, "formula": f_names[cands[i]], "exact_mass": round(float(f_masses[cands[i]]), 4), "score_loss": round(float(sc[i]), 3)}
        for r, i in enumerate(order)
    ]
    return {
        "task": "multispectral.formula",
        "model": "MindSpec-FormulaNet (Joint 1H+13C+m/z)" if has_mz else "MindSpec-FormulaNet (NMR-only)",
        "predicted_element_counts": {el: round(float(pred_counts[i]), 2) for i, el in enumerate(ELEMS_F) if pred_counts[i] >= 0.25 or el in ("C", "H", "N", "O")},
        "top_k_formulas": ranked,
    }


def _task_multispec_elucidate(inp: dict[str, Any]) -> dict[str, Any]:
    h_sh = _float_list(inp.get("h_shifts") or inp.get("peaks_1h") or inp.get("nmr_h"))
    c_sh = _float_list(inp.get("c_shifts") or inp.get("peaks_13c") or inp.get("nmr_c"))
    mz = inp.get("measured_mz") or inp.get("exact_mass") or inp.get("precursor_mz") or inp.get("mz")
    ms_type = str(inp.get("ms_type") or "HRMS")
    if not h_sh and not c_sh:
        raise ValueError("Provide experimental 1H shifts ('h_shifts') and/or 13C shifts ('c_shifts') for multi-spectrum elucidation")
    hv = _nmr_h_vec(h_sh)
    cv = _nmr_c_vec(c_sh)
    has_h, has_c, has_mz = bool(h_sh), bool(c_sh), (mz is not None)
    if has_h and has_c and has_mz:
        ckpt_name = "mindspec_elucidate_1h_13c_mz.pt"
        s_vec = np.concatenate([hv, cv, _mz_vec(float(mz), ms_type)])
        mode = "1H + 13C + exact m/z"
    elif has_h and has_c:
        ckpt_name = "mindspec_elucidate_1h_13c.pt"
        s_vec = np.concatenate([hv, cv])
        mode = "1H + 13C"
    elif has_c:
        ckpt_name = "mindspec_elucidate_13c_only.pt"
        s_vec = cv
        mode = "13C only"
    else:
        ckpt_name = "mindspec_elucidate_1h_only.pt"
        s_vec = hv
        mode = "1H only"

    def _load_eluc():
        st = _load_cpu_state(ckpt_name)
        net = MultiSpecDualEncoder(st["s_enc.0.weight"].shape[1], st["m_enc.0.weight"].shape[1], 256)
        net.load_state_dict(st); net.eval()
        return net
    net = _lru_get(f"eluc:{ckpt_name}", _load_eluc)

    def _load_fwdv():
        st = _load_cpu_state("mindspec_elucidate_fwd_verifier.pt")
        v = ForwardNMRVerifier(st["net.0.weight"].shape[1], st["net.7.weight"].shape[0], 512)
        v.load_state_dict(st); v.eval()
        return v
    fwd_v = _lru_get("eluc_fwd_v", _load_fwdv)

    hc_q = np.concatenate([hv, cv])
    hc_q_n = hc_q / (np.linalg.norm(hc_q) + 1e-8)
    top_k = max(1, min(20, int(inp.get("top_k", 10))))
    cands = inp.get("candidates")
    adduct_shifts = np.array([0.0, 1.00728, -1.00728, 22.98922])

    with torch.no_grad():
        se = F.normalize(net.s_enc(torch.tensor(s_vec[None, :])), dim=-1).numpy()[0]
        if cands and isinstance(cands, list):
            M = np.stack([_mol_vec_eluc(str(s)) for s in cands])
            me = F.normalize(net.m_enc(torch.tensor(M)), dim=-1).numpy()
            fwd_g = F.normalize(fwd_v(torch.tensor(M)), dim=-1).numpy()
            smis = [str(s) for s in cands]
            mws = np.array([rdMolDescriptors.CalcExactMolWt(Chem.MolFromSmiles(s)) if Chem.MolFromSmiles(s) else 0.0 for s in smis])
            forms = [rdMolDescriptors.CalcMolFormula(Chem.MolFromSmiles(s)) if Chem.MolFromSmiles(s) else "" for s in smis]
            source = "user_candidates"
        else:
            gal, gmeta = _galleries()
            if ckpt_name == "mindspec_elucidate_1h_13c_mz.pt":
                me = gal["eluc_me"].astype(np.float32)
            else:
                # Re-embed gallery with chosen modality encoder if not 1h_13c_mz
                smis_tmp = gmeta["eluc_smiles"]
                M = np.stack([_mol_vec_eluc(s) for s in smis_tmp])
                me = F.normalize(net.m_enc(torch.tensor(M)), dim=-1).numpy()
            fwd_g = gal["eluc_fwd"].astype(np.float32)
            mws = gal["eluc_mw"].astype(np.float64)
            smis = gmeta["eluc_smiles"]
            forms = gmeta["eluc_formulas"]
            source = f"WanJuan Paired 1H+13C+m/z gallery ({len(smis)} unseen compounds)"
    sim_dual = me @ se
    sim_fwd = fwd_g @ hc_q_n
    if has_mz:
        mass_err = np.min(np.abs(mws[:, None] + adduct_shifts[None, :] - float(mz)), axis=1)
        mass_bonus = np.exp(-mass_err / 1.5)
        total = 0.65 * sim_dual + 0.25 * sim_fwd + 0.80 * mass_bonus
    else:
        mass_err = np.zeros(len(smis))
        total = 0.72 * sim_dual + 0.28 * sim_fwd
    order = np.argsort(-total)[:top_k]
    ranked = [
        {
            "rank": r + 1, "smiles": smis[i], "formula": forms[i],
            "exact_mass": round(float(mws[i]), 4),
            "total_score": round(float(total[i]), 4),
            "contrastive_sim": round(float(sim_dual[i]), 4),
            "forward_verify_sim": round(float(sim_fwd[i]), 4),
            **({"min_adduct_mass_err_da": round(float(mass_err[i]), 4)} if has_mz else {}),
        }
        for r, i in enumerate(order)
    ]
    return {
        "task": "multispectral.elucidate",
        "model": "MindSpec-Elucidate (Joint Contrastive + Forward Verifier + Exact-Mass Rerank; 79.7% Top-1)",
        "modalities_used": mode,
        "gallery": source,
        "top_k": ranked,
    }


def _task_nmr_m2s(view: str, inp: dict[str, Any]) -> dict[str, Any]:
    _, can = _req_mol(inp.get("smiles", ""))
    ckpt_map = {
        "h": "mindspec_elucidate_1h_only.pt",
        "c": "mindspec_elucidate_13c_only.pt",
        "hc": "mindspec_elucidate_1h_13c.pt",
    }
    ckpt_name = ckpt_map[view]
    def _load_eluc():
        st = _load_cpu_state(ckpt_name)
        net = MultiSpecDualEncoder(st["s_enc.0.weight"].shape[1], st["m_enc.0.weight"].shape[1], 256)
        net.load_state_dict(st); net.eval()
        return net
    net = _lru_get(f"eluc:{ckpt_name}", _load_eluc)
    mv = _mol_vec_eluc(can)
    top_k = max(1, min(20, int(inp.get("top_k", 5))))
    cands = inp.get("candidates")

    def _spec_vec(cand):
        h_s = _float_list(cand.get("h_shifts") or cand.get("h_nmr") or cand.get("peaks_1h") or cand.get("1H"))
        c_s = _float_list(cand.get("c_shifts") or cand.get("c_nmr") or cand.get("peaks_13c") or cand.get("13C"))
        if view == "h":
            return _nmr_h_vec(h_s)
        if view == "c":
            return _nmr_c_vec(c_s)
        return np.concatenate([_nmr_h_vec(h_s), _nmr_c_vec(c_s)]).astype(np.float32)

    with torch.no_grad():
        me = F.normalize(net.m_enc(torch.tensor(mv[None, :], dtype=torch.float32)), dim=-1).numpy()[0]
        if cands and isinstance(cands, list) and all(isinstance(c, dict) for c in cands):
            S = np.stack([_spec_vec(c) for c in cands])
            se = F.normalize(net.s_enc(torch.tensor(S, dtype=torch.float32)), dim=-1).numpy()
            scores = se @ me
            order = np.argsort(-scores)[:top_k]
            ranked = [{"rank": r + 1, "candidate_index": int(i), "score": round(float(scores[i]), 4), "candidate": cands[i]} for r, i in enumerate(order)]
            source = f"user candidate spectra ({len(cands)})"
        else:
            # Rank against WanJuan experimental forward-verified spectral gallery
            gal, gmeta = _galleries()
            fwd_g = gal["eluc_fwd"].astype(np.float32)  # (N, 358) = [128 H, 230 C]
            if view == "h":
                S_gal = fwd_g[:, :128]
            elif view == "c":
                S_gal = fwd_g[:, 128:]
            else:
                S_gal = fwd_g
            se = F.normalize(net.s_enc(torch.tensor(S_gal, dtype=torch.float32)), dim=-1).numpy()
            scores = se @ me
            order = np.argsort(-scores)[:top_k]
            smis = gmeta["eluc_smiles"]
            forms = gmeta["eluc_formulas"]
            ranked = [{"rank": r + 1, "reference_smiles": smis[i], "formula": forms[i], "score": round(float(scores[i]), 4)} for r, i in enumerate(order)]
            source = f"WanJuan experimental NMR reference spectra ({len(smis)})"
    return {
        "task": f"nmr.retrieval.{view}.m2s",
        "smiles": can,
        "direction": "molecule -> spectrum (M2S)",
        "channel": view.upper(),
        "model": f"MindSpec-Retrieve-NMR-M2S ({ckpt_name})",
        "gallery": source,
        "top_k": ranked,
    }


def _task_exp_ir_forward(inp: dict[str, Any]) -> dict[str, Any]:
    _, can = _req_mol(inp.get("smiles", ""))
    feat = _mol_fp_w2(can, 1024)
    net = _load_res_mlp("mindspec_exp_ir_fwd.pt")
    grid = np.linspace(400.0, 4000.0, 181, dtype=np.float32)
    with torch.no_grad():
        prof = torch.sigmoid(net(torch.tensor(feat[None, :]))).squeeze(0).numpy()
    pks_idx, _ = find_peaks(prof, height=0.22, distance=2)
    if len(pks_idx) == 0:
        pks_idx = np.array([int(np.argmax(prof))])
    bands = sorted(
        [{"wavenumber_cm1": round(float(grid[i]), 1), "intensity": round(float(prof[i]), 3), "assignment_region": _ir_band_label(float(grid[i]))} for i in pks_idx],
        key=lambda x: -x["intensity"],
    )
    return {
        "task": "vibrational.exp_ir.forward",
        "smiles": can,
        "model": "MindSpec-Exp-IR-Net (WanJuan Experimental Patent IR, Cos 0.771)",
        "wavenumber_range_cm1": [400.0, 4000.0],
        "peaks_cm1": [b["wavenumber_cm1"] for b in bands[:20]],
        "major_bands": bands[:20],
    }


def _task_exp_ir_retrieval(inp: dict[str, Any]) -> dict[str, Any]:
    peaks_cm1 = _float_list(inp.get("peaks_cm1") or inp.get("peaks") or inp.get("wavenumbers"))
    if not peaks_cm1:
        raise ValueError("Provide experimental IR peak wavenumbers (cm^-1) in 'peaks_cm1', e.g. [1715, 1605, 1245, 760]")
    grid = np.linspace(400.0, 4000.0, 181, dtype=np.float32)
    prof = _peaks_to_lorentzian(peaks_cm1, grid, 25.0)
    def _load_ir_ret():
        st = _load_cpu_state("mindspec_exp_ir_ret.pt")
        net = ContrastiveDual(st["se.0.weight"].shape[1], st["me.0.weight"].shape[1], 256)
        net.load_state_dict(st); net.eval()
        return net
    net = _lru_get("exp_ir_ret", _load_ir_ret)
    top_k = max(1, min(20, int(inp.get("top_k", 10))))
    cands = inp.get("candidates")
    with torch.no_grad():
        se = F.normalize(net.se(torch.tensor(prof[None, :])), dim=-1).numpy()[0]
        if cands and isinstance(cands, list):
            M = np.stack([_mol_fp_w2(str(s), 1024) for s in cands])
            me = F.normalize(net.me(torch.tensor(M)), dim=-1).numpy()
            smis = [str(s) for s in cands]
            source = "user_candidates"
        else:
            gal, gmeta = _galleries()
            me = gal["exp_ir_me"].astype(np.float32)
            smis = gmeta["exp_ir_smiles"]
            source = f"WanJuan Experimental Patent IR gallery ({len(smis)} compounds)"
    scores = me @ se
    order = np.argsort(-scores)[:top_k]
    ranked = [{"rank": r + 1, "smiles": smis[i], "score": round(float(scores[i]), 4)} for r, i in enumerate(order)]
    return {"task": "vibrational.exp_ir.retrieval", "model": "MindSpec-Exp-IR-Ret (WanJuan Patent IR)", "gallery": source, "query_peaks_cm1": peaks_cm1[:25], "top_k": ranked}


def _task_exp_raman_forward(inp: dict[str, Any]) -> dict[str, Any]:
    _, can = _req_mol(inp.get("smiles", ""))
    feat = _mol_fp_w2(can, 512)
    dat = _lru_get("exp_raman_ridge", lambda: dict(np.load(SERVE_DIR / "mindspec_exp_raman_ridge.npz")))
    z = (feat - dat["mu_x"]) / dat["sd_x"]
    prof = np.clip(z @ dat["W"] + dat["y_mu"], 0.0, 1.5)
    grid = dat["grid"]
    pks_idx, _ = find_peaks(prof, height=0.20, distance=2)
    if len(pks_idx) == 0:
        pks_idx = np.array([int(np.argmax(prof))])
    bands = sorted(
        [{"raman_shift_cm1": round(float(grid[i]), 1), "intensity": round(float(prof[i]), 3)} for i in pks_idx],
        key=lambda x: -x["intensity"],
    )
    return {
        "task": "vibrational.exp_raman.forward",
        "smiles": can,
        "model": "MindSpec-Exp-Raman-Pilot (WanJuan Exp Raman Ridge, N=35 sparse pilot)",
        "raman_shift_range_cm1": [100.0, 3500.0],
        "peaks_cm1": [b["raman_shift_cm1"] for b in bands[:15]],
        "major_bands": bands[:15],
        "note": "Experimental Raman pilot trained on 35 qualified WanJuan patent Raman spectra; for high-precision harmonic Raman intensities also consult vibrational.forward (Equiformer-v3).",
    }


def _task_nist_ir_calibrate(inp: dict[str, Any]) -> dict[str, Any]:
    ir = inp.get("ir")
    if not (isinstance(ir, list) and len(ir) == 1024):
        raise ValueError("vibrational.ir.nist_calibrate requires a 1024-point DFT IR array (or pass 'smiles' so MindSpec auto-generates it via Equiformer-v3)")
    arr = np.asarray(ir, dtype=np.float32).reshape(1024)
    if not np.isfinite(arr).all():
        raise ValueError("Input IR spectrum contains non-finite values")
    arr = arr / (np.linalg.norm(arr) + 1e-8)
    dat = _lru_get("nist_ir_adapter", lambda: dict(np.load(SERVE_DIR / "mindspec_nist_ir_adapter.npz")))
    grid = np.linspace(400.0, 4000.0, 1024, dtype=np.float32)
    sf = float(dat["scale_factor"])
    scaled = np.interp(grid, grid * sf, arr, left=0.0, right=0.0)
    z = (scaled - dat["mu_x"]) / dat["sd_x"]
    cal = np.clip(z @ dat["W"] + dat["y_mu"], 0.0, None)
    if cal.max() > 1e-8:
        cal = cal / cal.max()
    pks_idx, _ = find_peaks(cal, height=0.18, distance=8)
    if len(pks_idx) == 0:
        pks_idx = np.array([int(np.argmax(cal))])
    bands = sorted(
        [{"wavenumber_cm1": round(float(grid[i]), 1), "rel_absorbance": round(float(cal[i]), 3), "region": _ir_band_label(float(grid[i]))} for i in pks_idx],
        key=lambda x: -x["rel_absorbance"],
    )
    return {
        "task": "vibrational.ir.nist_calibrate",
        "smiles": inp.get("smiles"),
        "model": "MindSpec NIST IR Domain Adapter (0.965x harmonic scaling + 1024x1024 L2 Ridge)",
        "calibration_benchmark": "NIST Chemistry WebBook held-out Cos 0.39 -> 0.84",
        "major_calibrated_bands": bands[:20],
        "calibrated_peaks_cm1": [b["wavenumber_cm1"] for b in bands[:20]],
        "spectrum_source": inp.get("spectrum_source", "provided_ir"),
    }


def _task_dipole(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    feat = _mol_fp_w2(can, 512)
    model = _lru_get("dipole_lgb", lambda: _load_lgb("mindspec_dipole_lgb.txt"))
    mu_d = max(0.0, float(model.predict(feat[None, :])[0]))
    return {
        "task": "vibrational.dipole",
        "smiles": can,
        "dipole_moment_debye": round(mu_d, 3),
        "unit": "Debye (D)",
        "model": "MindSpec-Prop-Dipole (QM9S B3LYP/def2-TZVP LightGBM, Val MAE 0.76 D)",
        "tpsa_a2": round(float(Descriptors.TPSA(m)), 2),
    }


def _task_polarizability(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    feat = _mol_fp_w2(can, 512)
    model = _lru_get("polar_lgb", lambda: _load_lgb("mindspec_polarizability_lgb.txt"))
    alpha_a3 = max(0.1, float(model.predict(feat[None, :])[0]))
    return {
        "task": "vibrational.polarizability",
        "smiles": can,
        "isotropic_polarizability_a3": round(alpha_a3, 3),
        "isotropic_polarizability_bohr3": round(alpha_a3 / 0.14818471, 2),
        "unit": "Å³ (and Bohr³)",
        "model": "MindSpec-Prop-Polarizability (QM9S B3LYP/def2-TZVP LightGBM, Val MAE 0.18 Å³)",
        "molar_refractivity": round(float(Descriptors.MolMR(m)), 2),
    }


def _task_uvvis_forward(inp: dict[str, Any]) -> dict[str, Any]:
    _, can = _req_mol(inp.get("smiles", ""))
    solvent = str(inp.get("solvent") or "").strip().lower()
    fp = _mol_fp_w2(can, 1024)
    # 50A: TD-DFT UV-Vis full spectrum
    net_dft = _load_res_mlp("mindspec_uvvis_qm9s_fwd.pt")
    grid_ev = np.array(_meta()["qm9s_uvvis_grid_ev"], dtype=np.float32)
    with torch.no_grad():
        spec = torch.sigmoid(net_dft(torch.tensor(fp[None, :]))).squeeze(0).numpy()
    pks_idx, _ = find_peaks(spec, height=0.20, distance=3)
    if len(pks_idx) == 0:
        pks_idx = np.array([int(np.argmax(spec))])
    dft_bands = sorted(
        [{"energy_ev": round(float(grid_ev[i]), 2), "wavelength_nm": round(1239.84 / max(float(grid_ev[i]), 0.5), 1), "rel_intensity": round(float(spec[i]), 3)} for i in pks_idx],
        key=lambda x: -x["rel_intensity"],
    )
    # 50B: Experimental solvent-conditioned lambda_max (nm)
    uv_meta = _meta()["exp_uvvis"]
    top_solv = uv_meta["top_solv"]
    smap = {k: i for i, k in enumerate(top_solv)}
    soh = np.zeros(len(top_solv) + 1, dtype=np.float32)
    soh[smap.get(solvent, len(top_solv))] = 1.0
    x_exp = np.concatenate([fp, soh])
    net_exp = _load_res_mlp("mindspec_exp_uvvis_lmax.pt")
    with torch.no_grad():
        lmax_nm = float(net_exp(torch.tensor(x_exp[None, :])).item() * uv_meta["ys"] + uv_meta["ym"])
    lmax_nm = max(180.0, min(950.0, lmax_nm))
    return {
        "task": "uvvis.forward",
        "smiles": can,
        "solvent": solvent or "unspecified (general)",
        "experimental_lambda_max_nm": round(lmax_nm, 1),
        "experimental_lambda_max_ev": round(1239.84 / lmax_nm, 3),
        "tddft_main_bands": dft_bands[:8],
        "model": "MindSpec-UVVis (50A Bit-Exact QM9S TD-DFT + 50B WanJuan Exp lambda_max)",
    }


def _task_uvvis_retrieval(inp: dict[str, Any]) -> dict[str, Any]:
    grid_ev = np.array(_meta()["qm9s_uvvis_grid_ev"], dtype=np.float32)
    spec = inp.get("spectrum")
    if isinstance(spec, list) and len(spec) == len(grid_ev):
        s_vec = np.asarray(spec, dtype=np.float32)
    else:
        ev_pks = _float_list(inp.get("peaks_ev"))
        nm_pks = _float_list(inp.get("peaks_nm") or inp.get("lambda_max_nm"))
        for nm in nm_pks:
            if nm > 50:
                ev_pks.append(1239.84 / nm)
        if not ev_pks:
            raise ValueError(f"Provide UV-Vis peaks_nm (e.g. [280, 340]), peaks_ev, or {len(grid_ev)}-bin spectrum")
        s_vec = _peaks_to_lorentzian(ev_pks, grid_ev, gamma=0.35)
    def _load_uvret():
        st = _load_cpu_state("mindspec_uvvis_qm9s_ret.pt")
        net = ContrastiveDual(st["se.0.weight"].shape[1], st["me.0.weight"].shape[1], 256)
        net.load_state_dict(st); net.eval()
        return net
    net = _lru_get("uvvis_ret", _load_uvret)
    top_k = max(1, min(20, int(inp.get("top_k", 10))))
    cands = inp.get("candidates")
    with torch.no_grad():
        se = F.normalize(net.se(torch.tensor(s_vec[None, :])), dim=-1).numpy()[0]
        if cands and isinstance(cands, list):
            M = np.stack([_mol_fp_w2(str(s), 1024) for s in cands])
            me = F.normalize(net.me(torch.tensor(M)), dim=-1).numpy()
            smis = [str(s) for s in cands]
            source = "user_candidates"
        else:
            gal, gmeta = _galleries()
            me = gal["uvvis_me"].astype(np.float32)
            smis = gmeta["uvvis_smiles"]
            source = f"QM9S TD-DFT UV-Vis gallery ({len(smis)} compounds)"
    scores = me @ se
    order = np.argsort(-scores)[:top_k]
    ranked = [{"rank": r + 1, "smiles": smis[i], "score": round(float(scores[i]), 4)} for r, i in enumerate(order)]
    return {"task": "uvvis.retrieval", "model": "MindSpec-UVVis-Ret (Bit-Exact QM9S)", "gallery": source, "top_k": ranked}


def _task_noe_t1_forward(inp: dict[str, Any]) -> dict[str, Any]:
    m0, can = _req_mol(inp.get("smiles", ""))
    mh = Chem.AddHs(m0)
    params = AllChem.ETKDGv3()
    params.randomSeed = 42
    params.useRandomCoords = True
    if AllChem.EmbedMolecule(mh, params) != 0:
        raise ValueError(f"Could not generate 3D conformer for {can}")
    try:
        AllChem.MMFFOptimizeMolecule(mh, maxIters=120)
    except Exception:
        pass
    conf = mh.GetConformer()
    h_idxs = [a.GetIdx() for a in mh.GetAtoms() if a.GetAtomicNum() == 1]
    if len(h_idxs) < 2:
        raise ValueError(f"Molecule {can} needs at least 2 protons for dipolar T1/NOE calculation")
    coords = np.array([[conf.GetAtomPosition(i).x, conf.GetAtomPosition(i).y, conf.GetAtomPosition(i).z] for i in h_idxs], dtype=np.float64)
    diff = coords[:, None, :] - coords[None, :, :]
    dist = np.sqrt((diff ** 2).sum(axis=-1)) + np.eye(len(h_idxs)) * 1e6
    r6 = np.where(dist < 8.0, 1.0 / (dist ** 6), 0.0)
    K_SB = 56.9
    r1_vec = K_SB * r6.sum(axis=1) + 0.05
    t1_vec = 1.0 / r1_vec

    # Through-space NOE contacts (< 4.0 A, bond_dist >= 4) + MindSpec-NOE neural score
    dmat_2d = Chem.GetDistanceMatrix(mh)
    ri = mh.GetRingInfo()
    net_noe = _load_res_mlp("mindspec_noe_surrogate.pt")
    noe_contacts = []
    pair_feats, pair_meta = [], []
    for a_i in range(len(h_idxs)):
        for b_i in range(a_i + 1, len(h_idxs)):
            bd = int(dmat_2d[h_idxs[a_i], h_idxs[b_i]])
            if 4 <= bd <= 7 and dist[a_i, b_i] < 4.5:
                ha = mh.GetAtomWithIdx(h_idxs[a_i]).GetNeighbors()[0]
                hb = mh.GetAtomWithIdx(h_idxs[b_i]).GetNeighbors()[0]
                same_ring = 1.0 if any(ha.GetIdx() in rg and hb.GetIdx() in rg for rg in ri.AtomRings()) else 0.0
                pair_feats.append(np.array([
                    bd / 8.0, 1.0 if bd == 4 else 0.0, 1.0 if bd == 5 else 0.0, 1.0 if bd == 6 else 0.0,
                    same_ring, 1.0 if ha.IsInRing() else 0.0, 1.0 if hb.IsInRing() else 0.0,
                    1.0 if ha.GetIsAromatic() else 0.0, 1.0 if hb.GetIsAromatic() else 0.0,
                    ha.GetDegree() / 4.0, hb.GetDegree() / 4.0, ha.GetTotalNumHs() / 3.0, hb.GetTotalNumHs() / 3.0,
                    float(Descriptors.NumRotatableBonds(m0)) / 10.0, float(Descriptors.RingCount(m0)) / 5.0,
                    float(rdMolDescriptors.CalcFractionCSP3(m0)),
                ], dtype=np.float32))
                pair_meta.append((int(ha.GetIdx()), int(hb.GetIdx()), bd, float(dist[a_i, b_i])))
    if pair_feats:
        with torch.no_grad():
            nn_probs = torch.sigmoid(net_noe(torch.tensor(np.stack(pair_feats))).squeeze(-1)).numpy()
        seen_p = set()
        for (pa, pb, bd, d3), prob in sorted(zip(pair_meta, nn_probs), key=lambda x: x[0][3]):
            k = (min(pa, pb), max(pa, pb))
            if k in seen_p:
                continue
            seen_p.add(k)
            noe_contacts.append({
                "parent_atom_pair": [k[0], k[1]], "bond_distance": bd,
                "distance_3d_angstrom": round(d3, 2),
                "noe_intensity_class": "strong" if d3 < 2.7 else ("medium" if d3 < 3.4 else "weak"),
                "surrogate_prob": round(float(prob), 3),
            })
            if len(noe_contacts) >= 20:
                break

    # Round-trip Tikhonov-NNLS closure check at SNR=50
    t_grid = np.geomspace(0.02, 15.0, 48)
    t1_basis = np.geomspace(0.05, 10.0, 36)
    K_mat = 1.0 - 2.0 * np.exp(-t_grid[:, None] / t1_basis[None, :])
    sig_clean = np.mean(1.0 - 2.0 * np.exp(-t_grid[:, None] / t1_vec[None, :]), axis=1)
    rng = np.random.default_rng(42)
    sig_noisy = sig_clean + rng.normal(0.0, 1.0 / 50.0, size=sig_clean.shape)
    w_rec, _ = nnls(np.vstack([K_mat, 0.05 * np.eye(len(t1_basis))]), np.concatenate([sig_noisy, np.zeros(len(t1_basis))]))
    rec_t1 = float(10.0 ** np.sum((w_rec / max(w_rec.sum(), 1e-8)) * np.log10(t1_basis)))

    return {
        "task": "nmr.relaxation.noe_t1_forward",
        "smiles": can,
        "model": "MindSpec 3D ETKDGv3 Solomon-Bloembergen + NOE-Surrogate + NNLS Closure",
        "num_protons": len(h_idxs),
        "median_t1_seconds": round(float(np.median(t1_vec)), 3),
        "t1_range_seconds": [round(float(t1_vec.min()), 3), round(float(t1_vec.max()), 3)],
        "round_trip_nnls_recovered_t1_seconds": round(rec_t1, 3),
        "through_space_noe_contacts": noe_contacts,
    }


def _task_hplc_rt(inp: dict[str, Any]) -> dict[str, Any]:
    m, can = _req_mol(inp.get("smiles", ""))
    col = str(inp.get("column") or "C18").strip()
    mp = str(inp.get("mobile_phase") or "MeCN/H2O + 0.1% TFA").strip()
    col_l, mp_l = col.lower(), mp.lower()
    meta_v = np.array([
        1.0 if "c18" in col_l or "ods" in col_l else 0.0,
        1.0 if "c8" in col_l else 0.0,
        1.0 if "chiral" in col_l else 0.0,
        1.0 if any(w in mp_l for w in ("meoh", "ch3oh", "methanol")) else 0.0,
        1.0 if any(w in mp_l for w in ("mecn", "ch3cn", "acn", "acetonitrile")) else 0.0,
        1.0 if any(w in mp_l for w in ("tfa", "formic", "hcooh")) else 0.0,
        1.0 if any(w in mp_l for w in ("h2o", "water")) else 0.0,
        1.0 if any(w in mp_l for w in ("hexane", "ipa")) else 0.0,
    ], dtype=np.float32)
    x = np.concatenate([_mol_fp_w2(can, 1024), meta_v])
    net = _load_res_mlp("mindspec_hplc_rt.pt")
    with torch.no_grad():
        rt_min = float(np.expm1(np.clip(net(torch.tensor(x[None, :])).item(), 0.0, 4.2)))
    return {
        "task": "chromatography.hplc_rt",
        "smiles": can,
        "column": col,
        "mobile_phase": mp,
        "retention_time_min": round(rt_min, 2),
        "unit": "min",
        "clogp": round(float(Descriptors.MolLogP(m)), 2),
        "model": "MindSpec-HPLC-RT (WanJuan Experimental HPLC, MAE 1.72 min, Spearman 0.838)",
    }


def _task_heavy_nmr(nuc: str, inp: dict[str, Any]) -> dict[str, Any]:
    _, can = _req_mol(inp.get("smiles", ""))
    info = _meta()["heavy_nmr"][nuc]
    tz = int(info["z"])
    cf = _coord_features(can, tz)
    if cf is None:
        sym = {78: "Pt", 50: "Sn", 34: "Se", 8: "O"}[tz]
        raise ValueError(f"Molecule {can} contains no {sym} (Z={tz}) atoms for {nuc} NMR prediction")
    feat, idxs = cf
    net = _load_res_mlp(f"mindspec_nmr_{nuc}.pt")
    lgb_m = _lru_get(f"lgb_{nuc}", lambda: _load_lgb(f"mindspec_nmr_{nuc}_lgb.txt"))
    with torch.no_grad():
        p_nn = float(net(torch.tensor(feat[None, :])).item() * info["ys"] + info["ym"])
    p_lgb = float(lgb_m.predict(feat[None, :])[0])
    p_hyb = 0.45 * p_nn + 0.55 * p_lgb
    return {
        "task": f"nmr.forward.{nuc}",
        "smiles": can,
        "nucleus": nuc,
        "target_atom_indices": idxs,
        "shift_ppm": round(p_hyb, 2),
        "peaks_ppm": [round(p_hyb, 2)],
        "neural_ppm": round(p_nn, 2),
        "lightgbm_ppm": round(p_lgb, 2),
        "model": f"MindSpec-{nuc} Coordination-Aware Hybrid (ResMLP + LightGBM)",
    }


def _asls_baseline(y, lam=1e4, p=0.01, niter=8):
    L = len(y)
    D = diags([1, -2, 1], [0, -1, -2], shape=(L, L - 2))
    D = csc_matrix(lam * (D @ D.T))
    w = np.ones(L)
    for _ in range(niter):
        W = diags(w, 0, format="csc")
        z = spsolve(W + D, w * y)
        w = p * (y > z) + (1 - p) * (y <= z)
    return z


def _task_signal_denoise(inp: dict[str, Any]) -> dict[str, Any]:
    L = 512
    ppm_range = inp.get("ppm_range") or [0.0, 12.0]
    x_lo, x_hi = float(ppm_range[0]), float(ppm_range[1])
    grid = np.linspace(x_lo, x_hi, L, dtype=np.float32)

    raw_sig = inp.get("signal") or inp.get("intensities") or inp.get("spectrum")
    synthetic_demo = False
    if isinstance(raw_sig, list) and len(raw_sig) >= 16:
        y_in = np.asarray(raw_sig, dtype=np.float32)
        if len(y_in) != L:
            y_in = np.interp(np.linspace(0, 1, L), np.linspace(0, 1, len(y_in)), y_in).astype(np.float32)
    else:
        # Support direct denoising benchmark/demo from peaks_ppm + snr
        demo_pks = _float_list(inp.get("peaks_ppm") or inp.get("peaks"))
        if not demo_pks:
            raise ValueError("Provide a raw 1D intensity array in 'signal' (length >= 16) or 'peaks_ppm' with optional 'snr' for denoising/peak-picking")
        snr = max(3.0, float(inp.get("snr", 15.0)))
        synthetic_demo = True
        rng = np.random.default_rng(42)
        clean = np.zeros(L, dtype=np.float32)
        for pk in demo_pks:
            clean += 0.8 * (0.04 ** 2 / ((grid - pk) ** 2 + 0.04 ** 2))
        if clean.max() > 1e-6:
            clean /= clean.max()
        xn = np.linspace(-1, 1, L, dtype=np.float32)
        base = 0.12 + 0.10 * xn + 0.15 * (xn ** 2) + 0.08 * np.sin(2.5 * xn)
        base = np.clip(base - base.min() + 0.03, 0.0, 0.65)
        y_in = clean + base + rng.normal(0.0, 1.0 / snr, size=L).astype(np.float32)

    # Normalize amplitude cleanly if out of [0, 2]
    y_min, y_max = float(y_in.min()), float(y_in.max())
    span = max(y_max - y_min, 1e-6)
    y_norm = (y_in - y_min) / span if (y_max > 2.5 or y_min < -0.8) else y_in.copy()

    def _load_sig():
        net = SignalResUNet1D(ch=48)
        net.load_state_dict(_load_cpu_state("mindspec_signal_resunet.pt"))
        net.eval()
        return net
    net = _lru_get("signal_resunet", _load_sig)
    with torch.no_grad():
        dc_t, pk_t = net(torch.tensor(y_norm[None, None, :], dtype=torch.float32))
        denoised = dc_t.squeeze().numpy()
        pk_prob = torch.sigmoid(pk_t.squeeze()).numpy()
    pks_idx, _ = find_peaks(pk_prob, height=0.45, distance=3)
    picked = [
        {"position": round(float(grid[i]), 3), "peak_probability": round(float(pk_prob[i]), 3), "denoised_intensity": round(float(denoised[i]), 3)}
        for i in pks_idx
    ]
    # Classical SavGol + AsLS baseline peak count for comparison
    sm = savgol_filter(y_norm, 11, 3)
    bs = _asls_baseline(sm)
    cls_sig = np.clip(sm - bs, 0.0, None)
    cls_idx, _ = find_peaks(cls_sig, height=max(0.12, 0.15 * float(cls_sig.max())), distance=3)
    return {
        "task": "signal.denoise_peakpick",
        "model": "MindSpec-SignalNet (164k-param 1D Dilated ResUNet; SNR=10 F1 0.908 vs AsLS 0.392)",
        "axis_range": [x_lo, x_hi],
        "synthetic_noise_demo": synthetic_demo,
        "num_peaks_detected": len(picked),
        "picked_peaks": picked[:40],
        "picked_positions": [p["position"] for p in picked[:40]],
        "classical_asls_peak_count": int(len(cls_idx)),
        "baseline_removed_rms": round(float(np.sqrt(np.mean((y_norm - denoised) ** 2))), 4),
    }


def _task_nmr_inversion(kind: str, inp: dict[str, Any]) -> dict[str, Any]:
    from openmolspec.inversion import invert

    exp_map = {
        "t1": str(inp.get("experiment") or "T1_inversion"),
        "t2": "T2",
        "diffusion": "diffusion",
    }
    experiment = exp_map[kind]
    samples = _float_list(inp.get("samples") or inp.get("times") or inp.get("b_values") or inp.get("x"))
    signal = _float_list(inp.get("signal") or inp.get("y") or inp.get("intensities"))
    grid = _float_list(inp.get("grid") or inp.get("tau_grid") or inp.get("d_grid"))
    alpha = float(inp.get("alpha", 0.02))
    penalty = str(inp.get("penalty") or "curvature")

    # If user passed true_components (or smiles for T1) without raw decay data, synthesize a noisy measurement for demonstration
    simulated_from = None
    if not samples or not signal:
        comps = inp.get("components")
        if kind == "t1" and inp.get("smiles") and not comps:
            fwd = _task_noe_t1_forward({"smiles": inp["smiles"]})
            t1_est = fwd["median_t1_seconds"]
            comps = [{"value": t1_est, "weight": 1.0}]
            simulated_from = f"3D ETKDGv3 forward T1 ({t1_est} s) at SNR=50"
        if comps and isinstance(comps, list):
            if kind == "diffusion":
                samples = np.geomspace(0.05, 10.0, 32).tolist()
                grid = grid or np.geomspace(0.05, 20.0, 48).tolist()
                sig = sum(float(c.get("weight", 1.0)) * np.exp(-np.asarray(samples) * float(c["value"])) for c in comps)
            else:
                samples = np.geomspace(0.02, 12.0, 36).tolist()
                grid = grid or np.geomspace(0.05, 15.0, 48).tolist()
                if experiment == "T1_inversion":
                    sig = sum(float(c.get("weight", 1.0)) * (1.0 - 2.0 * np.exp(-np.asarray(samples) / float(c["value"]))) for c in comps)
                elif experiment == "T1_saturation":
                    sig = sum(float(c.get("weight", 1.0)) * (1.0 - np.exp(-np.asarray(samples) / float(c["value"]))) for c in comps)
                else:
                    sig = sum(float(c.get("weight", 1.0)) * np.exp(-np.asarray(samples) / float(c["value"])) for c in comps)
            rng = np.random.default_rng(42)
            signal = (sig + rng.normal(0.0, 0.02, size=len(samples))).tolist()
        else:
            raise ValueError(f"Provide strictly increasing 'samples' (times or b_values) and observed 'signal' vectors (length >= 3) for nmr.inversion.{kind}")

    if not grid:
        lo = max(1e-4, min(samples) * 0.25) if kind != "diffusion" else 1e-3
        hi = max(samples) * 3.0 if kind != "diffusion" else max(10.0, 20.0 / max(min(samples), 1e-3))
        grid = np.geomspace(lo, hi, 48).tolist()

    res = invert(samples, signal, grid, experiment=experiment, alpha=alpha, penalty=penalty)
    w = np.asarray(res.weights, dtype=float)
    g = np.asarray(res.grid, dtype=float)
    w_sum = float(w.sum())
    w_norm = w / w_sum if w_sum > 1e-12 else w
    pks_idx, _ = find_peaks(w_norm, height=0.03)
    if len(pks_idx) == 0 and w_sum > 0:
        pks_idx = np.array([int(np.argmax(w_norm))])
    modes = sorted(
        [{"coordinate": round(float(g[i]), 5), "relative_weight": round(float(w_norm[i]), 4)} for i in pks_idx],
        key=lambda x: -x["relative_weight"],
    )
    log_mean = float(10.0 ** np.sum(w_norm * np.log10(g))) if w_sum > 1e-12 else None
    return {
        "task": f"nmr.inversion.{kind}",
        "experiment": experiment,
        "model": "MindSpec Regularized Nonnegative Inversion (Tikhonov BVLS)",
        "dominant_modes": modes[:10],
        "log_mean_estimate": round(log_mean, 5) if log_mean is not None else None,
        "alpha": alpha,
        "residual_rmse": round(float(res.diagnostics["residual_rmse"]), 6),
        "converged": bool(res.diagnostics["converged"]),
        **({"simulated_input_note": simulated_from} if simulated_from else {}),
    }


# ---------------------------------------------------------------------------
# Public Dispatcher & Complete Catalog Metadata
# ---------------------------------------------------------------------------
V7_TASK_CATALOG: list[dict[str, Any]] = [
    {"task": "nmr.forward.15N", "title": "1D 15N NMR Forward (IUPAC NH3 + LightGBM/GNN)", "modalities": ["15N"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "nmr.forward.jcoupling", "title": "1D 1H Multiplet Scalar J-Coupling Distribution (Hz)", "modalities": ["1H", "J"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "nmr.hmbc.forward", "title": "2D 1H-13C HMBC Forward (2J/3J Correlations, BMRB)", "modalities": ["HMBC"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "nmr.cosy.forward", "title": "2D 1H-1H COSY Forward (3J Vicinal Cross-Peaks, BMRB)", "modalities": ["COSY"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "nmr.hsqc.retrieval", "title": "2D HSQC -> Structure Retrieval (HSQC-Atlas)", "modalities": ["HSQC"], "domain": "experimental", "inputs": ["peaks", "candidates"]},
    {"task": "ms.eims.forward", "title": "70 eV GC-EI-MS Forward Spectrum (MassBank)", "modalities": ["EI-MS"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "ms.eims.retrieval", "title": "70 eV GC-EI-MS -> Structure Retrieval (MassBank)", "modalities": ["EI-MS"], "domain": "experimental", "inputs": ["peaks", "candidates"]},
    {"task": "ms.fingerprint.predict", "title": "MS/MS -> Molecular Fingerprint & Substructures (MassSpecGym)", "modalities": ["MS/MS"], "domain": "experimental", "inputs": ["peaks", "parent_mass", "adduct", "instrument"]},
    {"task": "ms.retrieval.ultrams", "title": "Dual-Polarity MS/MS Library Search (Spec2FP)", "modalities": ["MS/MS"], "domain": "experimental", "inputs": ["peaks", "parent_mass", "adduct", "candidates"]},
    {"task": "ms.generation.denovo", "title": "MS/MS -> De Novo SMILES Generation (Peak-Transformer)", "modalities": ["MS/MS"], "domain": "experimental", "inputs": ["peaks", "parent_mass", "formula"]},
    {"task": "ms.transfer.cross_instrument", "title": "Cross-Instrument MS/MS Transfer (Orbitrap <-> QTOF)", "modalities": ["MS/MS"], "domain": "experimental", "inputs": ["peaks", "source_instrument", "target_instrument"]},
    {"task": "ms.annotation.magma", "title": "MS/MS Substructure Fragmentation Tree (MAGMa)", "modalities": ["MS/MS"], "domain": "experimental", "inputs": ["smiles", "peaks", "adduct"]},
    {"task": "multispectral.formula", "title": "Joint 1H + 13C + Exact m/z Molecular Formula Identification", "modalities": ["1H", "13C", "MS"], "domain": "experimental", "inputs": ["h_shifts", "c_shifts", "measured_mz"]},
    {"task": "multispectral.elucidate", "title": "Multi-Spectrum 1H + 13C + m/z Joint Structure Elucidation", "modalities": ["1H", "13C", "MS"], "domain": "experimental", "inputs": ["h_shifts", "c_shifts", "measured_mz", "candidates"]},
    {"task": "vibrational.exp_ir.forward", "title": "Experimental Patent IR Forward (WanJuan)", "modalities": ["IR"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "vibrational.exp_ir.retrieval", "title": "Experimental Patent IR -> Structure Retrieval (WanJuan)", "modalities": ["IR"], "domain": "experimental", "inputs": ["peaks_cm1", "candidates"]},
    {"task": "vibrational.exp_raman.forward", "title": "Experimental Patent Raman Forward Pilot (WanJuan)", "modalities": ["Raman"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "vibrational.ir.nist_calibrate", "title": "Experimental NIST IR Domain Calibration (DFT -> Exp IR)", "modalities": ["IR"], "domain": "experimental", "inputs": ["smiles", "ir"]},
    {"task": "vibrational.dipole", "title": "Molecular Dipole Moment Estimation (Debye, QM9S)", "modalities": ["Property"], "domain": "quantum", "inputs": ["smiles"]},
    {"task": "vibrational.polarizability", "title": "Isotropic Polarizability Estimation (A^3, QM9S)", "modalities": ["Property"], "domain": "quantum", "inputs": ["smiles"]},
    {"task": "uvvis.forward", "title": "UV-Vis Forward (TD-DFT Spectrum + Exp lambda_max nm)", "modalities": ["UV-Vis"], "domain": "multimodal", "inputs": ["smiles", "solvent"]},
    {"task": "uvvis.retrieval", "title": "UV-Vis -> Structure Retrieval (QM9S)", "modalities": ["UV-Vis"], "domain": "quantum", "inputs": ["peaks_nm", "peaks_ev", "candidates"]},
    {"task": "nmr.relaxation.noe_t1_forward", "title": "3D Conformer NOE Contacts & T1 Relaxation Forward + Closure", "modalities": ["NOE", "T1"], "domain": "physics", "inputs": ["smiles"]},
    {"task": "chromatography.hplc_rt", "title": "Experimental HPLC Retention Time Prediction (min)", "modalities": ["HPLC"], "domain": "experimental", "inputs": ["smiles", "column", "mobile_phase"]},
    {"task": "nmr.forward.195Pt", "title": "Organometallic 195Pt NMR Forward (ppm)", "modalities": ["195Pt"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "nmr.forward.119Sn", "title": "Organometallic 119Sn NMR Forward (ppm)", "modalities": ["119Sn"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "nmr.forward.77Se", "title": "Heavy-Atom 77Se NMR Forward (ppm)", "modalities": ["77Se"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "nmr.forward.17O", "title": "Quadrupolar 17O NMR Forward (ppm)", "modalities": ["17O"], "domain": "experimental", "inputs": ["smiles"]},
    {"task": "signal.denoise_peakpick", "title": "Raw Spectral Denoising, Baseline Removal & Peak Picking (SignalNet)", "modalities": ["Signal"], "domain": "signal", "inputs": ["signal", "ppm_range", "peaks_ppm", "snr"]},
    {"task": "nmr.inversion.t1", "title": "1D NMR T1 Relaxation Time-Domain NNLS Inversion", "modalities": ["T1"], "domain": "physics", "inputs": ["samples", "signal", "grid", "experiment"]},
    {"task": "nmr.inversion.t2", "title": "1D NMR T2 Relaxation Time-Domain NNLS Inversion", "modalities": ["T2"], "domain": "physics", "inputs": ["samples", "signal", "grid"]},
    {"task": "nmr.inversion.diffusion", "title": "1D NMR Diffusion (DOSY) Time-Domain NNLS Inversion", "modalities": ["DOSY"], "domain": "physics", "inputs": ["samples", "signal", "grid"]},
    {"task": "nmr.retrieval.h.m2s", "title": "Molecule -> 1H NMR Spectrum Retrieval (M2S)", "modalities": ["1H"], "domain": "experimental", "inputs": ["smiles", "candidates"]},
    {"task": "nmr.retrieval.c.m2s", "title": "Molecule -> 13C NMR Spectrum Retrieval (M2S)", "modalities": ["13C"], "domain": "experimental", "inputs": ["smiles", "candidates"]},
    {"task": "nmr.retrieval.hc.m2s", "title": "Molecule -> Joint 1H+13C NMR Spectrum Retrieval (M2S)", "modalities": ["1H", "13C"], "domain": "experimental", "inputs": ["smiles", "candidates"]},
]

V7_TASK_IDS = {row["task"] for row in V7_TASK_CATALOG}


def run_v7_task(payload: dict[str, Any]) -> dict[str, Any]:
    task = str(payload.get("task") or "").strip()
    inp = payload.get("inputs") if isinstance(payload.get("inputs"), dict) else {}
    dispatch = {
        "nmr.forward.15N": _task_nmr_15n,
        "nmr.forward.jcoupling": _task_jcoupling,
        "nmr.hmbc.forward": _task_hmbc_forward,
        "nmr.cosy.forward": _task_cosy_forward,
        "nmr.hsqc.retrieval": _task_hsqc_retrieval,
        "ms.eims.forward": _task_eims_forward,
        "ms.eims.retrieval": _task_eims_retrieval,
        "ms.fingerprint.predict": _task_ms_fingerprint,
        "ms.retrieval.ultrams": _task_ms_retrieval_ultrams,
        "ms.generation.denovo": _task_ms_denovo,
        "ms.transfer.cross_instrument": _task_ms_xinst,
        "ms.annotation.magma": _task_magma,
        "multispectral.formula": _task_multispec_formula,
        "multispectral.elucidate": _task_multispec_elucidate,
        "vibrational.exp_ir.forward": _task_exp_ir_forward,
        "vibrational.exp_ir.retrieval": _task_exp_ir_retrieval,
        "vibrational.exp_raman.forward": _task_exp_raman_forward,
        "vibrational.ir.nist_calibrate": _task_nist_ir_calibrate,
        "vibrational.dipole": _task_dipole,
        "vibrational.polarizability": _task_polarizability,
        "uvvis.forward": _task_uvvis_forward,
        "uvvis.retrieval": _task_uvvis_retrieval,
        "nmr.relaxation.noe_t1_forward": _task_noe_t1_forward,
        "chromatography.hplc_rt": _task_hplc_rt,
        "nmr.forward.195Pt": lambda d: _task_heavy_nmr("195Pt", d),
        "nmr.forward.119Sn": lambda d: _task_heavy_nmr("119Sn", d),
        "nmr.forward.77Se": lambda d: _task_heavy_nmr("77Se", d),
        "nmr.forward.17O": lambda d: _task_heavy_nmr("17O", d),
        "signal.denoise_peakpick": _task_signal_denoise,
        "nmr.inversion.t1": lambda d: _task_nmr_inversion("t1", d),
        "nmr.inversion.t2": lambda d: _task_nmr_inversion("t2", d),
        "nmr.inversion.diffusion": lambda d: _task_nmr_inversion("diffusion", d),
        "nmr.retrieval.h.m2s": lambda d: _task_nmr_m2s("h", d),
        "nmr.retrieval.c.m2s": lambda d: _task_nmr_m2s("c", d),
        "nmr.retrieval.hc.m2s": lambda d: _task_nmr_m2s("hc", d),
    }
    fn = dispatch.get(task)
    if fn is None:
        raise ValueError(f"Unsupported v1.1.0 local task: {task}")
    return fn(inp)
