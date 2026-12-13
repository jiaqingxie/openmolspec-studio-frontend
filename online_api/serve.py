"""Serve the public tool UI with server-held credentials and real MCP calls.

The API is intentionally independent of the GitHub Pages frontend. Agent event
names follow the Luffy202 frontend branch's tool_start/tool_end/status pattern.
No provider key is stored in the source tree, run database or browser response.
"""
import argparse
import asyncio
import copy
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import getpass
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import operator
import os
from pathlib import Path
import re
import select
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
from collections import OrderedDict
from online_api.coordinates import canonical_xyz, xyz_summary
from online_api.vibrational_inputs import CHANNELS as VIB_CHANNELS, check_spectra, spectral_channels as _spectral_channels

ORIGINS = {
    'https://jiaqingxie.github.io',
    'https://openmolspec.readthedocs.io',
    'https://angling-parchment-uncommon.ngrok-free.dev',
    'http://127.0.0.1:8769', 'http://localhost:8769',
    'http://127.0.0.1:8721', 'http://localhost:8721',
    'http://127.0.0.1:8765', 'http://localhost:8765',
    'http://127.0.0.1:8080', 'http://localhost:8080',
    'http://127.0.0.1:3000', 'http://localhost:3000',
}

def _is_allowed_origin(origin):
    if not origin:
        return False
    if origin in ORIGINS:
        return True
    try:
        u = urllib.parse.urlparse(origin)
        h = (u.hostname or '').lower()
        if u.scheme in ('http', 'https') and h in ('127.0.0.1', 'localhost'):
            return True
        if u.scheme == 'https' and (
            h.endswith('.github.io') or h.endswith('.trycloudflare.com')
            or h.endswith('.ngrok-free.dev') or h.endswith('.ngrok-free.app')
        ):
            return True
    except Exception:
        return False
    return False

COMMON_MOLECULES = {
    'methane': 'C', '甲烷': 'C', 'ethane': 'CC', '乙烷': 'CC',
    'propane': 'CCC', '丙烷': 'CCC', 'butane': 'CCCC', '正丁烷': 'CCCC',
    'water': 'O', 'h2o': 'O',
    # Simple alcohols, ketones, acids, esters, ethers, solvents
    'methanol': 'CO', '甲醇': 'CO',
    'ethanol': 'CCO', '乙醇': 'CCO', '酒精': 'CCO',
    'propanol': 'CCCO', '正丙醇': 'CCCO', '丙醇': 'CCCO',
    'isopropanol': 'CC(C)O', '异丙醇': 'CC(C)O',
    'butanol': 'CCCCO', '正丁醇': 'CCCCO', '丁醇': 'CCCCO',
    'tert-butanol': 'CC(C)(C)O', '叔丁醇': 'CC(C)(C)O',
    'ethylene glycol': 'OCCO', '乙二醇': 'OCCO',
    'glycerol': 'OCC(O)CO', '甘油': 'OCC(O)CO', '丙三醇': 'OCC(O)CO',
    'acetone': 'CC(=O)C', '丙酮': 'CC(=O)C',
    'butanone': 'CCC(=O)C', '丁酮': 'CCC(=O)C',
    'acetaldehyde': 'CC=O', '乙醛': 'CC=O',
    'formaldehyde': 'C=O', '甲醛': 'C=O',
    'formic acid': 'O=CO', '甲酸': 'O=CO',
    'acetic acid': 'CC(=O)O', '乙酸': 'CC(=O)O', '醋酸': 'CC(=O)O',
    'propionic acid': 'CCC(=O)O', '丙酸': 'CCC(=O)O',
    'butyric acid': 'CCCC(=O)O', '丁酸': 'CCCC(=O)O',
    'oxalic acid': 'O=C(O)C(=O)O', '草酸': 'O=C(O)C(=O)O', '乙二酸': 'O=C(O)C(=O)O',
    'succinic acid': 'O=C(O)CCC(=O)O', '琥珀酸': 'O=C(O)CCC(=O)O', '丁二酸': 'O=C(O)CCC(=O)O',
    'adipic acid': 'O=C(O)CCCCC(=O)O', '己二酸': 'O=C(O)CCCCC(=O)O',
    'maleic acid': 'O=C(O)/C=C\\C(=O)O', '顺丁烯二酸': 'O=C(O)/C=C\\C(=O)O', '马来酸': 'O=C(O)/C=C\\C(=O)O',
    'fumaric acid': 'O=C(O)/C=C/C(=O)O', '富马酸': 'O=C(O)/C=C/C(=O)O', '反丁烯二酸': 'O=C(O)/C=C/C(=O)O',
    'citric acid': 'O=C(O)CC(O)(C(=O)O)CC(=O)O', '柠檬酸': 'O=C(O)CC(O)(C(=O)O)CC(=O)O',
    'acrylic acid': 'C=CC(=O)O', '丙烯酸': 'C=CC(=O)O',
    'ethyl acetate': 'CCOC(C)=O', '乙酸乙酯': 'CCOC(C)=O',
    'methyl acetate': 'COC(C)=O', '乙酸甲酯': 'COC(C)=O',
    'diethyl ether': 'CCOCC', '乙醚': 'CCOCC',
    'dimethyl ether': 'COC', '二甲醚': 'COC',
    'thf': 'C1CCOC1', 'tetrahydrofuran': 'C1CCOC1', '四氢呋喃': 'C1CCOC1',
    'dioxane': 'C1COCCO1', '1,4-二氧六环': 'C1COCCO1', '二氧六环': 'C1COCCO1',
    'dcm': 'ClCCl', 'dichloromethane': 'ClCCl', '二氯甲烷': 'ClCCl',
    'chloroform': 'ClC(Cl)Cl', '氯仿': 'ClC(Cl)Cl', '三氯甲烷': 'ClC(Cl)Cl',
    'acetonitrile': 'CC#N', '乙腈': 'CC#N',
    'butanenitrile': 'CCCC#N', '丁腈': 'CCCC#N',
    'dmso': 'CS(C)=O', '二甲基亚砜': 'CS(C)=O',
    'dmf': 'CN(C)C=O', '二甲基甲酰胺': 'CN(C)C=O',
    'triethylamine': 'CCN(CC)CC', '三乙胺': 'CCN(CC)CC',
    'urea': 'NC(N)=O', '尿素': 'NC(N)=O',
    'cyclohexane': 'C1CCCCC1', '环己烷': 'C1CCCCC1',
    'cyclohexanone': 'O=C1CCCCC1', '环己酮': 'O=C1CCCCC1',
    # Aromatics, benzoic / phthalic / terephthalic / substituted benzenes
    'benzene': 'c1ccccc1', '苯': 'c1ccccc1',
    'toluene': 'Cc1ccccc1', '甲苯': 'Cc1ccccc1',
    'o-xylene': 'Cc1ccccc1C', '邻二甲苯': 'Cc1ccccc1C',
    'm-xylene': 'Cc1cccc(C)c1', '间二甲苯': 'Cc1cccc(C)c1',
    'p-xylene': 'Cc1ccc(C)cc1', '对二甲苯': 'Cc1ccc(C)cc1', '二甲苯': 'Cc1ccc(C)cc1',
    'styrene': 'C=Cc1ccccc1', '苯乙烯': 'C=Cc1ccccc1',
    'phenol': 'Oc1ccccc1', '苯酚': 'Oc1ccccc1',
    'anisole': 'COc1ccccc1', '苯甲醚': 'COc1ccccc1',
    'aniline': 'Nc1ccccc1', '苯胺': 'Nc1ccccc1',
    'nitrobenzene': 'O=[N+]([O-])c1ccccc1', '硝基苯': 'O=[N+]([O-])c1ccccc1',
    'chlorobenzene': 'Clc1ccccc1', '氯苯': 'Clc1ccccc1',
    'bromobenzene': 'Brc1ccccc1', '溴苯': 'Brc1ccccc1',
    'iodobenzene': 'Ic1ccccc1', '碘苯': 'Ic1ccccc1',
    'fluorobenzene': 'Fc1ccccc1', '氟苯': 'Fc1ccccc1',
    'benzonitrile': 'N#Cc1ccccc1', '苯甲腈': 'N#Cc1ccccc1',
    'benzyl alcohol': 'OCc1ccccc1', '苯甲醇': 'OCc1ccccc1',
    'benzaldehyde': 'O=Cc1ccccc1', '苯甲醛': 'O=Cc1ccccc1',
    'acetophenone': 'CC(=O)c1ccccc1', '苯乙酮': 'CC(=O)c1ccccc1',
    'benzophenone': 'O=C(c1ccccc1)c1ccccc1', '二苯甲酮': 'O=C(c1ccccc1)c1ccccc1',
    'benzoic acid': 'O=C(O)c1ccccc1', '苯甲酸': 'O=C(O)c1ccccc1',
    'methyl benzoate': 'COC(=O)c1ccccc1', '苯甲酸甲酯': 'COC(=O)c1ccccc1',
    'ethyl benzoate': 'CCOC(=O)c1ccccc1', '苯甲酸乙酯': 'CCOC(=O)c1ccccc1',
    'terephthalic acid': 'O=C(O)c1ccc(C(=O)O)cc1', '对苯二甲酸': 'O=C(O)c1ccc(C(=O)O)cc1',
    'phthalic acid': 'O=C(O)c1ccccc1C(=O)O', '邻苯二甲酸': 'O=C(O)c1ccccc1C(=O)O',
    'isophthalic acid': 'O=C(O)c1cccc(C(=O)O)c1', '间苯二甲酸': 'O=C(O)c1cccc(C(=O)O)c1',
    'salicylic acid': 'O=C(O)c1ccccc1O', '水杨酸': 'O=C(O)c1ccccc1O', '邻羟基苯甲酸': 'O=C(O)c1ccccc1O',
    'methyl salicylate': 'COC(=O)c1ccccc1O', '水杨酸甲酯': 'COC(=O)c1ccccc1O',
    'p-hydroxybenzoic acid': 'O=C(O)c1ccc(O)cc1', '对羟基苯甲酸': 'O=C(O)c1ccc(O)cc1',
    'p-fluorobenzoic acid': 'O=C(O)c1ccc(F)cc1', '对氟苯甲酸': 'O=C(O)c1ccc(F)cc1',
    'p-chlorobenzoic acid': 'O=C(O)c1ccc(Cl)cc1', '对氯苯甲酸': 'O=C(O)c1ccc(Cl)cc1',
    'p-nitrobenzoic acid': 'O=C(O)c1ccc([N+](=O)[O-])cc1', '对硝基苯甲酸': 'O=C(O)c1ccc([N+](=O)[O-])cc1',
    'p-aminobenzoic acid': 'Nc1ccc(C(=O)O)cc1', '对氨基苯甲酸': 'Nc1ccc(C(=O)O)cc1',
    'p-toluenesulfonic acid': 'Cc1ccc(S(=O)(=O)O)cc1', '对甲苯磺酸': 'Cc1ccc(S(=O)(=O)O)cc1',
    'cinnamic acid': 'O=C(O)/C=C/c1ccccc1', '肉桂酸': 'O=C(O)/C=C/c1ccccc1',
    'biphenyl': 'c1ccc(-c2ccccc2)cc1', '联苯': 'c1ccc(-c2ccccc2)cc1',
    'naphthalene': 'c1ccc2ccccc2c1', '萘': 'c1ccc2ccccc2c1',
    'anthracene': 'c1ccc2cc3ccccc3cc2c1', '蒽': 'c1ccc2cc3ccccc3cc2c1',
    'phenanthrene': 'c1ccc2c(c1)ccc1ccccc12', '菲': 'c1ccc2c(c1)ccc1ccccc12',
    # Heterocycles & organoelement / ligands
    'pyridine': 'c1ccncc1', '吡啶': 'c1ccncc1',
    'pyrrole': 'c1cc[nH]c1', '吡咯': 'c1cc[nH]c1',
    'furan': 'c1ccoc1', '呋喃': 'c1ccoc1',
    'thiophene': 'c1ccsc1', '噻吩': 'c1ccsc1',
    'imidazole': 'c1c[nH]cn1', '咪唑': 'c1c[nH]cn1',
    'indole': 'c1ccc2[nH]ccc2c1', '吲哚': 'c1ccc2[nH]ccc2c1',
    'quinoline': 'c1ccc2ncccc2c1', '喹啉': 'c1ccc2ncccc2c1',
    'carbazole': 'c1ccc2c(c1)[nH]c1ccccc12', '咔唑': 'c1ccc2c(c1)[nH]c1ccccc12',
    'coumarin': 'O=c1ccc2ccccc2o1', '香豆素': 'O=c1ccc2ccccc2o1',
    'nicotinic acid': 'O=C(O)c1cccnc1', '烟酸': 'O=C(O)c1cccnc1',
    'triphenylphosphine': 'c1ccc(P(c2ccccc2)c2ccccc2)cc1', '三苯基膦': 'c1ccc(P(c2ccccc2)c2ccccc2)cc1',
    'triethyl phosphate': 'CCOP(=O)(OCC)OCC', '磷酸三乙酯': 'CCOP(=O)(OCC)OCC',
    'phenylboronic acid': 'OB(O)c1ccccc1', '苯硼酸': 'OB(O)c1ccccc1',
    'tetramethylsilane': 'C[Si](C)(C)C', 'tms': 'C[Si](C)(C)C', '四甲基硅烷': 'C[Si](C)(C)C',
    # Pharmaceuticals & natural products
    'artemisinin': 'C[C@@H]1CC[C@H]2[C@H](C(=O)O[C@H]3[C@@]24[C@H]1CC[C@](O3)(OO4)C)C', '青蒿素': 'C[C@@H]1CC[C@H]2[C@H](C(=O)O[C@H]3[C@@]24[C@H]1CC[C@](O3)(OO4)C)C',
    'aspirin': 'CC(=O)Oc1ccccc1C(=O)O', '阿司匹林': 'CC(=O)Oc1ccccc1C(=O)O', '乙酰水杨酸': 'CC(=O)Oc1ccccc1C(=O)O',
    'caffeine': 'Cn1cnc2c1c(=O)n(C)c(=O)n2C', '咖啡因': 'Cn1cnc2c1c(=O)n(C)c(=O)n2C',
    'ibuprofen': 'CC(C)Cc1ccc(C(C)C(=O)O)cc1', '布洛芬': 'CC(C)Cc1ccc(C(C)C(=O)O)cc1',
    'paracetamol': 'CC(=O)Nc1ccc(O)cc1', 'acetaminophen': 'CC(=O)Nc1ccc(O)cc1', '对乙酰氨基酚': 'CC(=O)Nc1ccc(O)cc1', '扑热息痛': 'CC(=O)Nc1ccc(O)cc1',
    'quercetin': 'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12', '槲皮素': 'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12',
    'sucrose': 'C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O', '蔗糖': 'C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O',
    'glucose': 'OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O', '葡萄糖': 'OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O',
    'vanillin': 'COc1cc(C=O)ccc1O', '香草醛': 'COc1cc(C=O)ccc1O',
}

_PUBCHEM_NAME_CACHE = {}


def _resolve_name_pubchem(name):
    '''Best-effort live PubChem name -> CanonicalSMILES lookup (cached, 3.5s timeout).'''
    key = str(name or '').strip()
    if not key or len(key) > 96:
        return None
    if key in _PUBCHEM_NAME_CACHE:
        return _PUBCHEM_NAME_CACHE[key]
    try:
        url = 'https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/' + urllib.parse.quote(key) + '/property/CanonicalSMILES/JSON'
        req = urllib.request.Request(url, headers={'User-Agent': 'MindSpec/1.0'})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        props = (data.get('PropertyTable') or {}).get('Properties') or []
        smi = props[0].get('CanonicalSMILES') or props[0].get('ConnectivitySMILES') if props else None
        _PUBCHEM_NAME_CACHE[key] = smi
        return smi
    except Exception:
        _PUBCHEM_NAME_CACHE[key] = None
        return None



def _summarize_1h_human(mol_label, rec, is_zh=True):
    peaks = rec.get('peaks') or []
    total_h = rec.get('total_protons')
    arom = [pk for pk in peaks if 6.2 <= pk['shift_ppm'] <= 9.2]
    acid = [pk for pk in peaks if pk['shift_ppm'] > 9.5]
    aliph = [pk for pk in peaks if pk['shift_ppm'] < 5.0]
    if is_zh:
        parts = [f"共预测到 **{len(peaks)} 组信号**，质子积分总计 **{total_h}H**"]
        if acid:
            parts.append(f"低场 δ {acid[0]['shift_ppm']:.2f} ppm 附近可见活泼氢/羧基或醛基信号")
        if arom:
            lo, hi = min(x['shift_ppm'] for x in arom), max(x['shift_ppm'] for x in arom)
            parts.append(f"芳香区（δ {lo:.2f}–{hi:.2f} ppm）共 {sum(int(x.get('integral', 1)) for x in arom)}H")
        if aliph:
            lo, hi = min(x['shift_ppm'] for x in aliph), max(x['shift_ppm'] for x in aliph)
            parts.append(f"脂肪/杂原子邻位区（δ {lo:.2f}–{hi:.2f} ppm）共 {sum(int(x.get('integral', 1)) for x in aliph)}H")
        return "；".join(parts) + "。"
    parts = [f"Predicted **{len(peaks)} ¹H signal groups** integrating to **{total_h}H** total"]
    if acid:
        parts.append(f"downfield exchangeable/acidic proton near δ {acid[0]['shift_ppm']:.2f} ppm")
    if arom:
        lo, hi = min(x['shift_ppm'] for x in arom), max(x['shift_ppm'] for x in arom)
        parts.append(f"aromatic region δ {lo:.2f}–{hi:.2f} ppm")
    if aliph:
        lo, hi = min(x['shift_ppm'] for x in aliph), max(x['shift_ppm'] for x in aliph)
        parts.append(f"aliphatic region δ {lo:.2f}–{hi:.2f} ppm")
    return "; ".join(parts) + "."


def _summarize_13c_human(mol_label, rec, is_zh=True):
    peaks = rec.get('peaks') or []
    carb = [pk for pk in peaks if pk['shift_ppm'] >= 155.0]
    arom = [pk for pk in peaks if 105.0 <= pk['shift_ppm'] < 155.0]
    aliph = [pk for pk in peaks if pk['shift_ppm'] < 90.0]
    if is_zh:
        parts = [f"共预测到 **{len(peaks)} 组碳信号**"]
        if carb:
            carb_s = ', '.join(f"{x['shift_ppm']:.1f}" for x in carb)
            parts.append(f'羰基/羧基碳位于 δ {carb_s} ppm')
        if arom:
            lo, hi = min(x['shift_ppm'] for x in arom), max(x['shift_ppm'] for x in arom)
            parts.append(f"芳环/不饱和碳分布在 δ {lo:.1f}–{hi:.1f} ppm（{len(arom)} 组）")
        if aliph:
            lo, hi = min(x['shift_ppm'] for x in aliph), max(x['shift_ppm'] for x in aliph)
            parts.append(f"饱和脂肪碳位于 δ {lo:.1f}–{hi:.1f} ppm（{len(aliph)} 组）")
        return "；".join(parts) + "。"
    parts = [f"Predicted **{len(peaks)} ¹³C carbon signals**"]
    if carb:
        carb_s = ', '.join(f"{x['shift_ppm']:.1f}" for x in carb)
        parts.append(f'carbonyl/carboxyl carbon(s) near δ {carb_s} ppm')
    if arom:
        parts.append(f"{len(arom)} aromatic/sp² signals")
    if aliph:
        parts.append(f"{len(aliph)} aliphatic/sp³ signals")
    return "; ".join(parts) + "."


def _normalize_text(text):
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\ufeff]', '', str(text))
    return (cleaned.replace('，', ',').replace('；', ';')
            .replace('：', ':').replace('（', '(').replace('）', ')').strip())


def normalize_smiles(raw):
    text = _normalize_text(str(raw))
    if ':' in text and text.lower().split(':', 1)[0].strip() in ('smiles', 'mol', 'structure', '分子'):
        text = text.split(':', 1)[1].strip()
    key = text.lower()
    if key in COMMON_MOLECULES:
        return COMMON_MOLECULES[key]
    # If input looks like a chemical name (contains Chinese or spaces without SMILES symbols), try PubChem
    if any('\u4e00' <= ch <= '\u9fff' for ch in text) or (' ' in text and not any(c in text for c in '=#[]()@')):
        resolved = _resolve_name_pubchem(text)
        if resolved:
            return resolved
    return text.split()[0] if (' ' in text and not text.startswith('[')) else text


_CHEM_MORPHEMES = set('对邻间甲乙丙丁戊己庚辛壬癸二三四五六七八九十氯溴氟碘硝氨羟酸醛酮酯醚醇胺腈苯环亚异叔仲正顺反氧硫磷硼硅杂联双多单聚酚萘蒽菲啶咯喃吩唑哚啉')


def _extract_molecule_from_prompt(text, embedded, *, resolve_names=True):
    '''Extract (smiles, display_name, unresolved_candidate) without false substring matches.'''
    if embedded and embedded.get('smiles'):
        raw_s = str(embedded['smiles']).strip()
        return normalize_smiles(raw_s), raw_s, None

    # "UV-Vis of acetone in methanol" has one analyte. Do not let the
    # longer solvent name win the dictionary match.
    if _UV_REQUEST.search(text):
        text = _UV_MEDIUM.sub(' ', text)
    lower = text.lower()
    # 1. Explicit SMILES token in parentheses or standalone (e.g. (CCO), O=C(O)c1ccccc1)
    for raw_tok in re.findall(r'[A-Za-z0-9@+\-\[\]\(\)\\/=#%]+', text):
        tok = raw_tok
        # Strip matching outer enclosing parentheses like '(CCO)' -> 'CCO' while preserving internal branches like 'CC(=O)O'
        while tok.startswith('(') and tok.endswith(')') and len(tok) > 2:
            inner = tok[1:-1]
            depth = 0
            balanced = True
            for ch in inner:
                if ch == '(': depth += 1
                elif ch == ')':
                    depth -= 1
                    if depth < 0:
                        balanced = False
                        break
            if balanced and depth == 0:
                tok = inner
            else:
                break
        tl = tok.lower()
        if re.fullmatch(r't[12]|[123]d|(?:1h|13c|31p|19f)(?:/(?:1h|13c|31p|19f))+', tl):
            continue
        if tl in ('nmr', 'hsqc', 'ppm', 'cdcl3', 'dmso', 'dmso-d6', 'cd3od', 'd2o', 'c6d6', 'raman', 'smiles', '1h', '13c', '31p', '19f', '11b', '29si', 'ms/ms', 'rsi', 'ir', 'script', 'alert(1)', 'alert'):
            continue
        if 'script' in tl or 'alert(' in tl or 'drop' in tl or 'select' in tl:
            continue
        if (re.match(r'(?:\[|Br|Cl|[BCNOFPSIcbnops])', tok) and
                re.fullmatch(r'(?:\[[^\]]+\]|Br|Cl|[BCNOFPSIcbnops0-9@+%()=/\\#-])+', tok)):
            if tok == 'O' and (raw_tok == '(O)' or re.search(r'\bSMILES\s*[:=]?\s*O(?![a-zA-Z0-9])', text)):
                return tok, tok, None
            if len(tok) >= 2 and (not tok.islower() or any(c.isdigit() for c in tok)) and tok.count('(') == tok.count(')'):
                return tok, tok, None

    # 2. Boundary-aware Chinese / English dictionary match (longest match first)
    for name, smi in sorted(COMMON_MOLECULES.items(), key=lambda kv: -len(kv[0])):
        is_cn = any('\u4e00' <= ch <= '\u9fff' for ch in name)
        if is_cn:
            idx = text.find(name)
            while idx != -1:
                prev_ch = text[idx - 1] if idx > 0 else ''
                next_ch = text[idx + len(name)] if idx + len(name) < len(text) else ''
                # Reject if immediately bordered by another chemical morpheme (prevents matching '苯' inside '对苯二甲酸'!)
                # In 请对乙醇的氢谱归属, 对 is a preposition. Preserve the boundary in 对苯二甲酸.
                preposition = (prev_ch == '对' and re.fullmatch(
                               r'(?:请|帮我|请帮我)?(?:用(?:上传的)?(?:附件|谱图))?(?:分别|依次)?对', text[:idx].strip())
                               and re.match(r'的|作|做|进行|预测|计算|和|与|以及|[\s,;、]|$', text[idx+len(name):]))
                if (prev_ch not in _CHEM_MORPHEMES or preposition) and next_ch not in _CHEM_MORPHEMES:
                    return smi, name, None
                idx = text.find(name, idx + 1)
        else:
            if re.search(r'(?<![a-z0-9-])' + re.escape(name) + r'(?![a-z0-9-])', lower):
                return smi, name, None

    if re.search(r'(?:^|预测|计算|比较|分析|算|测|对)\s*水(?:$|的|[，,、和与]|分子|[谱峰])', text):
        return 'O', '水', None
    if not resolve_names:
        return None, None, None
    # 3. Extract candidate unknown Chinese chemical noun span and try PubChem before refusing honestly
    cleaned = re.sub(
        r'(请帮我|帮我|请问|预测|计算|估算|估计|分析|生成|查看|指认|归属|验证|继续|重试|再试|一下|一下下|一个|这个|分子|化合物|的|由|从|在|中|里|和|与|及|还有|以及|氢谱|碳谱|磷谱|氟谱|硼谱|硅谱|核磁共振|核磁|化学位移|质子积分|积分|裂分|红外|拉曼|振动光谱|质谱|二级质谱|能隙|带隙|前线轨道|理论|谱图|光谱|交叉峰|实测|峰位|峰表|谱)',
        ' ',
        text,
    )
    cn_spans = [s.strip() for s in re.findall(r'[\u4e00-\u9fff]{2,20}', cleaned) if s.strip()]
    for cand in sorted(cn_spans, key=len, reverse=True):
        resolved = _resolve_name_pubchem(cand)
        if resolved:
            return resolved, cand, None
    if cn_spans:
        return None, None, cn_spans[0]

    # 4. English 'of <chemical name>' pattern -> PubChem
    m_of = re.search(r'\bof\s+([a-zA-Z0-9,\-\s]{3,48}?)(?:\s+in\s+|\s+nmr|\s+spectrum|\s+spectra|[.?!,]|$)', text, re.I)
    if m_of:
        cand = m_of.group(1).strip()
        resolved = _resolve_name_pubchem(cand)
        if resolved:
            return resolved, cand, None
        return None, None, cand

    return None, None, None


_PEAK_NUMBER = r'[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'


def _numeric_shift(value):
    if isinstance(value, str):
        value = value.strip().replace('−', '-')
        if not re.fullmatch(_PEAK_NUMBER, value):
            raise ValueError('Enter a finite numeric ppm shift')
        value = float(value)
    if not finite_number(value):
        raise ValueError('Enter a finite ppm shift between -10000 and 10000')
    return float(value)


def parse_peaks_list(raw):
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, dict):
                item = item.get('ppm', item.get('shift_ppm'))
            out.append(_numeric_shift(item))
        return out
    if isinstance(raw, str):
        text = _normalize_text(raw).replace('−', '-')
        text = re.sub(r'^.*?(?:δ|delta)\s*', '', text, flags=re.I)
        stripped = re.sub(r'\([^)]*\)', ' ', text)
        nums = [float(x) for x in re.findall(_PEAK_NUMBER, stripped)]
        if nums:
            return nums
    return raw


_PEAK_SERIES = re.compile(
    rf'(?<![A-Za-z0-9.]){_PEAK_NUMBER}(?:(?:\s*[,、/;]\s*|\s+){_PEAK_NUMBER})*(?![A-Za-z0-9]|\.[0-9])'
)
# A paired isotope label immediately qualifying a 2D experiment names its axes.
# Only remove the pair, leaving other 1D requests in the same clause intact.
_HC_AXES = re.compile(
    r'(?<![A-Za-z0-9\[])'
    r'(?:(?:¹H|1H)\s*[-/–—−‑]\s*(?:¹³C|13C)|(?:¹³C|13C)\s*[-/–—−‑]\s*(?:¹H|1H))'
    r'(?=\s*(?:(?:2D|二维)\s*[-–]?\s*)?(?:HSQC|HMBC)(?![a-z0-9]))', re.I
)
_HC_LABEL = re.compile(
    r'(?P<proton>1H|¹H|氢[谱峰]|质子谱|(?<![a-z0-9])H\s*[谱峰]|'
    r'\bproton(?=\s+(?:NMR|spectr\w*|(?:chemical )?shifts?|peaks?)\b))'
    r'|13C|¹³C|碳[谱峰]|(?<![a-z0-9])C\s*[谱峰]|'
    r'\bcarbon(?:-13)?(?=\s+(?:NMR|spectr\w*|(?:chemical )?shifts?|peaks?)\b)', re.I
)

_CANDIDATE_TOKEN = (r'(?-i:(?=[BCNOFPSIcbnops\[])(?:\[[A-Za-z0-9@+:#-]+\]|Br|Cl|[BCNOFPSIcbnops0-9@+%()=/\\#-]|\.(?=[BCNOFPSIcbnops\[]))+'
                    r'(?![a-zA-Z0-9]))')
_CANDIDATE_LIST = re.compile(
    r'(?:候选(?:分子|结构|列表|集)?|\bcandidates?(?:\s+(?:molecules|structures|list))?\b)'
    r'\s*(?:SMILES)?\s*[:=]?\s*'
    rf'(?P<items>{_CANDIDATE_TOKEN}(?:\s*(?:[,、;和与]|\band\b)\s*{_CANDIDATE_TOKEN})+)', re.I)
_SOLVENT_NAMES = {name.lower(): name for name in (
    'CDCl3', 'DMSO-d6', 'CD3OD', 'D2O', 'acetone-d6', 'C6D6', 'pyridine-d5', 'CD3CN', 'CD2Cl2', 'THF-d8')}
_SOLVENT_LABEL = re.compile(r'(?<![a-z0-9])(?:' + '|'.join(_SOLVENT_NAMES) + r')(?![a-z0-9])', re.I)
_UV_REQUEST = re.compile(r'uv[\s\-_]*vis|紫外|λmax|lambda_max', re.I)
_UV_MEDIA = {
    'methanol':'MeOH', '甲醇':'MeOH', 'ch3oh':'MeOH', 'meoh':'MeOH',
    'ethanol':'EtOH', '乙醇':'EtOH', 'etoh':'EtOH',
    'dichloromethane':'CH2Cl2', '二氯甲烷':'CH2Cl2', 'ch2cl2':'CH2Cl2',
    'chloroform':'CHCl3', '氯仿':'CHCl3', 'chcl3':'CHCl3',
    'water':'H2O', '水':'H2O', 'h2o':'H2O', 'acetonitrile':'CH3CN', '乙腈':'CH3CN',
    'ch3cn':'CH3CN', 'thf':'THF', '四氢呋喃':'THF',
}
_UV_MEDIUM = re.compile(
    r'(?:\bin\s+|\bsolvent\s*[:=]\s*|在\s*|溶剂(?:为|是|[:=])\s*)'
    r'(?P<name>' + '|'.join(_UV_MEDIA) + r')(?![a-z0-9-])(?:\s*中)?', re.I)

# Separate list members without cutting numeric locants such as 1,4-dioxane.
_COORDINATOR = re.compile(r'\band\b|以及|还有|并且|[、;和与及。]|(?<!\d),|,(?!\d)|\n+', re.I)
_PAIR_IN_ORDER = re.compile(r'一一对应|按顺序对应|依次对应|\brespectively\b', re.I)
_SEPARATE_INPUTS = re.compile(
    r'⟪|⟬|候选|检索|搜索|搜库|实测|测得|跨溶剂|转移|迁移|验证|闭环|'
    r'(?<![a-z])(?:ppm|candidates?|retriev\w*|search|rank|measured|observed|transfer|verify|rsi)\b', re.I)


@dataclass
class _ListMember:
    start: int
    end: int
    text: str
    subject: tuple
    solvents: list


def _coordinated_members(text):
    """Find molecular subjects and conditions in list order, including lists of tasks."""
    if not _COORDINATOR.search(text) or _CANDIDATE_LIST.search(text):
        return []
    members = []
    start = 0
    for end in [*(_COORDINATOR.finditer(text)), None]:
        stop = end.start() if end else len(text)
        member = text[start:stop].strip()
        if member:
            subject = _extract_molecule_from_prompt(member, None, resolve_names=False)
            solvents = [_SOLVENT_NAMES[m[0].lower()] for m in _SOLVENT_LABEL.finditer(member)]
            members.append(_ListMember(start, stop, member, subject, solvents))
        start = end.end() if end else stop
    return members


def _unknown_list_subject(members):
    """Do not silently bind an unrecognized second analyte to the first one."""
    for item in members:
        if item.subject[0] or item.solvents:
            continue
        if re.search(r'未知(?:化合物|分子|物质)|未命名|unknown(?:compound|molecule)?\b', item.text, re.I):
            return True
        if re.search(r'(?:^|预测|计算|算|测|给|对)[A-Za-z][A-Za-z0-9-]{2,}的', item.text) and not re.search(
                r'谱|NMR|HSQC|HMBC|COSY|UV-?Vis|NOE|[0-9]H|13C|MS|IR', item.text.split('的')[0], re.I):
            return True
        if re.search(r'[\u4e00-\u9fff]+[醇酮酸酯醛苯醚胺烷腈](?:的|$)', item.text):
            return True
        if re.search(r'\b[a-z][a-z0-9-]{2,}(?:ane|ene|yne|anol|enol|anone|amine|aldehyde|azole|ether| acid)'
                     r'(?=\s*(?:[.?!]|$|in\b))', item.text, re.I):
            return True
    return False


def _expand_predictions(items, variants, order):
    """Bind any assignments to the same variant as the source prediction."""
    expanded = []
    for i, variant in enumerate(variants):
        for task, inputs in items:
            source = 'nmr.forward.' + inputs['nucleus'] if task == 'nmr.assignment' and order else task
            if not order or source == order[i]:
                expanded.append((task, {**inputs, **variant}))
    return expanded


def _transfer_fields(text, proton, carbon):
    fields = {}
    if proton != carbon:
        fields['nucleus'] = '1H' if proton else '13C'
    labels = list(_SOLVENT_LABEL.finditer(text))
    if len(labels) == 2:
        first, second = labels
        between = text[first.end():second.start()]
        if re.search(r'(?:\bfrom|从|来自)\s*$', between, re.I):
            first, second = second, first
        if re.search(r'(?:\b(?:to|from)|从|来自|到|至|→|->|转移为)\s*$', between, re.I):
            fields.update(source_solvent=_SOLVENT_NAMES[first[0].lower()],
                          target_solvent=_SOLVENT_NAMES[second[0].lower()])
    shifts = _SOLVENT_LABEL.sub(' ', text.replace('−','-'))
    matches = re.findall(rf'(?<![a-z0-9.+-])({_PEAK_NUMBER})\s*ppm(?![a-z])', shifts, re.I)
    if len(matches) == 1 and not re.search(r'\d\s*(?:[,、;~–—-]|至)\s*[+-]?\d', shifts):
        fields['source_ppm'] = _numeric_shift(matches[0])
    return fields

_OPTICAL_NUMBER = _PEAK_NUMBER
_OPTICAL_PEAK_SERIES = re.compile(
    rf'(?<![A-Za-z0-9.\-])(?P<values>{_OPTICAL_NUMBER}(?:(?:\s*[,、/]\s*|\s+and\s+|\s*[和及]\s*){_OPTICAL_NUMBER})*)'
    r'\s*(?P<unit>nm|eV|cm(?:\s*\^?\s*[-−]\s*1|⁻¹))(?![a-z0-9])', re.I)
_OPTICAL_UNITS = {'nm':'peaks_nm', 'ev':'peaks_ev'}
_PEAK_RANGE = re.compile(rf'{_OPTICAL_NUMBER}\s*(?:(?:nm|ev|cm(?:\^?[-−]1|⁻¹))\s*)?(?:[-–—~至到]|\bto\b)\s*(?=\d)', re.I)


def _optical_retrieval_peaks(text):
    if not re.search(r'检索|搜索|匹配|搜库|search|retriev|match', text, re.I):
        return {}
    if (not re.search(r'峰|吸收|紫外|红外|\b(?:peaks?|bands?|absorption|uv[- ]?vis|ir)\b', text, re.I)
            or re.search(r'质谱|拉曼|荧光|串联|碰撞|激发|raman|fluorescen|collision|excitation|\bms\b', text, re.I)):
        return {}
    fields = {}
    for match in _OPTICAL_PEAK_SERIES.finditer(text):
        key = _OPTICAL_UNITS.get(match['unit'].lower(), 'peaks_cm1')
        fields.setdefault(key, []).extend(float(v) for v in re.findall(_OPTICAL_NUMBER, match['values']))
    return fields


def _optical_peaks_need_clarification(text, measured, fields):
    uv = any(key in fields for key in ('peaks_nm', 'lambda_max_nm', 'peaks_ev', 'spectrum'))
    ir = 'peaks_cm1' in fields or 'wavenumbers' in fields
    if ir and uv:
        return True
    if measured and (_PEAK_RANGE.search(text) or any(not math.isfinite(x) or x <= 0
                                                     for values in measured.values() for x in values)):
        return True
    return bool((ir and re.search(r'紫外|uv[\s-]*vis', text, re.I)) or
                (uv and re.search(r'红外|(?<![a-z])ir(?![a-z])', text, re.I)))


def _assignment_peaks(text, embedded, smiles):
    fields = embedded or {}
    by_nucleus = {}
    for nucleus, aliases in [('1H', ('1H', 'nmr_h', 'peaks_1h')), ('13C', ('13C', 'nmr_c', 'peaks_13c'))]:
        for alias in aliases:
            if fields.get(alias):
                values = parse_peaks_list(fields[alias])
                if isinstance(values, list):
                    by_nucleus[nucleus] = values
                    break
    if by_nucleus:
        return [peak for values in by_nucleus.values() for peak in values], by_nucleus
    if fields.get('peaks_ppm') is not None:
        values = parse_peaks_list(fields['peaks_ppm'])
        return values if isinstance(values, list) else [], {}

    text = re.sub(r'\{[\s\S]*\}', ' ', text).replace('−', '-')
    if smiles:
        text = text.replace(smiles, ' ')
    text = re.sub(r'\((?:s|d|t|q|m|br|dd|dt|td|ddd)\b[^)]*\)', ' ', text, flags=re.I)
    labels = list(_HC_LABEL.finditer(text))
    segments = [(None, text[:labels[0].start()] if labels else text)]
    for index, label in enumerate(labels):
        end = labels[index + 1].start() if index + 1 < len(labels) else len(text)
        segments.append(('1H' if label.group('proton') else '13C', text[label.end():end]))
    peaks = []
    for nucleus, segment in segments:
        for series in _PEAK_SERIES.finditer(segment):
            before, after = segment[:series.start()], segment[series.end():]
            if re.match(r'\s*(?:MHz|Hz|K\b|°C|℃|H\b|eV|nm)', after, re.I):
                continue
            numbers = re.findall(_PEAK_NUMBER, series.group())
            if (len(numbers) == 1 and not re.match(r'\s*ppm', after, re.I)
                    and not (nucleus and not before.strip())
                    and not re.search(r'(?:[:=δ]|归属|指认|峰(?:位)?|\bat|\bpeaks?)\s*$', before, re.I)):
                continue
            values = [float(number) for number in numbers]
            peaks.extend(values)
            if nucleus:
                by_nucleus.setdefault(nucleus, []).extend(values)
    return peaks, by_nucleus


class WarmWorkerPool:
    """Persistent JSON-line subprocess pool per interpreter to eliminate cold-start latency."""
    worker_module = 'online_api.warm_worker'
    def __init__(self, cwd):
        self.cwd = cwd
        self._procs = {}
        self._locks = {}
        self._guard = threading.Lock()
        self.closed = False

    def close(self):
        """Stop this service's workers, including any still loading models."""
        with self._guard:
            self.closed = True
            workers = list(self._procs.values())
            self._procs.clear()
        for proc in workers:
            if proc.poll() is None:
                proc.terminate()
        for proc in workers:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
            for pipe in (proc.stdin, proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass

    def _get_lock(self, key):
        with self._guard:
            if key not in self._locks:
                self._locks[key] = threading.Lock()
            return self._locks[key]

    def active_workers(self):
        """Return public worker types without exposing interpreter paths."""
        return [key[1] if isinstance(key, tuple) else 'model'
                for key, proc in self._procs.copy().items() if proc.poll() is None]

    @staticmethod
    def decode_result(line):
        payload = json.loads(line.removeprefix('OMS_WARM_V1:'))
        if not payload.get('ok'):
            raise ValueError((payload.get('error') or '').strip() or 'Model execution failed')
        return clean(payload['result'])

    def _spawn(self, python_exe, threads='1'):
        env = {**os.environ, 'PYTHONPATH': str(self.cwd / 'src') + os.pathsep + str(self.cwd),
               'OMP_NUM_THREADS': threads, 'OPENBLAS_NUM_THREADS': threads, 'MKL_NUM_THREADS': threads,
               'MALLOC_ARENA_MAX': '2', 'PYTHONWARNINGS': 'ignore'}
        for key in ('OPENAI_API_KEY', 'TOKENPLAN_API_KEY', 'DEEPSEEK_API_KEY'):
            env.pop(key, None)
        return subprocess.Popen(
            [python_exe, '-u', '-m', self.worker_module],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1, cwd=self.cwd, env=env,
        )

    def call(self, python_exe, module, inputs, timeout=150.0):
        is_geo = module in ('online_api.geometry', 'online_api.vib_gap', 'online_api.transpeaknet')
        is_ms = module in ('online_api.ms', 'online_api.ms_tools')
        pool_key = (python_exe, 'geo') if is_geo else ((python_exe, 'ms') if is_ms else python_exe)
        lock = self._get_lock(pool_key)
        with lock:
            for attempt in range(2):
                with self._guard:
                    if self.closed:
                        raise ValueError('Model service is shutting down')
                    proc = self._procs.get(pool_key)
                    if proc is None or proc.poll() is not None:
                        proc = self._spawn(python_exe, threads='2' if (is_geo or is_ms) else '1')
                        self._procs[pool_key] = proc
                try:
                    proc.stdin.write(json.dumps({'module': module, 'inputs': inputs}, allow_nan=False) + '\n')
                    proc.stdin.flush()
                    deadline = time.monotonic() + timeout
                    while True:
                        rem = deadline - time.monotonic()
                        if rem <= 0:
                            raise TimeoutError(f'Warm worker timed out after {int(timeout)}s ({module})')
                        ready, _, _ = select.select([proc.stdout], [], [], min(rem, 5.0))
                        if not ready:
                            if proc.poll() is not None:
                                raise RuntimeError(f'Warm worker exited unexpectedly (rc={proc.returncode})')
                            continue
                        line = proc.stdout.readline()
                        if not line:
                            raise RuntimeError(f'Warm worker closed stdout unexpectedly ({module})')
                        if line.startswith('OMS_WARM_V1:'):
                            return self.decode_result(line)
                except ValueError:
                    raise
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except Exception:
                        pass
                    with self._guard:
                        self._procs.pop(pool_key, None)
                    if attempt == 1:
                        raise
from online_api import ms_tools
from online_api.v7_catalog import V7_TASK_CATALOG, V7_TASK_IDS

V7_TASKS = set(V7_TASK_IDS)
MS_PEAK_HYDRATE_TASKS = ms_tools.SEARCH | {ms_tools.GENERATE} | {'ms.annotation.magma', 'ms.fingerprint.predict', 'ms.transfer.cross_instrument', 'ms.generation.denovo', 'ms.retrieval.ultrams'}
MCP_TASKS = {'nmr.forward.1H', 'nmr.forward.13C', 'nmr.assignment',
             'vibrational.gap.ir_raman_hc', 'vibrational.generation', 'vibrational.generation.hc', 'vibrational.retrieval.hc',
             'ms.forward.glacier', 'ms.forward.iceberg',
             'nmr.generation.h', 'nmr.generation.c', 'nmr.generation.hc',
             'nmr.retrieval.h.s2m', 'nmr.retrieval.h.m2s',
             'nmr.retrieval.c.s2m', 'nmr.retrieval.c.m2s',
             'nmr.retrieval.hc.s2m', 'nmr.retrieval.hc.m2s'}
SOLUTION_TASKS = {f'nmr.forward.{n}' for n in ('31P', '19F', '11B', '29Si')}
MCP_TASKS |= SOLUTION_TASKS
MCP_TASKS |= {'vibrational.gap.ir', 'vibrational.gap.raman', 'vibrational.gap.ir_raman',
              'vibrational.retrieval', 'spectroscopy.reranking', 'spectroscopy.reranking.hc',
              'spectroscopy.qa', 'multispectral.spectrallm.generation', 'vibrational.retrieval.ir',
              'vibrational.retrieval.raman', 'nmr.solvent_transfer'}
GAP_TASKS = {'vibrational.gap.ir', 'vibrational.gap.raman', 'vibrational.gap.ir_raman', 'vibrational.gap.ir_raman_hc'}
SPECTRAL_CHAIN_TASKS = GAP_TASKS | {'vibrational.ir.nist_calibrate', 'vibrational.retrieval', 'vibrational.retrieval.ir', 'vibrational.retrieval.raman', 'vibrational.retrieval.hc', 'vibrational.generation', 'vibrational.generation.hc', 'spectroscopy.reranking', 'spectroscopy.reranking.hc'}
LOCAL_TASKS = ms_tools.TASKS | SOLUTION_TASKS | GAP_TASKS | V7_TASKS | {'vibrational.forward', 'nmr.hsqc.transpeaknet', 'ms.forward.glacier', 'ms.forward.iceberg'}
TASKS = MCP_TASKS | LOCAL_TASKS
_CATALOG_INPUTS = {row['task']: set(row['inputs']) for row in [*V7_TASK_CATALOG, *ms_tools.CATALOG]}
_ADDITIONAL_INPUTS = {
    'nmr.hsqc.retrieval': {'hsqc_peaks'},
    'vibrational.exp_ir.retrieval': {'peaks', 'wavenumbers'},
    'uvvis.retrieval': {'spectrum', 'lambda_max_nm'},
    'signal.denoise_peakpick': {'peaks', 'intensities', 'spectrum'},
    'ms.generation.denovo': {'precursor_mz', 'adduct', 'num_candidates'},
    'ms.fingerprint.predict': {'precursor_mz'},
    'ms.retrieval.ultrams': {'precursor_mz', 'instrument', 'mass_tolerance_da'},
    'ms.transfer.cross_instrument': {'from_instrument', 'to_instrument'},
}

_SPECTRUM_REFERENCE = re.compile(
    r'(?:上(?:一轮|一步|次|面)|刚才|前面|这些|那些|上述|这[组张]|那[组张]|该)(?:的|预测的|生成的)?\s*'
    r'(?:(?:[A-Za-z0-9¹³–-]+|紫外(?:可见)?|(?:实验)?红外|拉曼|氢|碳|质)\s*)?(?:峰|光谱|谱|结果)'
    r'|(?:用|按|根据)(?:预测|计算)?结果(?=\s*(?:做|进行)?(?:峰)?(?:检索|搜索|匹配|归属|指认))'
    r'|(?:用|按|根据)预测的(?:氢谱|碳谱|谱图?|峰表)|\bpredicted (?:1H |13C |NMR )*(?:spectrum|peaks?)\b'
    r'|\b(?:these|those|that|this|previous|last|predicted above)\s+(?:(?:predicted|UV-Vis|IR|Raman|HSQC|NMR)\s+)?(?:peaks?|spectr\w*)\b', re.I)
_ORDINAL_SOURCE = re.compile(r'第\s*([1-9]\d{0,5}|[一二两三四五六七八九十])\s*(步|张|组)')
_MOLECULE_REFERENCE = re.compile(r'它的|这个分子|同一(?:个)?分子|该分子|上述分子|\b(?:its|same molecule|this molecule|that compound|for it)\b', re.I)
_PLURAL_MOLECULES = re.compile(r'它们|这些分子|上述各?分子|这两种分子|这两个分子|\b(?:for (?:them|both)|their|both molecules)\b', re.I)
_ASSIGN_EACH = re.compile(
    r'(?:分别|各自|逐一|依次|它们|全部|两张|两组|每张|每组|都).{0,24}(?:归属|指认)|'
    r'\bassign\b.{0,40}\b(?:each|all|both|them|separately)\b', re.I)
_REPEAT_REQUEST = re.compile(r'再算一次|再做一次|重复(?:上次|上一轮|刚才)|(?:换成|换为|改用).*(?:再算|再做|呢)'
                             r'|\b(?:repeat|do (?:the same|it again)|try .+ instead|same (?:for|with))\b', re.I)
_FOLLOWUP_ACTION = re.compile(
    r'^\s*(?:再(?:算|预测|计算|测|来个|来一个)|接着(?:算|预测)|(?:那|那么)?(?:氢谱|碳谱|质谱|红外谱|拉曼谱|极化率|偶极矩)呢'
    r'|\b(?:now|also|next)\s+(?:predict|calculate|estimate)|what about (?:the )?(?:1h|13c|hsqc|ir|raman)\b)', re.I)
_SHORT_REPLACEMENT = re.compile(r'^(?:那换成|那|换成|改成|换为)?(.+?)呢[?？。!！]*$|^what about (.+?)\??$', re.I)
_NO_TOOLS = re.compile(r'(?:不需要?调用|不用调用|不要调用|别调(?:用)?)(?:任何|预测)?工具|仅文字(?:解释|回答)'
                       r'|\b(?:without calling|do not call|don[’\']t call) (?:any )?tools?\b|\bno tools? needed\b', re.I)
_EXCLUSION = re.compile(
    r'(?:请|可以|先|也|暂时)?(?:跳过|忽略|排除|(?:不要|不用|不必|无需|(?<![分区识鉴特个])别(?=再|调用|计算|预测|检索|生成|做|算)|暂不)(?:再|调用|计算|预测|检索|生成|做|算)?|不(?:计算|预测|检索|生成|做|算))'
    r'|\b(?:skip|omit|exclude|ignore|do not|don[’\']t|without (?:running|predicting|calculating)|but not)\b', re.I)
_RESUME_ACTION = re.compile(
    r'[;。!?]|\.(?=\s|$)|,\s*(?=(?:请|只|仅|再|然后|改为|计算|预测|做|算|用|解释|说明|'
    r'(?:(?:please|only|then|just)\s+)*(?:calculate|predict|run|retrieve|search|generate|estimate|assign|explain|describe)\b))'
    r'|(?:然后|随后|接着|改为|改成|只要|只需|仅需|但请|但是|只(?=算|预测|计算|做|检索)|再(?=算|预测|计算|检索))'
    r'|\b(?:but\s+(?!not\b)|instead\s+(?:of\s+)?(?=predict|calculate|run)|then\s+|(?:and|to)\s+(?=predict|calculate|run|retrieve|generate|assign|estimate))', re.I)


def _without_excluded_actions(intent):
    """Remove explicitly declined actions before extracting molecules, inputs and tasks."""
    intent = re.sub(r'(?:不要|不用|别)跳过|\b(?:do not|don[’\']t) skip\b', ' ', intent, flags=re.I)
    if not _EXCLUSION.search(intent):
        return intent, []
    # In "氢谱要算，碳谱不要算", the declined subject precedes its verb.
    intent = re.sub(r'(^|[,;。]|然后|但)([^,;。⟪]{1,90}?(?:谱|峰|偶极矩|极化率|能隙|保留时间))\s*'
                    r'(?:暂时|先)?(?:不(?:用|必|要)?|别)(?:再)?(?:计算|预测|检索|做|算)(?=[,;。!?？]|$)',
                    r'\1跳过\2', intent)
    parts = []
    excluded = []
    start = 0
    for match in _EXCLUSION.finditer(intent):
        if match.start() < start:
            continue
        prefix = intent[start:match.start()].rstrip(' ,;')
        prefix = re.sub(r'\b(?:and|but)\s*$', '', prefix, flags=re.I)
        parts.append(prefix)
        boundary = _RESUME_ACTION.search(intent, match.end())
        start = boundary.start() if boundary else len(intent)
        excluded.append(intent[match.start():start])
    parts.append(intent[start:])
    return ' '.join(parts).strip(' ,;。.!?？'), excluded


_CONDITION_WORD = re.compile(r'如果|若(?:是)?|假如|只有|仅当|\b(?:if|unless|provided that)\b', re.I)
_METHOD_QUESTION = re.compile(r'\b(?:explain how|how (?:do|does|should|could|can|would) (?:I|one|we))\b'
                              r'|如何|怎么(?:样)?(?:估算|预测|计算|判断|检索)', re.I)
_COMPARISONS = {
    operator.ge: ('>=','≥','大于等于','不低于','不小于','至少','at least','no less than','not less than','not below','greater than or equal to'),
    operator.le: ('<=','≤','小于等于','不高于','不大于','不超过','最多','至多','at most','no more than','not greater than','not above','less than or equal to'),
    operator.gt: ('>','大于','高于','超过','greater than','above','exceeds'),
    operator.lt: ('<','小于','低于','少于','less than','below'),
    operator.eq: ('==','=','等于','equal to','equals'),
    operator.ne: ('!=','≠','不等于','not equal to'),
}
_COMPARE_OP = {word:func for func,words in _COMPARISONS.items() for word in words}
_CONDITION_VALUE = re.compile(
    r'(?P<subject>.*?)\s*(?P<op>' + '|'.join(map(re.escape, sorted(_COMPARE_OP, key=len, reverse=True))) +
    r')\s*(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?P<unit>Debye|D|eV|Å³|Å\^?3|A\^?3|min(?:utes?)?|分钟)?', re.I)
_CONDITION_PROPERTIES = {
    'vibrational.dipole': ('dipole_moment_debye', 'D', r'偶极矩|dipole(?: moment)?', {'d','debye'}),
    'vibrational.polarizability': ('isotropic_polarizability_a3', 'Å³', r'极化率|polarizability', {'å³','å3','å^3','a3','a^3'}),
    'chromatography.hplc_rt': ('retention_time_min', 'min', r'保留时间|retention time', {'min','minute','minutes','分钟'}),
    **{task: ('gap_ev', 'eV', r'能隙|带隙|(?:homo.lumo |band )?gap', {'ev'}) for task in GAP_TASKS},
}
_DECLINED_MODELS = ContextVar('declined_models', default=())
_GENERIC_MS = ContextVar('generic_ms', default=False)
_PROTON_LIST = ContextVar('nmrgym_proton', default=False)


def _check_model_allowed(task, inputs):
    if any(task == name and (not smiles or smiles == inputs.get('smiles')) for name, smiles in _DECLINED_MODELS.get()):
        raise ValueError(f'The request excludes {task}. Supply measured inputs for this step.')


def _conditional_request(intent):
    """Return the prerequisite and guarded action for a single scalar comparison."""
    markers = list(_CONDITION_WORD.finditer(intent))
    if not markers:
        return None
    if len(markers) != 1 or re.search(r'否则|不然|\b(?:else|otherwise|unless)\b', intent, re.I):
        return {}
    marker = markers[0]
    before = re.sub(r'(?:\band\s+then|\bthen|然后|随后|接着|\bonly)\s*$', '',
                    intent[:marker.start()].rstrip(' ,;。'), flags=re.I).strip(' ,;。')
    rest = intent[marker.end():].strip()
    match = _CONDITION_VALUE.match(rest)
    if not match:
        return {}
    subject = match['subject'].strip()
    if re.search(r'(?:不是|没有|并非|不|未|\bnot|\bnever)\s*$', subject, re.I):
        return {}
    limit = float(match['number'])
    if not math.isfinite(limit):
        return {}
    suffix = rest[match.end():].strip()
    if suffix and not re.match(r'^(?:[,;]|才|再|就|则|时|才会|\bthen\b)', suffix, re.I):
        return {}
    action = re.sub(r'^(?:(?:[,;]|才会|才|再|就|则|时|\bthen\b)\s*)+', '', suffix, flags=re.I)
    if not action:
        # Postfix form: "calculate X, then predict Y only if X exceeds …".
        actions = re.split(r'\s*(?:[,;]\s*(?:然后|再)?|然后|\bthen\b)\s*', before, flags=re.I)
        actions = [piece.strip() for piece in actions if piece.strip()]
        if not actions:
            return {}
        before, action = ', then '.join(actions[:-1]), actions[-1]
    # Additional clauses need their own explicitly scoped condition.
    if not action or re.search(r'然后|随后|接着|最后|(?:[,;]\s*)?再(?:计算|预测|算|检索)|\bthen\b|\band\s+(?=predict|calculate|run|retrieve)', action, re.I):
        return {}
    property_tasks = {task for task, (_, _, pattern, _) in _CONDITION_PROPERTIES.items()
                      if re.search(pattern, subject, re.I)}
    if subject and not property_tasks and not re.fullmatch(r'(?:它|结果|其|该值|该结果|前一步的结果|it|(?:the )?(?:value|result))(?:\s+is)?', subject, re.I):
        return {}
    if not before:
        if not property_tasks:
            return {}
        before = ('计算' if re.search(r'[\u4e00-\u9fff]', subject) else 'Calculate ') + subject
    return {'before':before, 'action':action, 'subject':subject, 'tasks':property_tasks,
            'op':match['op'].lower(), 'threshold':limit, 'unit':(match['unit'] or '').lower()}
_FORWARD_RETRIEVAL = {
    'uvvis.forward': ('uvvis.retrieval', 'UV-Vis'),
    'vibrational.forward': ('vibrational.retrieval', 'IR + Raman'),
    'vibrational.exp_ir.forward': ('vibrational.exp_ir.retrieval', 'IR'),
    'nmr.hsqc.transpeaknet': ('nmr.hsqc.retrieval', 'HSQC'),
    'ms.eims.forward': ('ms.eims.retrieval', 'EI-MS'),
    'ms.forward.glacier': ('ms.retrieval.ultrams', 'MS/MS'),
    'ms.forward.iceberg': ('ms.retrieval.ultrams', 'MS/MS'),
    ms_tools.PREDICT: ('ms.retrieval.ultrams', 'MS/MS'),
    'nmr.forward.1H': ('nmr.retrieval.h.s2m', '1H NMR'),
    'nmr.forward.13C': ('nmr.retrieval.c.s2m', '13C NMR'),
}
_NMR_FORWARD_CHANNELS = {'nmr.forward.1H':'h_nmr', 'nmr.forward.13C':'c_nmr'}
_NMR_QUERY_ALIASES = {
    'h_nmr': ('h_nmr', '1H', '1h', 'nmr_h', 'peaks_1h', 'h_peaks', 'h_shifts', 'proton'),
    'c_nmr': ('c_nmr', '13C', '13c', 'nmr_c', 'peaks_13c', 'c_peaks', 'c_shifts', 'carbon'),
}
_NMR_JOINT_TASKS = {'nmr.retrieval.hc.s2m', 'nmr.generation.hc'}
_CLAUSE_INPUT_CLARIFICATIONS = {'measured_peaks', 'nmr_candidates', 'nmr_formula', 'assignment_labels'}
_BOTH_SPECTRA = re.compile(
    r'(?:这|那|上述|前面(?:的)?|刚才(?:的)?)?两(?:张|组|种)?(?:光谱|谱|峰)'
    r'|\bboth\s+(?:(?:of|the|these|those|predicted)\s+)*(?:spectra|peak lists)\b', re.I)

_SPECTRUM_FIELDS = {'peaks', 'peaks_ppm', 'peaks_nm', 'peaks_ev', 'peaks_cm1', 'hsqc_peaks',
                    'lambda_max_nm', 'wavenumbers', 'query', 'spectrum', 'ir', 'raman'}
_PLAN_DATA_FIELDS = _SPECTRUM_FIELDS | {'smiles', 'xyz', 'signal', 'components', 'intensities', 'y',
                                       'measured_mz', 'mz', 'precursor_mz', 'exact_mass'}

_ALTERNATIVE_SPECTRUM_INPUTS = {
    'uvvis.retrieval': {'spectrum', 'peaks_nm', 'lambda_max_nm', 'peaks_ev'},
    'vibrational.exp_ir.retrieval': {'peaks_cm1', 'peaks', 'wavenumbers'},
    'nmr.hsqc.retrieval': {'peaks', 'hsqc_peaks', 'hsqc'},
}


_UPLOAD_CHANNELS = {'nmr_h', 'nmr_c', 'hsqc_peaks', 'ir', 'raman'}
_UPLOAD_NUCLEI = {'1H': 'nmr_h', '13C': 'nmr_c'}


_UPLOAD_LABELS = {'nmr_h':'¹H', 'nmr_c':'¹³C', 'ir':'IR', 'raman':'Raman', 'hsqc_peaks':'HSQC'}
_FILE_ONLY_PROMPT = '请查看这些附件，帮我分析其中的分子或波谱信息。'
_XYZ_REFERENCE = re.compile(r'(?<![a-z0-9])xyz(?![a-z0-9])|(?:三维|上传的|这份|刚才的)?坐标|构象|\b(?:conformer|coordinates|geometry)\b', re.I)
_XYZ_ACTION = re.compile(r'红外|拉曼|振动光谱|能隙|带隙|前线轨道|homo.?(?:lumo)|(?<![a-z])ir(?![a-z])|raman|vibrational|\bgap\b', re.I)
_XYZ_LEGACY = '[附带分子 XYZ 坐标]'
_XYZ_TASKS = GAP_TASKS | {'vibrational.forward'}
_XYZ_REPEAT_ACTIONS = {
    'vibrational.forward':('预测理论红外和拉曼光谱', 'predict theoretical IR and Raman spectra'),
    'vibrational.gap.ir':('根据红外估算能隙', 'estimate the gap from IR'),
    'vibrational.gap.raman':('根据拉曼估算能隙', 'estimate the gap from Raman'),
    'vibrational.gap.ir_raman':('根据红外和拉曼估算能隙', 'estimate the gap from IR and Raman'),
    'vibrational.gap.ir_raman_hc':('根据红外、拉曼和核磁估算能隙', 'estimate the gap from IR, Raman and NMR'),
}


def _xyz_repeat(payload, context, zh):
    tasks = context.get('tasks') or []
    if (not tasks or not set(tasks) <= _XYZ_TASKS or context.get('step_conditions') or
            any(row.get('status') != 'completed' or row.get('inputs', {}).get('reference_profile')
                for row in context.get('task_outcomes', []))):
        return {**payload, '_upload_issue':('请说明要对这份 XYZ 进行的计算。' if zh else
                                            'Specify which calculation to run on the XYZ conformer.')}
    prompt = ('，然后' if zh else ' then ').join(_XYZ_REPEAT_ACTIONS[t][0 if zh else 1] for t in tasks)
    return {**payload, 'prompt':prompt}


_UPLOAD_REFERENCE = re.compile(r'上传|附件|文件|导入|\b(?:upload(?:ed|s)?|files?|attached|attachment[s]?)\b', re.I)
_GAP_REQUEST = re.compile(r'homo[\s\-–—_]*lumo|能隙|带隙|前线轨道|band\s*gap|(?<![a-z])gap(?![a-z])', re.I)
_MEASURED_GRID = re.compile(r'实测|测得|实验(?:的)?\s*(?:红外|拉曼|谱|光谱|ir|raman)|\b(?:measured|observed|experimental)\b', re.I)
_UPLOAD_HELP = re.compile(r'(?:怎么|如何|怎样)\s*(?:才能|可以|能)?\s*(?:上传|导入)|'
                          r'\bhow (?:to|(?:do|can|should) (?:I|we)) (?:upload|attach|import)\b', re.I)
_UPLOAD_ACTION = re.compile(
    r'归属|指认|检索|搜索|搜库|解谱|候选排序|生成|重排|能隙|带隙|校准|'
    r'assign|retriev|search|rank|generat|calibrat|\bgap\b', re.I)
_SINGLE_UPLOAD = re.compile(r'(?:这一?|那一?)张(?:光谱|谱|峰表)|\b(?:this|that) (?:spectrum|peak list)\b', re.I)
_ASSIGN_ACTION = re.compile(r'归属|指认|assign', re.I)
_PREDICT_ACTION = re.compile(r'预测|计算|估算|\b(?:predict|calculate|estimate)\b', re.I)
_SHARED_UPLOAD = re.compile(
    r'同一(?:份|张|组|套)(?:实测|上传的)?(?:氢谱|碳谱|峰表|谱图?|附件|HSQC|1H|13C)|'
    r'\bsame (?:uploaded |measured )?(?:1H |13C |HSQC |NMR )*(?:spectrum|peak list|file)\b', re.I)
_ADD_UPLOAD = re.compile(r'补充|补上|补交|追加|再传|再上传|补|同一(?:个)?样品的|add(?:ing)?\b|also\b', re.I)
_CHANNEL_LABEL = r'氢谱|碳谱|拉曼|红外|¹H|¹³C|1H|13C|IR|Raman|HSQC'
_CHANNEL_SUFFIX = r'(?:\s*(?:NMR|光谱|谱图|谱|峰表|文件|附件|spectra|spectrum|peak list|file))*'
_UPLOAD_SUPPLEMENT = re.compile(
    r'(?:补充|补上|补交|追加|再传|再上传|这是|附上|上传|补|add(?:ing)?|here (?:is|are)|also|upload(?:ing)?)?'
    r'\s*(?:同一(?:个)?样品的|缺少的|另一张|the missing\s+)?'
    rf'(?P<label>{_CHANNEL_LABEL}|附件|文件|峰表|谱图){_CHANNEL_SUFFIX}(?:在这里)?[。.!！]?', re.I)


def _supplement_prompt(text):
    text = _normalize_text(text)
    return text == _normalize_text(_FILE_ONLY_PROMPT) or bool(_UPLOAD_SUPPLEMENT.fullmatch(text))


def _supplement_channel(text):
    match = _UPLOAD_SUPPLEMENT.fullmatch(text)
    if match:
        return {'氢谱':'nmr_h', '碳谱':'nmr_c', '1h':'nmr_h', '¹h':'nmr_h', '13c':'nmr_c', '¹³c':'nmr_c',
                'ir':'ir', '红外':'ir', 'raman':'raman', '拉曼':'raman', 'hsqc':'hsqc_peaks'}.get(match['label'].lower())


def _upload_caption_item(text):
    """Recognize one sample with one or more channel names, without a task verb."""
    match = re.fullmatch(
        r'(?:这是|这里是|附件是|附件为|补充|补上|补交|追加|再上传|再传|上传|附上|测得|补)?\s*(.+?)的\s*(?:实测的?|实验的?)?(.+?)[。.!！]?',
        text, re.I)
    if not match:
        match = re.fullmatch(
            r'(?:(?:add(?:ing)?|here (?:is|are)|upload(?:ing)?)\s+)?(?:the )?(?:(?:experimental|measured) )?(.+?) (?:of|for) (.+?)[.!]?',
            text, re.I)
        if not match:
            return {}
        labels, name = match.groups()
    else:
        name, labels = match.groups()
    channels = [_supplement_channel(part.strip()) for part in _COORDINATOR.split(labels)]
    if None in channels or len(set(channels)) != len(channels):
        return {}
    name = name.strip()
    smiles, recognized, _ = _extract_molecule_from_prompt(name, None, resolve_names=False)
    if smiles and recognized.lower() == name.lower():
        return dict.fromkeys(channels, smiles)
    return {}


def _labelled_upload(text):
    """Recognize captions without treating the attached measurements as prediction requests."""
    if not re.search(_CHANNEL_LABEL, text, re.I) or _UPLOAD_ACTION.search(text) or _PREDICT_ACTION.search(text):
        return {}
    single = _upload_caption_item(text)
    if single:
        return single
    caption = {}
    for part in _COORDINATOR.split(text.strip('。.!！')):
        item = _upload_caption_item(part.strip())
        if not item or item.keys() & caption.keys():
            return {}
        caption.update(item)
    return caption


def _assignment_of_labelled_files(text):
    """Only inherit caption subjects when the follow-up names no other sample."""
    rest = _HC_LABEL.sub(' ', text)
    rest = re.sub(r'请|帮我|用|根据|对|附件|刚才|上传|中|的|这|两|张|组|份|峰表|谱图?|分别|都|做|进行|峰位?|归属|指认|'
                  r'HSQC|交叉|光谱|\b(?:please|use|using|the|these|two|both|each|uploaded|attached|attachments?|files?|nmr|'
                  r'spectra|spectrum|assign|peaks?|separately|and|of)\b', '', rest, flags=re.I)
    return not rest.strip(' ,;、。.！!')


def _gap_of_labelled_files(text):
    """Avoid interpreting an upload reference as a new molecule name."""
    rest = _GAP_REQUEST.sub(' ', text)
    rest = re.sub(r'请|帮我|用|按|根据|给|把|从|附件|文件|刚才|上传|中|里|的|这|那|两|张|组|份|'
                  r'光谱|谱图?|红外|拉曼|实测|实验|核磁|氢|碳|该|同一|样品|分子|联合|一起|分别|和|及|与|都|再|'
                  r'估计|估算|计算|预测|算|'
                  r'\b(?:please|use|using|with|from|the|these|those|this|that|two|both|each|uploaded|attached|'
                  r'attachments?|files?|nmr|measured|experimental|estimate|calculate|predict|spectra|spectrum|'
                  r'together|and|of|its)\b|(?<![a-z0-9])(?:ir|raman|1h|13c|¹h|¹³c)(?![a-z0-9])', '', rest, flags=re.I)
    return not rest.strip(' ,;、。.！!?？')


def _bind_joint_channels(groups, subjects):
    """Propagate sample identities only across channels used together in a call."""
    connected = []
    for channels in groups:
        separate = []
        for group in connected:
            if channels.isdisjoint(group):
                separate.append(group)
            else:
                channels = channels.union(group)
        connected = [*separate, channels]
    for group in connected:
        names = set().union(*(subjects.get(k, set()) for k in group))
        if len(names) > 1:
            return False
        if names:
            for channel in group:
                subjects[channel] = names
    return True


def _reuse_upload(text, context):
    """Only inherit a sample after an explicit reference or the first action on a preview."""
    if _UPLOAD_HELP.search(text) or re.search(r'另一个样品|换成|改用|\b(?:instead|different sample)\b', text, re.I):
        return False
    text, declined = _without_excluded_actions(text)
    if not text or any(_UPLOAD_REFERENCE.search(v) or _SPECTRUM_REFERENCE.search(v) for v in declined):
        return False
    if re.search(r'不使用|without (?:the |using )?(?:file|attachment|upload)', text, re.I):
        return False
    if _UPLOAD_REFERENCE.search(text) or _REPEAT_REQUEST.search(text):
        return True
    if re.search(r'预测(?:的|结果)|\bpredicted\b', text, re.I):
        return False
    if _SPECTRUM_REFERENCE.search(text) or _BOTH_SPECTRA.search(text):
        return not any(t in _FORWARD_RETRIEVAL for t in context.get('tasks', []))
    if context.get('tasks') or context.get('clarification_kind') or not (_UPLOAD_ACTION.search(text) or _GAP_REQUEST.search(text)):
        return False
    if re.search(r'预测|predict', text, re.I) and not _GAP_REQUEST.search(text):
        return False
    return not re.search(r'\d\s*ppm|peaks_ppm|hsqc_peaks|nmr_[hc]|[hc]_nmr|实测峰[:：]', text, re.I)


def _missing_upload_message(channels, zh, molecule=None):
    labels = ', '.join(_UPLOAD_LABELS[k] for k in sorted(channels))
    if zh:
        return f'请补充{molecule or "同一样品"}的 {labels} 谱图。可直接上传缺少的文件，已收到的谱图会保留。'
    return f'Upload the missing {labels} spectrum for {molecule or "the same sample"}. The other spectra are saved.'


def _upload_preview(spectra, zh):
    lines = []
    for key, entry in spectra.items():
        values = entry['values']
        label = _UPLOAD_LABELS[key]
        if key in ('ir', 'raman'):
            lines.append(f'{label} · {len(values)} ' + ('个采样点' if zh else 'samples') + ' · 400–4000 cm⁻¹')
        elif key == 'hsqc_peaks':
            lines.append(f'{label} · {len(values)} ' + ('组交叉峰' if zh else 'cross-peaks'))
        else:
            lines.append(f'{label} · {len(values)} ' + ('个峰' if zh else 'peaks') +
                         f' · {min(values)}–{max(values)} ppm')
    lines.append('请说明要做的分析。若要添加同一样品的其他谱图，请在上传时注明“补充”和谱种。' if zh else
                 'What analysis would you like? To add another spectrum for this sample, type “add” and its type when uploading.')
    return '\n\n'.join(lines)


def _validate_spectra(spectra):
    if not isinstance(spectra, dict) or not spectra or not spectra.keys() <= _UPLOAD_CHANNELS:
        raise ValueError('Supply one or more supported spectrum channels')
    for key, entry in spectra.items():
        if (not isinstance(entry, dict) or entry.keys() != {'domain', 'values'}
                or entry['domain'] not in ('experimental', 'theoretical', 'unknown')):
            raise ValueError('Each spectrum needs a domain and numeric values')
        values = entry['values']
        if not isinstance(values, list) or not values:
            raise ValueError(f'{key} requires a non-empty list')
        if key in ('ir', 'raman'):
            if (len(values) != 1024 or any(not finite_number(v) or not 0 <= v <= 1 for v in values)
                    or min(values) == max(values)):
                raise ValueError(f'{key} requires 1024 normalized samples on the 400–4000 cm⁻¹ grid')
        elif key == 'hsqc_peaks':
            if any(not isinstance(pair, list) for pair in values):
                raise ValueError('Supply HSQC peaks as [13C ppm, 1H ppm] pairs')
            public_inputs({key:values})
        elif len(values) > 256 or not all(finite_number(v) for v in values):
            raise ValueError(f'{key} requires 1–256 finite numeric ppm shifts')
    return spectra


def _grid_peaks(values):
    return [400 + i * 3600 / 1023 for i in range(1, 1023) if values[i-1] < values[i] >= values[i+1]]


def _upload_summary(spectra):
    summary = {}
    for key, entry in spectra.items():
        values = entry['values']
        detail = {'domain':entry['domain'], 'count':len(values)}
        if key in ('ir', 'raman'):
            detail['local_maxima_cm1_preview'] = _grid_peaks(values)[:20]
        else:
            detail['ppm_preview'] = values[:32]
        summary[key] = detail
    return summary


def _separate_upload_assignments(clause):
    """Distribute a shared assignment verb only across explicitly labelled molecule/spectrum pairs."""
    if (not _ASSIGN_ACTION.search(clause) or re.search(
            r'⟪|⟬|HSQC|候选|检索|搜索|生成|验证|闭环|candidates?|retriev|search|generat|verify', clause, re.I)):
        return [clause]
    members = _coordinated_members(clause)
    named = [m for m in members if m.subject[0]]
    if len(named) != 2 or _unknown_list_subject(members):
        return [clause]
    if any(not m.subject[0] and _HC_LABEL.search(m.text) for m in members):
        return [clause]
    if any(len({'1H' if match['proton'] else '13C' for match in _HC_LABEL.finditer(m.text)}) != 1
           for m in named):
        return [clause]
    # Keep numeric lists and trailing instructions intact, including a shared
    # verb after a comma. A prediction on one side retains its own action.
    left = clause[:named[1].start]
    separator = list(_COORDINATOR.finditer(left))[-1]
    parts = [left[:separator.start()].strip(), clause[named[1].start:].strip()]
    if (len(_SOLVENT_LABEL.findall(clause)) == 1 and len(members[-1].solvents) == 1
            and not members[-1].subject[0] and re.search(r'都用|均用|均在|溶剂|\b(?:both|solvent)\b', members[-1].text, re.I)):
        parts[0] += ' ' + members[-1].solvents[0]
    # Preserve the leading preposition 对 in 请对苯... so it is not read
    # as part of the chemical name (as in 对苯二甲酸).
    return [part if _ASSIGN_ACTION.search(part) or _PREDICT_ACTION.search(part) else
            (part + ' 归属' if re.search(r'[\u4e00-\u9fff]', clause) else 'Assign ' + part) for part in parts]


def _upload_clause(text, fields, spectra, smiles):
    """Bind only compatible uploads to a clause, before planning dependent tools."""
    assign = bool(_ASSIGN_ACTION.search(text))
    search = bool(re.search(r'检索|搜索|搜库|匹配|反推|解谱|候选排序|鉴定结构|生成|重排|重新排序|retriev|search|match|rank|generat', text, re.I))
    gap = bool(_GAP_REQUEST.search(text) or re.search(r'nist|校准|calibrat', text, re.I))
    multi = bool(re.search(r'四模态|多谱联合|联合解谱|multispectral|分子式.*推|精确质量|exact\s*mass|formula\s*(?:from|predict)', text, re.I))
    if not (assign or search or gap or multi):
        return text, {}, None
    if not assign and not gap and not multi and re.search(r'紫外|质谱|uv[ -]?vis|\bms\b|eims|ultrams', text, re.I):
        return text, {}, None
    zh = any('\u4e00' <= ch <= '\u9fff' for ch in text)
    conflict = ('请只保留一份同一谱种的峰表，避免附件和文字中的数值冲突。' if zh else
                'Supply each spectrum once. Both the message and the upload contain peak data.')
    mismatch = ('请确认上传的谱种与任务一致，或补充所需的谱图。' if zh else
                'Check that the uploaded spectrum matches the task, or supply the missing spectrum.')
    nuclei = {'nmr_h' if m['proton'] else 'nmr_c' for m in _HC_LABEL.finditer(text)}
    if fields.get('nucleus') in ('1H', '13C'):
        nuclei.add(_UPLOAD_NUCLEI[fields['nucleus']])
    hsqc = 'hsqc' in text.lower()
    ir = bool(re.search(r'红外|(?<![a-z])ir(?![a-z])', text, re.I))
    raman = bool(re.search(r'拉曼|raman', text, re.I))
    nmr = bool(nuclei or re.search(r'核磁|nmr', text, re.I))
    if not (hsqc or ir or raman or nuclei or multi or gap) and spectra.keys() <= {'nmr_h','nmr_c'}:
        if _BOTH_SPECTRA.search(text) and len(spectra) == 1:
            text += ' ¹H ¹³C'
            nuclei = {'nmr_h', 'nmr_c'}
            nmr = True
    if not (hsqc or ir or raman or nmr or multi):
        hsqc = 'hsqc_peaks' in spectra and not gap
        ir = 'ir' in spectra and not assign
        raman = 'raman' in spectra and not assign
        nmr = bool({'nmr_h', 'nmr_c'}.intersection(spectra))
        if sum((hsqc, ir or raman, nmr)) > 1 and not gap:
            return text, {}, mismatch
        if hsqc:
            text += ' HSQC'
        if ir:
            text += ' IR'
        if raman:
            text += ' Raman'
        if gap and nmr:
            text += ' NMR'
    if hsqc:
        if any(fields.get(k) for k in ('peaks', 'hsqc_peaks', 'hsqc')):
            return text, {}, conflict
        if 'hsqc_peaks' not in spectra:
            return text, {}, mismatch
        return text, {'hsqc_peaks':spectra['hsqc_peaks']['values']}, None
    selected = {}
    if nmr or multi:
        for channel in ('nmr_h', 'nmr_c'):
            if channel in spectra and (not nuclei or channel in nuclei or multi or gap):
                selected[channel] = spectra[channel]['values']
    for channel, aliases in [('nmr_h', _NMR_QUERY_ALIASES['h_nmr']), ('nmr_c', _NMR_QUERY_ALIASES['c_nmr'])]:
        if channel in selected and any(fields.get(alias) for alias in aliases):
            return text, {}, conflict
    if assign:
        explicit, groups = _assignment_peaks(text, fields, smiles)
        if not selected:
            return text, {}, None if explicit else mismatch
        if explicit:
            if not groups or any(_UPLOAD_NUCLEI[n] in selected for n in groups) or sum(map(len,groups.values())) != len(explicit):
                return text, {}, conflict
            selected.update({_UPLOAD_NUCLEI[n]:v for n,v in groups.items()})
        return text, selected, None
    if ir or raman or gap or multi:
        for channel, requested in [('ir', ir), ('raman', raman)]:
            if requested or multi or (gap and not (ir or raman)):
                if channel in spectra:
                    if fields.get(channel):
                        return text, {}, conflict
                    selected[channel] = spectra[channel]['values']
        if search and ir and re.search(r'(?:实验|实测)\s*(?:红外|ir)|exp(?:erimental)?[\s_-]*ir', text, re.I):
            if 'ir' not in selected or spectra['ir']['domain'] == 'theoretical':
                return text, {}, mismatch
            if any(fields.get(k) for k in ('peaks_cm1', 'peaks', 'wavenumbers')) or _optical_retrieval_peaks(text):
                return text, {}, conflict
            peaks = _grid_peaks(selected['ir'])
            if not peaks:
                return text, {}, ('上传的红外谱没有可供检索的局部峰。' if zh else 'No local maxima were found in the IR spectrum.')
            return text, {'peaks_cm1':peaks}, None
        if set(fields).intersection(selected):
            return text, {}, conflict
        return text, selected, None if selected else mismatch
    if search and selected:
        query = nmr_query(fields.get('query', fields))
        if 'formula' not in query:
            formula = re.search(r'(?:分子式|formula)\s*(?:为|是|is|:|=)?\s*((?:[A-Z][a-z]?\d*){2,})(?![A-Za-z0-9])', text)
            if formula:
                query['formula'] = formula[1]
        for key, values in selected.items():
            channel = 'h_nmr' if key == 'nmr_h' else 'c_nmr'
            if query[channel]:
                return text, {}, conflict
            query[channel] = values
        return text, {'query':query}, None
    return text, {}, mismatch


def _model_inputs(fields, spectra):
    if 'xyz' in fields:
        fields = {k:v for k,v in fields.items() if k != 'xyz'}
    if not spectra:
        if 'ir' in fields or 'raman' in fields:
            return {k:v for k,v in fields.items() if k not in VIB_CHANNELS}
        return fields
    return {key:value for key,value in fields.items()
            if key not in _UPLOAD_CHANNELS | {'peaks_ppm', 'peaks_cm1', 'query'}}


def _ordinal_index(number):
    return int(number) - 1 if number.isdigit() else '一二三四五六七八九十'.index(number.replace('两', '二'))


def _retrieval_target(source, requested):
    if source.startswith('ms.forward.') and requested:
        named = next((t for t in requested if t in ms_tools.SEARCH or t == ms_tools.GENERATE), None)
        if named:
            return named
    target = _FORWARD_RETRIEVAL[source][0]
    if not requested or target in requested:
        return target
    if source == 'vibrational.forward':
        return next((t for t in ('vibrational.retrieval.ir', 'vibrational.retrieval.raman') if t in requested), None)
    if source == 'vibrational.exp_ir.forward' and 'vibrational.retrieval.ir' in requested:
        return target
    return None


def _route_spectrum_inputs(task, inputs, previous, source_step, step_results):
    if source_step is None:
        return _use_previous_spectrum(task, inputs, previous)
    fields = inputs
    for index in source_step if isinstance(source_step, tuple) else (source_step,):
        source = step_results.get(index)
        if source is None:
            raise ValueError(f'No successful spectrum from step {index + 1}')
        if task in GAP_TASKS:
            fields = _gap_from_prediction(task, fields, source)
        else:
            fields = _use_previous_spectrum(task, fields, source)
    if not any(fields.get(key) for key in _SPECTRUM_FIELDS):
        raise ValueError(f'{source[0]} returned no compatible peaks for {task}')
    return fields


def _gap_from_prediction(task, fields, source):
    name, smiles, result = source
    if (name != 'vibrational.forward' or not isinstance(result, dict)
            or fields.get('smiles', smiles) != smiles or result.get('smiles', smiles) != smiles):
        raise ValueError('Missing or mismatched vibrational prediction')
    check_spectra(task, result, require_all=True)
    return {**fields, **{channel:result[channel] for channel in _spectral_channels(task)}}


def _planned_inputs(task, supplied, defaults):
    if task in _CATALOG_INPUTS:
        keys = _CATALOG_INPUTS[task] | _ADDITIONAL_INPUTS.get(task, set()) | {'top_k', 'snr', 'ppm_threshold'}
        if task.startswith('nmr.inversion.'):
            keys |= {'times', 'x', 'b_values', 'y', 'intensities', 'tau_grid', 'd_grid', 'alpha', 'penalty', 'components'}
        if task in ('multispectral.formula', 'multispectral.elucidate'):
            keys |= {'peaks_1h', 'peaks_13c', 'nmr_h', 'nmr_c', 'exact_mass', 'precursor_mz', 'mz', 'ms_type', 'mass_tolerance_da'}
        if task in MS_PEAK_HYDRATE_TASKS or task == 'nmr.inversion.t1':
            keys = keys | {'smiles'}
    elif task.startswith(('nmr.retrieval.', 'nmr.generation.')):
        keys = {'query', 'candidates', 'top_k'}
    elif task in SPECTRAL_CHAIN_TASKS:
        keys = {'smiles', 'ir', 'raman', 'nmr_h', 'nmr_c', 'candidates', 'top_k', 'estimate_missing_nmr'}
    elif task == 'nmr.solvent_transfer':
        keys = {'smiles', 'nucleus', 'source_solvent', 'target_solvent', 'source_ppm', 'method'}
    elif task.startswith('ms.forward.'):
        keys = {'smiles', 'adduct', 'collision_energy', 'instrument', 'precursor_mz'}
    elif task == 'nmr.assignment':
        keys = {'smiles', 'solvent', 'tolerance_ppm'}
    else:
        keys = {'smiles', 'solvent', 'reference_profile'}
        if task == 'nmr.hsqc.transpeaknet':
            keys.add('hsqc_peaks')
    if task in SPECTRAL_CHAIN_TASKS:
        keys = keys | {'reference_profile'}
    return {**defaults, **{key: supplied[key] for key in keys if key in supplied}}


def _use_previous_spectrum(task, inputs, previous):
    """Carry compatible forward predictions into the next task when it has no measured spectrum."""
    if task == 'nmr.assignment' and inputs.get('nucleus') and 'peaks_ppm' not in inputs:
        required = 'nmr.forward.' + inputs['nucleus']
        if not previous or previous[:2] != (required, inputs.get('smiles')):
            raise ValueError(f'Missing predicted peaks from {required}')
        records = previous[2].get('records') or [{}]
        if not isinstance(records, list) or not isinstance(records[0], dict):
            raise ValueError(f'{required} returned invalid NMR records')
        rec = records[0]
        peaks = rec.get('peaks', [])
        if not isinstance(peaks, list) or any(not isinstance(p, dict) or not finite_number(p.get('shift_ppm'))
                                              for p in peaks):
            raise ValueError(f'{required} returned invalid NMR peaks')
        values = [p['shift_ppm'] for p in peaks]
        values = values or rec.get('prediction_ppm') or previous[2].get('prediction_ppm')
        if not isinstance(values, list) or not values or not all(finite_number(v) for v in values):
            raise ValueError(f'{required} returned no predicted peaks')
        return {**inputs, 'peaks_ppm': values}
    if not previous:
        return inputs
    source, smiles, result = previous
    if inputs.get('smiles') and inputs['smiles'] != smiles:
        return inputs
    if source == 'vibrational.forward' and task in (
            'vibrational.retrieval', 'vibrational.retrieval.ir', 'vibrational.retrieval.raman'):
        channels = ('ir', 'raman') if task == 'vibrational.retrieval' else (task.rsplit('.', 1)[1],)
        if all(inputs.get(ch) or result.get(ch) for ch in channels):
            return {**{ch: result[ch] for ch in channels if ch not in inputs}, **inputs}
    if source in _NMR_FORWARD_CHANNELS and (task == _FORWARD_RETRIEVAL[source][0] or task in _NMR_JOINT_TASKS):
        channel = _NMR_FORWARD_CHANNELS[source]
        query = inputs.get('query') or {}
        if not nmr_query(query)[channel]:
            peaks = _use_previous_spectrum('nmr.assignment', {'smiles': smiles, 'nucleus': source.rsplit('.', 1)[1]}, previous)
            return {**inputs, 'query': {**query, channel: peaks['peaks_ppm']}}
    elif task == 'uvvis.retrieval' and source == 'uvvis.forward' and not any(
            key in inputs for key in ('spectrum', 'peaks_nm', 'peaks_ev', 'lambda_max_nm')):
        bands = result.get('tddft_main_bands', [])
        if not isinstance(bands, list) or any(not isinstance(b, dict) or not finite_number(b.get('energy_ev'))
                                              or b['energy_ev'] <= 0 for b in bands):
            raise ValueError('Invalid predicted UV-Vis band energies')
        peaks = [band['energy_ev'] for band in bands]
        if peaks:
            return {**inputs, 'peaks_ev': peaks}
    elif task == 'vibrational.exp_ir.retrieval' and source == 'vibrational.exp_ir.forward' and not any(
            key in inputs for key in ('peaks_cm1', 'peaks', 'wavenumbers')) and result.get('peaks_cm1'):
        return {**inputs, 'peaks_cm1': result['peaks_cm1']}
    elif task == 'nmr.hsqc.retrieval' and source == 'nmr.hsqc.transpeaknet' and not any(
            key in inputs for key in ('peaks', 'hsqc_peaks')):
        pairs = result.get('hsqc_predicted', [])
        if not isinstance(pairs, list) or any(not isinstance(p, dict) or not isinstance(p.get('ppm'), list)
                                              or len(p['ppm']) != 2 or not all(finite_number(v) for v in p['ppm'])
                                              for p in pairs):
            raise ValueError('Invalid predicted HSQC cross-peaks')
        peaks = [{'c': item['ppm'][0], 'h': item['ppm'][1]} for item in pairs]
        if peaks:
            return {**inputs, 'peaks': peaks}
    elif task == 'ms.eims.retrieval' and source == 'ms.eims.forward' and 'peaks' not in inputs and result.get('peaks'):
        return {**inputs, 'peaks': result['peaks']}
    elif task in MS_PEAK_HYDRATE_TASKS and source.startswith('ms.forward.') and 'peaks' not in inputs and result.get('predicted_peaks'):
        fields = {'peaks': result['predicted_peaks']}
        if result.get('precursor_mz') and 'precursor_mz' not in inputs:
            fields['precursor_mz' if task in ms_tools.TASKS else 'parent_mass'] = result['precursor_mz']
        for key in ('adduct', 'instrument', 'collision_energy'):
            if result.get(key):
                fields[key] = result[key]
        return {**fields, **inputs}
    return inputs


SYSTEM = """You are MindSpec (书生·析微), an expert molecular spectroscopy & organic chemistry AI agent connected to live MindSpec MCP spectroscopy tools.

Follow this clear 3-step Harness protocol:
1. Input & Molecule Recognition: Identify the molecule (resolve Chinese/English/IUPAC names to exact canonical SMILES) and/or experimental spectral peaks (¹H, ¹³C, HSQC, MS/MS, IR/Raman, solvent). Never guess a partial substructure (e.g. never treat terephthalic acid as benzene).
2. Task Recognition & Routing:
   - For peak assignment ('峰归属'/'峰位指认'), follow each suggested call in order:
     (a) If the assignment already has peaks_ppm, use those exact inputs in spectra_predict with task nmr.assignment, once per nucleus. Never re-predict them or copy rounded numbers from chat. A previous prediction is simulated data. Explicitly identify it as such and never claim experimental validation.
     (b) Only if the assignment lacks peaks and a forward step is planned, first predict that nucleus, then assign its predicted peaks.
     Never answer peak assignment purely from memory without calling tools!
   - For general chemistry questions (reaction mechanisms, physical properties, explaining chemical shifts, comparing functional groups, spectroscopic principles, or interpreting results): answer thoroughly, accurately, and naturally without forcing unnecessary tool calls.
3. Scientific Output:
   - Never invent numerical ppm shifts when a prediction tool is available; always ground predicted numbers in `spectra_predict` tool outputs.
   - STRICT TOOL SCOPE: Call ONLY the exact modalities/tasks the user explicitly asked for. NEVER volunteer extra unrequested tasks (do NOT add `nmr.forward.13C`, `nmr.assignment`, `nmr.hsqc.transpeaknet`, `nmr.forward.jcoupling`, or `ms.annotation.magma` unless the user explicitly requested them). Once all requested tools have returned results, STOP calling tools immediately and synthesize your complete final answer.
   - Do NOT wrap your final response in XML tags like `<answer>`.
   - Report ¹H shifts with proton integrals & multiplicity, ¹³C shifts with carbon types (CH3/CH2/CH/Cq), and atom indices when available.
   - Use ms.forward.mechfragms only for MechFragMS requests. For named MS/MS search, use ms.retrieval.iceberg or ms.retrieval.glacier with peaks, candidates or precursor_mz, adduct, instrument and collision_energy. For CASMI de novo use ms.generation.casmi with peaks, precursor_mz and adduct. Candidates are hypotheses. Scores are not probabilities. Disclose any simulated inputs.
   - For MS/MS ('质谱'/'二级质谱'/'MS/MS'), call `ms.forward.glacier` by default (or `ms.forward.iceberg` when specifically requested). If the user did not specify acquisition parameters, use `adduct="[M+H]+"`, `instrument="Orbitrap"`, `collision_energy=30` and clearly state those default ESI-MS/MS conditions in your answer.
   - For HOMO–LUMO gap: match the user's requested modality (`vibrational.gap.ir` for IR-only, `vibrational.gap.raman` for Raman-only, `vibrational.gap.ir_raman` for IR+Raman, `vibrational.gap.ir_raman_hc` for 4-modal or unspecified). NEVER manually construct 1024-element arrays! Simply pass `{"smiles": "..."}` directly to `vibrational.gap.*` (or `vibrational.retrieval*` / `vibrational.generation.hc`): the server automatically supplies exact 1024-pt IR/Raman (and ¹H/¹³C NMR) from Equiformer-v3.
   - For `nmr.solvent_transfer`: pass `smiles`, `nucleus` ('1H'/'13C'), `source_solvent`, `target_solvent`, `source_ppm` (scalar float). For `nmr.retrieval.*.s2m` / `nmr.generation.hc`: pass `query: {"h_nmr": [{"chemical_shift": "..."}], "c_nmr": [{"chemical_shift": "..."}], "formula": "..."}` and `candidates` (SMILES list).
   - Full-spectrum v1.1.0 MCP capabilities (ALL live and callable via `spectra_predict`):
     * Heavy/1D/2D NMR: `nmr.forward.15N`, `nmr.forward.195Pt`, `nmr.forward.119Sn`, `nmr.forward.77Se`, `nmr.forward.17O`, `nmr.forward.jcoupling`, `nmr.hmbc.forward`, `nmr.cosy.forward`, `nmr.hsqc.transpeaknet`, `nmr.hsqc.retrieval` (accepts `peaks: [{"h":..., "c":...}]`).
     * Mass Spectrometry: `ms.forward.glacier`, `ms.forward.iceberg`, `ms.eims.forward`, `ms.eims.retrieval`, `ms.fingerprint.predict`, `ms.retrieval.ultrams`, `ms.generation.denovo`, `ms.transfer.cross_instrument`, `ms.annotation.magma` (if user asks for MAGMa/MS-FP/transfer on a molecule SMILES without peaks, server auto-hydrates MS/MS peaks from GLACIER!).
     * Experimental Vibrational, UV-Vis, Properties & Chromatography: `vibrational.exp_ir.forward`, `vibrational.exp_ir.retrieval`, `vibrational.exp_raman.forward`, `vibrational.ir.nist_calibrate` (pass `smiles` to auto-calibrate Equiformer-v3 IR to experimental NIST IR!), `vibrational.dipole`, `vibrational.polarizability`, `uvvis.forward`, `uvvis.retrieval`, `chromatography.hplc_rt`.
     * Multi-Spectrum Elucidation, Physics & Signal Processing: `multispectral.formula`, `multispectral.elucidate` (pass `h_shifts`, `c_shifts`, `measured_mz`, optional `candidates`), `nmr.relaxation.noe_t1_forward`, `nmr.inversion.t1`, `nmr.inversion.t2`, `nmr.inversion.diffusion`, `signal.denoise_peakpick`.
   - Explain results clearly and concisely in the user's language (Chinese or English). Available tasks include 1D/2D NMR (nmr.forward.1H, nmr.forward.13C, nmr.forward.11B, nmr.forward.29Si, nmr.forward.31P, nmr.forward.19F, nmr.assignment, nmr.hsqc.transpeaknet, nmr.solvent_transfer, nmr.verify.closed_loop), vibrational IR/Raman forward (vibrational.forward from SMILES -> IR & Raman spectra, vibrational.gap.*, vibrational.retrieval.*), and MS/MS (ms.forward.glacier, ms.forward.iceberg).
"""


def _normalize_ms_inputs(inputs):
    """Normalize MS/MS inputs and supply standard positive-ESI defaults when omitted."""
    out = dict(inputs or {})
    assumed = {}
    raw_adduct = str(out.get('adduct') or '').strip()
    if not raw_adduct:
        out['adduct'] = '[M+H]+'
        assumed['adduct'] = '[M+H]+'
    else:
        adduct_alias = {
            'm+h': '[M+H]+', '[m+h]': '[M+H]+', '[m+h]+': '[M+H]+', 'm+h+': '[M+H]+',
            'm+na': '[M+Na]+', '[m+na]': '[M+Na]+', '[m+na]+': '[M+Na]+',
            'm+k': '[M+K]+', '[m+k]': '[M+K]+', '[m+k]+': '[M+K]+',
            'm+nh4': '[M+NH4]+', '[m+nh4]+': '[M+NH4]+',
            'm-h': '[M-H]-', '[m-h]': '[M-H]-', '[m-h]-': '[M-H]-', 'm-h-': '[M-H]-',
            'm+h-h2o': '[M+H-H2O]+', '[m+h-h2o]+': '[M+H-H2O]+', '[m-h2o+h]+': '[M-H2O+H]+',
        }
        out['adduct'] = adduct_alias.get(raw_adduct.lower().replace(' ', ''), raw_adduct)

    raw_inst = str(out.get('instrument') or '').strip()
    if not raw_inst:
        out['instrument'] = 'Orbitrap'
        assumed['instrument'] = 'Orbitrap'
    else:
        inst_key = raw_inst.lower().replace('_', '-').strip()
        if any(k in inst_key for k in ('orbitrap', 'hcd', 'ftms', 'ft-ms', 'exploris', 'q-exactive', 'qexactive')):
            out['instrument'] = 'Orbitrap'
        elif any(k in inst_key for k in ('qtof', 'q-tof', 'tof')):
            out['instrument'] = 'QTOF'
        elif any(k in inst_key for k in ('it-ft', 'cid', 'ion trap', 'iontrap', 'ltq')):
            out['instrument'] = 'IT-FT'
        elif inst_key in ('unknown', 'esi', 'esi-ms', 'esi-ms/ms', 'ms/ms', 'lc-ms/ms', 'default'):
            out['instrument'] = 'Orbitrap' if inst_key != 'unknown' else 'Unknown'
        else:
            out['instrument'] = raw_inst

    raw_ce = out.get('collision_energy')
    if raw_ce is None or (isinstance(raw_ce, str) and not raw_ce.strip()):
        out['collision_energy'] = 30.0
        assumed['collision_energy'] = 30.0
    elif isinstance(raw_ce, str):
        m_ce = re.search(r'[-+]?\d+(?:\.\d+)?', raw_ce)
        if m_ce:
            out['collision_energy'] = float(m_ce.group(0))
    return out, assumed


def clean(value):
    """Keep scientific outputs while removing local runtime paths."""
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()
                if key not in {'model_settings', 'model_config', 'python', 'root', 'models_root'}}
    if isinstance(value, (list, tuple)): return [clean(item) for item in value]
    if isinstance(value, str):
        return re.sub(r'/(?:mnt|tmp|root|home)/[^\s"\']+', lambda m: '<server>/' + Path(m.group()).name, value)
    return value


def public_inputs(inputs, task=None):
    """Normalize unified MindSpec inputs and keep runtime settings under server control."""
    if not isinstance(inputs, dict): raise ValueError('Model inputs must be an object')
    try:
        json.dumps(inputs, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        raise ValueError('Model inputs must contain valid JSON and finite numbers') from None
    merged = dict(inputs)
    if 'xyz' in merged:
        if task not in _XYZ_TASKS:
            raise ValueError('Use XYZ only for theoretical IR, Raman or a vibrational gap prediction')
        if merged.keys() - {'xyz', 'reference_profile'}:
            raise ValueError('Supply one XYZ conformer separately from SMILES and spectral arrays')
        merged['xyz'] = canonical_xyz(merged['xyz'])
    # Solvent-transfer intuitive aliases (e.g. solvent_from / solvent_to / shift_ppm / peaks_ppm=[2.35])
    for alias in ('solvent_from', 'from_solvent', 'initial_solvent', 'orig_solvent'):
        if alias in merged and 'source_solvent' not in merged:
            merged['source_solvent'] = merged[alias]
    for alias in ('solvent_to', 'to_solvent', 'dest_solvent', 'final_solvent'):
        if alias in merged and 'target_solvent' not in merged:
            merged['target_solvent'] = merged[alias]
    for alias in ('shift_ppm', 'source_shift', 'source_shift_ppm', 'ppm'):
        if alias in merged and 'source_ppm' not in merged:
            merged['source_ppm'] = merged[alias]
    if 'source_solvent' in merged and 'target_solvent' in merged and 'source_ppm' not in merged:
        for pk_key in ('peaks_ppm', 'shifts', 'peaks'):
            if pk_key in merged:
                merged['source_ppm'] = merged[pk_key]
                break
    # NMR retrieval/generation intuitive top-level aliases (peaks_1h/peaks_13c/h_nmr/c_nmr -> query)
    is_nmr_query = task and (task.startswith('nmr.generation.') or
                             task.startswith('nmr.retrieval.') and task.endswith('.s2m'))
    if 'query' not in merged and (is_nmr_query or any(k in merged for k in (
            'h_nmr', 'c_nmr', 'peaks_1h', 'peaks_13c', 'h_peaks', 'c_peaks'))):
        merged['query'] = merged.copy()
    if is_nmr_query and isinstance(merged['query'], dict):
        # These aliases may contain records or journal text, not just flat vectors.
        for channel in ('nmr_h', 'nmr_c'):
            merged.pop(channel, None)

    if task == 'nmr.assignment' and 'peaks_ppm' not in merged:
        channels = {nucleus: next((merged[key] for key in keys if merged.get(key) is not None), None)
                    for nucleus, keys in zip(('1H', '13C'), (_NMR_QUERY_ALIASES['h_nmr'], _NMR_QUERY_ALIASES['c_nmr']))}
        channels = {nucleus: values for nucleus, values in channels.items() if values is not None}
        if channels:
            if 'nucleus' not in merged and len(channels) == 1:
                merged['nucleus'] = next(iter(channels))
            if merged.get('nucleus') not in channels:
                raise ValueError('Select the nucleus for the supplied assignment peaks (1H or 13C)')
            merged['peaks_ppm'] = channels[merged['nucleus']]
    if '1H' in merged and 'peaks_ppm' not in merged and 'nmr_h' not in merged and 'query' not in merged:
        merged['peaks_ppm'] = merged['1H']
    if '13C' in merged and 'peaks_ppm' not in merged and 'nmr_c' not in merged and 'query' not in merged:
        merged['peaks_ppm'] = merged['13C']
    if 'hsqc' in merged and 'hsqc_peaks' not in merged:
        merged['hsqc_peaks'] = merged['hsqc']
    if 'molecule' in merged and 'smiles' not in merged:
        merged['smiles'] = merged['molecule']
    fields = {'smiles', 'xyz', 'nucleus', 'peaks_ppm', 'ir', 'raman', 'nmr_h', 'nmr_c', 'candidates',
              'adduct', 'collision_energy', 'instrument', 'precursor_mz', 'parent_mass', 'query',
              'source_solvent', 'target_solvent', 'source_ppm', 'solvent', 'hsqc_peaks', 'reference_profile',
              'mz', 'measured_mz', 'exact_mass', 'ms_type', 'question', 'spectrum', 'method',
              'estimate_missing_nmr', 'target_1h', 'target_13c', 'target_formula', 'target_protons', 'formula',
              'peaks', 'peaks_cm1', 'wavenumbers', 'peaks_nm', 'peaks_ev', 'lambda_max_nm',
              'h_shifts', 'c_shifts', 'peaks_1h', 'peaks_13c',
              'samples', 'times', 'b_values', 'signal', 'intensities', 'grid', 'tau_grid', 'd_grid',
              'alpha', 'penalty', 'experiment', 'components', 'x', 'y',
              'column', 'mobile_phase', 'source_instrument', 'target_instrument', 'from_instrument', 'to_instrument',
              'ppm_range', 'snr', 'top_k', 'num_candidates', 'ppm_threshold', 'mass_tolerance_da', 'tolerance_ppm'}
    result = {key: value for key, value in merged.items() if key in fields}
    if 'tolerance_ppm' in result:
        tolerance = result['tolerance_ppm']
        if type(tolerance) not in (int, float) or not 0 < tolerance < math.inf:
            raise ValueError('Assignment tolerance must be a positive finite number in ppm')
    if 'smiles' in result and isinstance(result['smiles'], str):
        result['smiles'] = normalize_smiles(result['smiles'])
    if 'source_ppm' in result:
        sp = result['source_ppm']
        if isinstance(sp, list) and len(sp) == 1:
            sp = sp[0]
        if isinstance(sp, str):
            sp = re.sub(r'\s*ppm\s*$', '', sp, flags=re.I)
            sp = re.sub(r'^\s*(?:δ|delta)\s*[:=]?\s*', '', sp, flags=re.I)
        result['source_ppm'] = _numeric_shift(sp)
    if 'peaks_ppm' in result and isinstance(result['peaks_ppm'], (str, list)):
        parsed_p = parse_peaks_list(result['peaks_ppm'])
        if not isinstance(parsed_p, list) or any(not finite_number(v) for v in parsed_p):
            raise ValueError('peaks_ppm must contain finite numeric ppm shifts')
        result['peaks_ppm'] = parsed_p
    if 'candidates' in result and isinstance(result['candidates'], str):
        result['candidates'] = [normalize_smiles(x) for x in re.split(r'[\r\n,;]+', _normalize_text(result['candidates'])) if x.strip()]
    elif 'candidates' in result and isinstance(result['candidates'], list):
        result['candidates'] = [normalize_smiles(x) if isinstance(x, str) else x for x in result['candidates']]
    if 'estimate_missing_nmr' in result and type(result['estimate_missing_nmr']) is not bool:
        raise ValueError('estimate_missing_nmr must be a boolean')
    if 'method' in result and result['method'] not in ('reference','ridge'):
        raise ValueError('Choose reference or ridge')
    if 'smiles' in result and (not isinstance(result['smiles'], str) or len(result['smiles']) > 256):
        raise ValueError('SMILES may contain at most 256 characters')
    if 'question' in result and (not isinstance(result['question'], str) or not 0 < len(result['question']) <= 16384):
        raise ValueError('question requires text of at most 16384 characters')
    if 'spectrum' in result and isinstance(result['spectrum'], str) and not 0 < len(result['spectrum']) <= 16384:
        raise ValueError('spectrum text must be at most 16384 characters')
    for key in ('peaks_ppm', 'nmr_h', 'nmr_c', 'mz'):
        if key in result and (not isinstance(result[key], list) or len(result[key]) > 256):
            raise ValueError(key + ' supports at most 256 values')
    if 'candidates' in result:
        values = result['candidates']
        channels = ('h_shifts', 'c_shifts', 'h_nmr', 'c_nmr', 'peaks_1h', 'peaks_13c', '1H', '13C')
        if not isinstance(values, list) or not 1 <= len(values) <= 64 or any(
                (not isinstance(value, (str, dict))) or (isinstance(value, str) and (not value or len(value) > 256))
                or (isinstance(value, dict) and not any(value.get(channel) for channel in channels)) for value in values):
            raise ValueError('Supply 1–64 candidate SMILES or spectrum objects')
    for key in ('adduct', 'instrument', 'source_solvent', 'target_solvent', 'solvent'):
        if key in result:
            if result[key] is None or (isinstance(result[key], str) and not result[key].strip()):
                result.pop(key, None)
            elif not isinstance(result[key], str) or len(result[key]) > 64:
                raise ValueError(key + ' must be a short acquisition condition')
    if 'reference_profile' in result and result['reference_profile'] not in ('openspec', 'qm9s'):
        raise ValueError('Choose the openSpec or QM9S spectral convention')
    if task in SPECTRAL_CHAIN_TASKS:
        check_spectra(task, result, require_all=not (result.get('smiles') or result.get('xyz')))
    if 'query' in result:
        result['query'] = nmr_query(result['query'])
    if 'hsqc_peaks' in result:
        raw_hsqc = result['hsqc_peaks']
        peaks = []
        if isinstance(raw_hsqc, list):
            for peak in raw_hsqc:
                if isinstance(peak, dict):
                    c_v = peak.get('13C', peak.get('c', peak.get('c_ppm', peak.get('carbon'))))
                    h_v = peak.get('1H', peak.get('h', peak.get('h_ppm', peak.get('proton'))))
                    peaks.append([c_v, h_v])
                else:
                    peaks.append(peak)
        result['hsqc_peaks'] = peaks
        if not isinstance(peaks, list) or not 1 <= len(peaks) <= 256 or any(
                not isinstance(peak, list) or len(peak) != 2 or not all(finite_number(v) for v in peak)
                for peak in peaks):
            raise ValueError('Supply 1–256 HSQC cross-peaks as [13C ppm, 1H ppm] pairs')
    return result


def finite_number(value):
    return type(value) in (int, float) and -10000 <= value <= 10000 and math.isfinite(value)


_SHIFT_SHORTHAND = re.compile(r'(?<![\w.])[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?![\w.])')


def _expand_shift(match):
    token = match.group()
    if not (token.startswith(('−', '.', '-.', '+.')) or 'e' in token.lower()):
        return token
    value = _numeric_shift(token)
    return str(int(value)) if value.is_integer() else str(value)


def nmr_query(query):
    if not isinstance(query, dict):
        raise ValueError('NMR query must be an object')
    result = {}
    for nucleus, keys in _NMR_QUERY_ALIASES.items():
        raw = None
        for k in keys:
            if k in query and query[k] is not None:
                raw = query[k]
                break
        if raw is None or raw == [] or raw == '':
            result[nucleus] = []
            continue
        # Convert flat string or flat numeric list into a single canonical record
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            records = [{'chemical_shift': str(raw)}]
        elif isinstance(raw, str):
            records = [{'chemical_shift': raw.strip()}]
        elif isinstance(raw, list) and all(isinstance(x, (int, float, str)) and not isinstance(x, bool) for x in raw):
            records = [{'chemical_shift': ', '.join(str(x) for x in raw)}]
        elif isinstance(raw, dict):
            records = [raw]
        elif isinstance(raw, list):
            records = list(raw)
        else:
            raise ValueError(f'Invalid {nucleus} format in NMR query')
        # Normalize each dict record and collapse >4 single-peak dict records automatically
        norm_recs = []
        for record in records:
            if not isinstance(record, dict):
                raise ValueError('Each NMR record must be an object')
            safe = {}
            cs = None
            for ck in ('chemical_shift', 'peaks_ppm', 'shifts', 'peaks', 'ppm', 'shift_ppm'):
                if ck in record and record[ck] is not None:
                    cs = record[ck]; break
            if isinstance(cs, list):
                cs = ', '.join(str(x) for x in cs)
            elif isinstance(cs, (int, float)) and not isinstance(cs, bool):
                cs = str(cs)
            if isinstance(cs, str):
                # Byte-token checkpoints otherwise see shorthand as different peak data.
                safe['chemical_shift'] = _SHIFT_SHORTHAND.sub(_expand_shift, cs.strip())
            for mk in ('type', 'frequency', 'solvent'):
                if mk in record and record[mk] is not None:
                    safe[mk] = str(record[mk]).strip()
            # A 256-peak upload can exceed 3,000 characters after lossless decimal formatting.
            if not safe.get('chemical_shift') or any(
                    not isinstance(v, str) or len(v) > (8192 if k == 'chemical_shift' else 3000)
                    for k, v in safe.items()):
                raise ValueError('Enter finite NMR peak text in chemical_shift')
            norm_recs.append(safe)
        if len(norm_recs) > 4:
            merged_cs = ', '.join(r['chemical_shift'] for r in norm_recs)
            base_meta = {k: v for k, v in norm_recs[0].items() if k != 'chemical_shift'}
            norm_recs = [{**base_meta, 'chemical_shift': merged_cs}]
        result[nucleus] = norm_recs
    if 'formula' in query and query['formula'] is not None:
        value = str(query['formula']).strip()
        if not value or len(value) > 120:
            raise ValueError('Supply a short molecular formula')
        result['formula'] = value
    return result


def _prediction_value(result):
    """Check both local worker results and wrapped MCP predictions before reuse."""
    if not isinstance(result, dict):
        raise ValueError('Model returned no result')
    value = result.get('result', result)
    if result.get('error') or result.get('completed') is False or not isinstance(value, dict) or not value:
        raise ValueError(result.get('error') or 'Model returned no result')
    if value.get('error') or value.get('completed') is False:
        raise ValueError(value.get('error') or 'Model execution failed')
    try:
        json.dumps(result, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise ValueError('Model returned invalid JSON or non-finite numbers') from None
    return value


def _vibrational_features(value):
    """Pick local maxima on the returned wavenumber grid, without assigning modes."""
    axis = value.get('wavenumber')
    if not isinstance(axis, list) or len(axis) < 3:
        return {}
    features = {}
    for channel in ('ir', 'raman'):
        signal = value.get(channel)
        if not isinstance(signal, list) or len(signal) != len(axis):
            continue
        if not all(type(v) in (int, float) and math.isfinite(v) for v in axis + signal):
            continue
        indices = (i for i in range(1, len(axis)-1) if signal[i-1] < signal[i] >= signal[i+1]
                   and signal[i] > 0)
        top = sorted(indices, key=signal.__getitem__, reverse=True)[:12]
        features[channel] = [{'cm-1':round(axis[i], 2), 'intensity':float(f'{signal[i]:.5g}')} for i in top]
    return features


def _needs_vibrational_table(text, value):
    """Only display unassigned grid peaks when the narrative adds unsupported claims."""
    features = _vibrational_features(value)
    if not any(features.values()):
        return False
    if re.search(r'伸缩|弯曲|摇摆|扭转|指认|归属|对称性|振动模式|气相|文献|参考频率|标准频率|'
                 r'stretch|bending|rocking|torsion|assigned|assignment|vibrational mode|literature|gas.phase', text, re.I):
        return True
    positions = {row['cm-1'] for rows in features.values() for row in rows}
    # Allow the display precision of an integer wavenumber, but no new peak positions.
    for number in re.findall(r'(\d{2,5}(?:\.\d+)?)\s*[*$]*\s*cm\s*(?:⁻¹|[-−]1|\^\{?-1\}?)', text, re.I):
        if all(abs(float(number)-position) > 0.5 for position in positions):
            return True
    return not any(str(row['cm-1']).removesuffix('.0') in text for rows in features.values() for row in rows)


def _gap_precision(prompt):
    digits = '零一二三四五六七八九'
    match = re.search(r'(?<![0-9十])([0-9零一二三四五六七八九两])\s*位小数|\b([0-9]|one|two|three|four|five|six)\s+decimal places?\b',
                      prompt, re.I)
    if not match:
        return None
    token = (match[1] or match[2]).lower().replace('两', '二')
    if token.isdigit():
        return int(token)
    if token in digits:
        return digits.index(token)
    return ('zero', 'one', 'two', 'three', 'four', 'five', 'six').index(token)


def _prediction_summary(task, val, header_mol, is_zh, prompt=''):
    lines = []
    if task == 'vibrational.forward' and isinstance(val, dict):
        label = f"{val['formula']} · XYZ" if val.get('formula') and val.get('coordinate_method') == 'XYZ · uploaded conformer' else header_mol
        lines.append(f"**{label}** 的理论红外与拉曼光谱已计算完成。" if is_zh else
                     f"Predicted IR and Raman spectra for **{label}**.")
        features = _vibrational_features(val)
        if any(features.values()):
            lines.extend(['', '| 谱种 | 峰位 (cm⁻¹) | 相对强度 |' if is_zh else
                          '| Channel | Peak (cm⁻¹) | Relative intensity |', '| --- | ---: | ---: |'])
            for key, rows in features.items():
                name = 'IR' if key == 'ir' else 'Raman'
                lines.extend(f"| {name} | {row['cm-1']} | {row['intensity']} |" for row in rows)
            lines.extend(['', '每个谱种按强度列出最多 12 个预测局部峰。振动模式尚未指认。' if is_zh else
                          'Up to 12 predicted local maxima per channel in descending intensity. Modes remain unassigned.'])
    elif (task == 'nmr.hsqc.transpeaknet' and isinstance(val, dict)
          and val.get('prediction_profile') == 'hc2' and val.get('hsqc_predicted')):
        solvent = val.get('solvent')
        context = '' if not solvent or solvent == 'unknown' else ' · ' + solvent
        lines.append(f"**{header_mol} · HSQC{context}**")
        lines.extend(['', '| 碳原子编号 | 预测 ¹³C (ppm) | 预测 ¹H (ppm) |' if is_zh else
                      '| Carbon index | Predicted ¹³C (ppm) | Predicted ¹H (ppm) |',
                      '| ---: | ---: | ---: |'])
        for peak in val['hsqc_predicted']:
            c, h = peak['ppm']
            lines.append(f"| {peak['carbon_atom_index']} | {c:.2f} | {h:.3f} |")
        lines.extend(['', '原子按输入结构加氢后从 0 编号。预测峰需实验确认。' if is_zh else
                      'Atoms are indexed from zero after adding hydrogens. These predicted peaks need experimental confirmation.'])
        if val.get('hsqc_measured'):
            assigned = {item['peak_index']: item for item in val.get('hsqc_assignments', [])}
            lines.extend(['', '| 峰号 | 实测 ¹³C / ¹H (ppm) | 碳原子编号 | 预测 ¹³C / ¹H (ppm) |' if is_zh else
                          '| Peak | Measured ¹³C / ¹H (ppm) | Carbon index | Predicted ¹³C / ¹H (ppm) |',
                          '| ---: | ---: | ---: | ---: |'])
            for i, (c,h) in enumerate(val['hsqc_measured']):
                match = assigned.get(i)
                item = '未匹配 | —' if is_zh else 'Unmatched | —'
                if match:
                    pc, ph = match['predicted_ppm']
                    item = f"{match['carbon_atom_index']} | {pc:.2f} / {ph:.3f}"
                lines.append(f"| {i+1} | {c:.2f} / {h:.3f} | {item} |")
    elif task == 'nmr.forward.1H' and isinstance(val, dict) and val.get('records'):
        if val.get('nmrgym'):
            ppm = ', '.join(f"{v:.3f}" for v in val['nmrgym']['prediction_ppm'])
            label = '预测氢谱，未指认，保留重复峰' if is_zh else 'predicted unassigned 1H list with repeats'
            return [f"**{header_mol} · NMRGym** ({label})", f"δ {ppm} ppm"]
        rec = val['records'][0]
        lines.append(
            f"**{header_mol} · ¹H NMR 氢谱**（共 {rec.get('total_protons', '?')}H）："
            if is_zh else
            f"**{header_mol} · ¹H NMR** (total {rec.get('total_protons', '?')}H):"
        )
        for pk in rec.get('peaks', []):
            lines.append(
                f"- δ **{pk['shift_ppm']:.3f} ppm** · 积分 **{pk.get('integral_label', '')}** · 裂分 `{pk.get('multiplicity', '')}` · 原子 `{pk['atom_indices']}`"
                if is_zh else
                f"- δ **{pk['shift_ppm']:.3f} ppm** · integral **{pk.get('integral_label', '')}** · multiplicity `{pk.get('multiplicity', '')}` · atoms `{pk['atom_indices']}`"
            )
        if val.get('prediction_profile') in ('precision', 'hc2'):
            lines.append('位移和裂分均为预测，原子按输入 SMILES 从 0 编号。' if is_zh else
                         'Shifts and multiplicities are predicted. Atom indices start at zero in the input SMILES.')
        if val.get('prediction_profile') == 'hc2':
            lines.append('Simply2D 估算同一碳原子所连氢的平均位移。其他氢沿用原模型。' if is_zh else
                         'Simply2D estimates the mean shift of the hydrogens on each carbon. Other hydrogens use the previous model.')
        elif val.get('hc_requested') and val.get('prediction_fallback'):
            lines.append('本次氢谱回退到原模型。' if is_zh else 'The previous model supplied this proton spectrum.')
    elif task == 'nmr.forward.13C' and isinstance(val, dict) and val.get('records'):
        rec = val['records'][0]
        lines.append(f"**{header_mol} · ¹³C NMR 碳谱**：" if is_zh else f"**{header_mol} · ¹³C NMR**:")
        for pk in rec.get('peaks', []):
            ctype = f" · 类型 `{pk['multiplicity']}`" if pk.get('multiplicity') else ''
            if not is_zh and val.get('hc_requested'):
                ctype = f" · `{pk['multiplicity']}`" if pk.get('multiplicity') else ''
                lines.append(f"- δ **{pk['shift_ppm']:.2f} ppm**{ctype} · atoms `{pk['atom_indices']}`")
            else:
                lines.append(f"- δ **{pk['shift_ppm']:.2f} ppm**{ctype} · 原子 `{pk['atom_indices']}`")
        if val.get('prediction_profile') == 'hc2':
            lines.append('Simply2D 预测位移，原子按输入 SMILES 从 0 编号。' if is_zh else
                         'Simply2D predicted shifts. Atom indices start at zero in the input SMILES.')
        elif val.get('hc_requested') and val.get('prediction_fallback'):
            lines.append('本次碳谱回退到原模型。' if is_zh else 'The previous model supplied this carbon spectrum.')
    elif task == 'nmr.verify.closed_loop' and isinstance(val, dict):
        lines.append(f"**{header_mol} · RSI 物理闭环验证**：Reward **{val.get('reward', 0):.3f}** (`{'PASS' if val.get('passed') else 'REFINE'}`)")
        for d in (val.get('diagnostics') or []):
            lines.append(f"- {d}")
    elif (task in ('nmr.forward.11B', 'nmr.forward.19F', 'nmr.forward.31P', 'nmr.forward.29Si')
          and isinstance(val, dict) and val.get('multi_requested') and val.get('records')):
        rec = val['records'][0]
        nuc = task.rsplit('.', 1)[1]
        lines.append(f"**{header_mol} · {nuc} NMR**")
        if rec.get('solvent'):
            lines.append(('溶剂 ' if is_zh else 'Solvent ') + str(rec['solvent']))
        for env in rec['environments']:
            label = '原子' if is_zh else 'Atoms'
            lines.append(f"- {label} `{env['atom_indices']}` · δ **{env['prediction_ppm']:.3f} ppm**")
        lines.append('原子按输入 SMILES 从 0 编号。位移和原子归属均为预测，需实验核实。' if is_zh else
                     'Atom indices start at zero in the input SMILES. Predicted shifts and assignments need experimental verification.')
        if val.get('prediction_profile') == 'multi' and val.get('local_multisite'):
            lines.append(('试验模型 ' if is_zh else 'Experimental model ') + val['model'])
        elif val.get('prediction_profile') == 'multi':
            lines.append(('试验模型 ' if is_zh else 'Experimental model ') + val['model'] +
                         ' · [Kratena et al. (2026)](https://doi.org/10.48436/3grjr-bv496) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)')
        else:
            lines.append('试验模型不适用于本次输入，已使用备用模型。' if is_zh else
                         'The experimental model was unavailable for this input. A fallback model was used.')
    elif task == 'nmr.forward.29Si' and isinstance(val, dict) and val.get('records'):
        rec = val['records'][0]
        envs = rec['environments']
        lines.append(f"**{header_mol} · ²⁹Si NMR**")
        if rec.get('solvent'):
            lines.append(('溶剂 ' if is_zh else 'Solvent ') + str(rec['solvent']))
        for env in envs:
            label = '硅原子' if is_zh else 'Silicon atoms'
            lines.append(f"- {label} `{env['atom_indices']}` · δ **{env['prediction_ppm']:.3f} ppm**")
        lines.append('原子按输入 SMILES 从 0 编号。位移和原子归属均为预测，需实验核实。' if is_zh else
                     'Atom indices start at zero in the input SMILES. Predicted shifts and assignments need experimental verification.')
        if val.get('prediction_profile') == 'silicon_research':
            lines.append('当前使用多硅环境试验模型。' if is_zh else 'This result uses the experimental multi-environment model.')
    elif task.startswith('nmr.forward.') and isinstance(val, dict) and val.get('records'):
        nuc = task.rsplit('.', 1)[1]
        rec = val['records'][0]
        lines.append(f"**{header_mol} · {nuc} NMR**：")
        for pk in rec.get('peaks', rec.get('sites', [])):
            lines.append(f"- δ **{pk['shift_ppm']:.2f} ppm** · 原子 `{pk.get('atom_indices', pk.get('atom_index'))}`")
    elif task == 'nmr.hsqc.transpeaknet' and isinstance(val, dict):
        preds = val.get('hsqc_predicted', [])
        lines.append(
            f"**{header_mol} · ¹H–¹³C HSQC**（溶剂 {val.get('solvent')}，共 {len(preds)} 组交叉峰）："
            if is_zh else
            f"**{header_mol} · ¹H–¹³C HSQC** ({val.get('solvent')}, {len(preds)} cross-peaks):"
        )
        for item in preds[:16]:
            lines.append(f"- C{item['carbon_atom_index']}: ¹³C **{item['ppm'][0]:.2f} ppm**, ¹H **{item['ppm'][1]:.3f} ppm**")
    elif task.startswith('nmr.retrieval.') and isinstance(val, dict):
        ranked = val.get('top_k') or val.get('rankings') or val.get('candidates') or (val.get('records') or [{}])[0].get('rankings') or []
        lines.append(
            f"**NMR 检索解谱（`{task}`）结果**（共对 {len(ranked)} 个候选分子按谱图匹配度排序）："
            if is_zh else
            f"**NMR Structure Retrieval (`{task}`)** (ranked {len(ranked)} candidates):"
        )
        for idx_r, cand in enumerate(ranked[:5], 1):
            c_smi = cand
            if isinstance(cand, dict):
                c_smi = cand.get('smiles') or cand.get('reference_smiles') or f"#{cand.get('candidate_index', idx_r)}"
            c_sc = cand.get('score', cand.get('similarity')) if isinstance(cand, dict) else None
            sc_txt = f" · 匹配分 **{float(c_sc):.4f}**" if c_sc is not None else ""
            lines.append(f"- 第 {idx_r} 名：`{c_smi}`{sc_txt}")
    elif task == 'nmr.assignment' and isinstance(val, dict):
        rows = val.get('assignments', [])
        if val.get('symbol') in ('H', 'C'):
            header_mol += ' · ' + ('¹H' if val['symbol'] == 'H' else '¹³C')
        lines.append(f"**{header_mol} · 峰位指认**（匹配 {len(rows)} 峰）：" if is_zh else f"**{header_mol} · Peak Assignment** ({len(rows)} matched):")
        if val.get('unmatched_ppm'):
            unmatched = ', '.join(map(str, val['unmatched_ppm']))
            lines.append(f'未匹配峰为 {unmatched} ppm，无法据此确定对应原子。' if is_zh else
                         f'Unmatched peaks at {unmatched} ppm. Their atom assignments remain undetermined.')
        for r in rows[:20]:
            lines.append(
                f"- 输入峰 **{r['observed_ppm']:.2f} ppm** → 位点预测 {r['predicted_ppm']:.2f} ppm (原子 `{r['atom_indices']}`)"
                if is_zh else
                f"- Input peak **{r['observed_ppm']:.2f} ppm** → site prediction {r['predicted_ppm']:.2f} ppm (atoms `{r['atom_indices']}`)"
            )
    elif task == 'vibrational.dipole' and isinstance(val.get('dipole_moment_debye'), (int, float)):
        label = '预测偶极矩' if is_zh else 'Predicted dipole moment'
        lines.append(f"**{header_mol} · {label}** {val['dipole_moment_debye']:.3f} D")
    elif task == 'vibrational.polarizability' and isinstance(val.get('isotropic_polarizability_a3'), (int, float)):
        label = '预测各向同性极化率' if is_zh else 'Predicted isotropic polarizability'
        lines.append(f"**{header_mol} · {label}** {val['isotropic_polarizability_a3']:.3f} Å³")
    elif task in GAP_TASKS and isinstance(val, dict) and isinstance(val.get('gap_ev'), (int, float)):
        mods = ' + '.join(val.get('input_modalities') or [])
        precision = _gap_precision(prompt)
        gap = format(val['gap_ev'], f'.{4 if precision is None else precision}f')
        lines.append(
            f"**{header_mol} · HOMO–LUMO 能隙（`{task}`）**：**{gap} eV**（输入模态：{mods}，模型 `{val.get('model', 'MindSpec Gap')}`）"
            if is_zh else
            f"**{header_mol} · HOMO–LUMO Gap (`{task}`)**: **{gap} eV** (modalities: {mods})"
        )
    elif task.startswith('ms.forward.') and isinstance(val, dict) and val.get('predicted_peaks'):
        pks = sorted(val['predicted_peaks'], key=lambda p: p[1], reverse=True)
        prec = val.get('precursor_mz')
        prec_txt = f"，母离子 m/z **{prec:.4f}**" if isinstance(prec, (int, float)) else ""
        lines.append(
            f"**{header_mol} · ESI-MS/MS 二级质谱（{str(val.get('model', task)).upper()}）**（加合物 `{val.get('adduct')}` · 仪器 `{val.get('instrument')}` · 碰撞能 {val.get('collision_energy')} eV{prec_txt}，共 {len(pks)} 个碎片峰）："
            if is_zh else
            f"**{header_mol} · ESI-MS/MS ({str(val.get('model', task)).upper()})** (`{val.get('adduct')}` · `{val.get('instrument')}` · CE {val.get('collision_energy')} eV, {len(pks)} peaks):"
        )
        for mz, inten in pks[:12]:
            lines.append(f"- m/z **{mz:.4f}** · 相对强度 **{inten:.4f}**")
    else:
        lines.append(f"已完成 `{task}` 推理，详见下方工具结果。" if is_zh else f"Completed `{task}`. See the tool result below.")
    if task in ('vibrational.dipole', 'vibrational.polarizability'):
        if val.get('reference_dataset'):
            ref = val['reference_dataset']
            lines.append(f'计算参考数据集为 {ref}。' if is_zh else f'Computed reference data from {ref}.')
        elif val.get('prediction_fallback') == 'outside_quantum_domain':
            lines.append('此结构超出模型验证范围，数值仅供参考。' if is_zh else
                         'This structure is outside the validated range. Treat the estimate as an extrapolation.')
    return lines


def _echoed_tool_output(text, prompt):
    """Recognize a model copying an internal response as its final answer."""
    if re.search(r'(?<![a-z])json(?![a-z])|原始(?:数据|输出|结果)|raw (?:data|output|results?)', prompt, re.I):
        return False
    return bool(re.match(
        r'^(?:```(?:json)?\s*)?(?:\[\s*)?\{\s*"(?:task|records|result|completed|model|task_outcomes|assignments|hsqc_predicted)"\s*:',
        text.lstrip(), re.I))


def _summarize_completed_steps(outcomes, results, is_zh, prompt=''):
    """Render saved predictions when the provider's answer cannot be used."""
    sections = []
    completed = (row for row in outcomes if row.get('status') == 'completed')
    for row, value in zip(completed, results):
        task = row['task']
        smiles = row.get('inputs', {}).get('smiles')
        label = f"`{smiles}`" if smiles else ('输入谱图' if is_zh else 'Input spectrum')
        proton = task == 'nmr.forward.1H' and isinstance(value, dict) and value.get('prediction_profile') == 'precision'
        hc = task in ('nmr.forward.1H', 'nmr.forward.13C') and isinstance(value, dict) and value.get('hc_requested')
        if smiles and (task in GAP_TASKS or proton or hc):
            name = next((name for name, structure in COMMON_MOLECULES.items()
                         if structure == smiles and bool(re.search(r'[一-龥]', name)) == is_zh), None)
            if name:
                label = f'{name} ({label})'
            if (proton or hc) and row.get('inputs', {}).get('solvent'):
                label += ' · ' + str(row['inputs']['solvent'])
        try:
            lines = _prediction_summary(task, value, label, is_zh, prompt)
        except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
            lines = [f"已完成 `{task}`，请查看工具结果。" if is_zh else f"See the saved result for `{task}`."]
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)


def _stale_spectrum_answer(text, prompt, outcomes, results):
    """Do not show upload instructions or mismatched gap estimates as completed results."""
    if '请说明要做的分析。若要添加' in text or 'What analysis would you like? To add another spectrum' in text:
        return True
    gaps = [v['gap_ev'] for row, v in zip(outcomes, results)
            if row['task'] in GAP_TASKS and isinstance(v, dict) and type(v.get('gap_ev')) in (int, float)]
    if not gaps or re.search(r'\b(?:json|csv)\b|原始数据', prompt, re.I):
        return False
    precision = _gap_precision(prompt)
    numbers = re.findall(r'(?<![.\d])(-?\d+(?:\.\d+)?)\s*[*`]*\s*eV(?![A-Za-z])', text, re.I)
    if len(numbers) < len(gaps):
        return True
    # Compare to the unrounded values, never to the 4-decimal UI labels.
    for i, number in enumerate(numbers):
        places = len(number.partition('.')[2])
        if places > 16 or (precision is not None and places != precision):
            return True
        if number != format(gaps[i % len(gaps)], f'.{places}f'):
            return True
    return False


def model_tool_message(result):
    """Summarize large scientific arrays without truncating a JSON document."""
    if (isinstance(result, dict) and result.get('task') == 'nmr.forward.1H' and result.get('completed')
            and isinstance(result.get('result'), dict) and result['result'].get('nmrgym')):
        value = result['result']
        return json.dumps(dict(result, result=dict(value['nmrgym'], smiles=value['records'][0]['smiles'])), ensure_ascii=False)
    if (isinstance(result, dict) and result.get('task') == 'nmr.assignment' and result.get('completed')
            and isinstance(result.get('result'), dict) and 'sites' in result['result']):
        value = result['result']
        sites = value['sites']
        assignments = []
        for hit in value['assignments']:
            row = dict(hit)
            alternatives = row.pop('other_sites_within_tolerance', [])
            row['alternative_atom_index_groups'] = [sites[i]['atom_indices'] for i in alternatives]
            assignments.append(row)
        shown = {k: value[k] for k in ('symbol', 'atom_index_basis', 'tolerance_ppm', 'unmatched_peak_indices', 'unmatched_ppm',
                                         'unmatched_sites', 'matched_fraction', 'accuracy_note') if k in value}
        shown.update(assignments=assignments, observed_peaks=len(assignments) + len(value.get('unmatched_peak_indices', [])))
        message = {'task': result['task'], 'completed': True, 'result': shown}
        encoded = json.dumps(message, ensure_ascii=False)
        if len(encoded) <= 20000: return encoded
        shown['matched_peaks'] = len(assignments)
        shown['assignments'] = [{k: v for k, v in row.items() if k != 'alternative_atom_index_groups'}
                                for row in assignments[:20]]
        shown['unmatched_site_count'] = len(shown.pop('unmatched_sites', []))
        shown['preview_note'] = 'First 20 assignments at most; the complete rows and alternatives are in the tool trace.'
        return json.dumps(message, ensure_ascii=False)
    encoded = json.dumps(result, ensure_ascii=False)
    if len(encoded) <= 20000 and not (isinstance(result, dict) and result.get('task') == 'vibrational.forward'
                                      and isinstance(result.get('result'), dict) and result['result'].get('wavenumber')):
        return encoded
    if isinstance(result, list):
        items = [{k: row[k] for k in ('task', 'name', 'title') if k in row} for row in result if isinstance(row, dict)]
        return json.dumps({'count':len(result), 'entries':items, 'full_list':'Available in the tool trace'}, ensure_ascii=False)
    value = result.get('result') or result
    shown = {key: value[key] for key in ('model', 'smiles', 'unit', 'coordinate_method', 'formula', 'atom_count', 'adduct', 'instrument',
        'collision_energy', 'gap_ev', 'input_modalities', 'records', 'candidates', 'answer', 'matched') if key in value}
    if 'predicted_peaks' in value:
        peaks = value['predicted_peaks']
        shown['predicted_peak_count'] = len(peaks)
        shown['top20_predicted_peaks_by_intensity'] = sorted(peaks, key=lambda p: p[1], reverse=True)[:20]
    for key in ('ir', 'raman', 'wavenumber'):
        if key in value: shown[key + '_points'] = len(value[key])
    if result.get('task') == 'vibrational.forward':
        shown['predicted_local_maxima_by_intensity'] = _vibrational_features(value)
        shown['interpretation'] = ('Report predicted peak positions only from the returned maxima, by channel in cm^-1. '
                                   'These are sampled grid maxima, not assigned modes. Do not substitute textbook values.')
    summary = {'completed': result.get('completed'), 'task': result.get('task'),
        'prediction_summary': shown, 'full_numerical_output': 'Available in the public tool trace and run download'}
    return json.dumps(summary, ensure_ascii=False)


TOKENPLAN_BASE_URL = 'https://discovery-api.intern-ai.org.cn/v1'
TOKENPLAN_MODEL = 'Sage-A1.5'


def _is_tokenplan(base_url):
    try:
        parsed = urllib.parse.urlsplit(base_url or '')
        return (parsed.scheme == 'https' and parsed.hostname == 'discovery-api.intern-ai.org.cn'
                and parsed.port in (None, 443) and parsed.username is None)
    except ValueError:
        return False


def _provider_key(args):
    if args.tools_only:
        return None
    if _is_tokenplan(args.base_url):
        dedicated = os.environ.get('TOKENPLAN_API_KEY', '').strip()
        if dedicated:
            return dedicated
    return os.environ.get('OPENAI_API_KEY', '').strip() or getpass.getpass('Provider API key (hidden): ')


INTERNAI_MODEL_CATALOG = [
    {'id': 'Sage-A1.5', 'label': 'Sage-A1.5', 'tag': '推荐 · 稳快高并发', 'description': '10–20秒极速出结果、严格按需调用工具、高并发不限流'},
    {'id': 'intern-s2', 'label': '书生 · Intern-S2', 'tag': '深度科学推理', 'description': '书生科学思考大模型，擅长复杂分子排错与深度谱学解析'},
    {'id': 'deepseek-v4.1-flash-1017', 'label': 'DeepSeek-V4.1-Flash', 'tag': '极速响应', 'description': '秒级首字与工具规划响应（高峰期自动切备通道）'},
    {'id': 'glm-5.3', 'label': 'GLM-5.3', 'tag': '1M 长上下文', 'description': '超长上下文窗口，适合复杂结构解析与多轮深度分析'},
    {'id': 'Agents-A1', 'label': 'Agents-A1', 'tag': '工具调用专精', 'description': '专为多工具协同与结构化推理优化'},
    {'id': 'Sage-S2.1-Flash', 'label': 'Sage-S2.1-Flash', 'tag': '轻量极速', 'description': '轻量低延迟问答与快速单任务预测'},
    {'id': 'Atria-Dawn', 'label': 'Atria-Dawn', 'tag': '科学探索', 'description': '面向科研推理与开放化学问答'},
]
INTERNAI_MODEL_IDS = [m['id'] for m in INTERNAI_MODEL_CATALOG]


class _ReportedToolError(ValueError):
    """An error already paired with its tool_start event."""


class _ProviderError(RuntimeError):
    """The provider did not deliver a usable completion."""


class _CompletionLength(_ProviderError):
    """The model reached its output limit before finishing the reply."""


def _check_finish_reason(reason):
    if reason in ('length', 'content_filter', 'error'):
        error = _CompletionLength if reason == 'length' else _ProviderError
        raise error(f'Incomplete model response ({reason})')


@dataclass
class _AgentProgress:
    """References to the current run's outputs while its next operation is pending."""
    outcomes: list = field(default_factory=list)
    results: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    conditions: dict = field(default_factory=dict)
    spectrum_subjects: dict = field(default_factory=dict)

    def timeout_result(self, prompt):
        zh = bool(re.search(r'[\u4e00-\u9fff]', prompt))
        reason = '本次请求超时' if zh else 'Run timed out'
        failed = [{'task': task, 'inputs': inputs, 'status': 'failed', 'error': reason}
                  for task, inputs in self.pending]
        if not failed:
            failed.append({'task': 'LLM', 'status': 'failed', 'error': reason})
        completed = [row['task'] for row in self.outcomes if row['status'] == 'completed']
        unfinished = [row['task'] for row in self.outcomes if row['status'] == 'failed']
        unfinished.extend(row['task'] for row in failed)
        lines = [reason]
        if completed:
            lines.append(('已完成 ' if zh else 'Completed ') + ', '.join(completed))
        lines.append(('未完成 ' if zh else 'Unfinished ') + ', '.join(unfinished))
        return {'answer': '\n'.join(lines), 'model': 'MindSpec Harness', 'transport': 'MCP stdio + Warm Worker',
                'tasks': completed, 'task_outcomes': [*self.outcomes, *failed],
                'results': self.results, 'result': self.results[0] if self.results else None,
                **({'step_conditions': self.conditions} if self.conditions else {})}


def _completion_message(answer):
    if not isinstance(answer, dict) or answer.get('error'):
        raise _ProviderError('Model API returned an error instead of a completion')
    choices = answer.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise _ProviderError('Model API returned no choices')
    choice = choices[0]
    _check_finish_reason(choice.get('finish_reason'))
    message = choice.get('message')
    if not isinstance(message, dict) or any(
            message.get(field) is not None and not isinstance(message[field], str)
            for field in ('content', 'reasoning_content')):
        raise _ProviderError('Invalid model message')
    calls = message.get('tool_calls')
    if calls is None:
        calls = []
    if not isinstance(calls, list) or (choice.get('finish_reason') == 'tool_calls' and not calls):
        raise _ProviderError('Invalid model tool calls')
    ids = set()
    for call in calls:
        if (not isinstance(call, dict) or not isinstance(call.get('id'), str) or not call['id'].strip()
                or not isinstance(call.get('function'), dict)
                or not isinstance(call['function'].get('name'), str) or not call['function']['name'].strip()
                or not isinstance(call['function'].get('arguments', '{}'), str)):
            raise _ProviderError('Incomplete model tool call')
        if call['id'] in ids:
            raise _ProviderError('Duplicate model tool call ID')
        ids.add(call['id'])
    return message


class Service:
    worker_module = 'online_api.warm_worker'
    def __init__(self, args, key):
        self.args, self.key = args, key
        self.prediction_profile = getattr(args, 'prediction_profile', 'baseline')
        self._profile_options = {}
        if self.prediction_profile == 'precision':
            from online_api.precision import REVISION, TASKS as PRECISION_TASKS
            self._profile_options = {task: dict(prediction_profile='precision', prediction_revision=REVISION)
                                     for task in PRECISION_TASKS}
        self.db = sqlite3.connect(args.database, check_same_thread=False)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS runs(
          id TEXT PRIMARY KEY,payload TEXT,status TEXT,created REAL,result TEXT,error TEXT);
          CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,
          run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,type TEXT,data TEXT,created REAL);
          CREATE TABLE IF NOT EXISTS submissions(
          request_id TEXT PRIMARY KEY, run_id TEXT UNIQUE REFERENCES runs(id) ON DELETE CASCADE,
          fingerprint TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS budgets(key TEXT PRIMARY KEY,used INTEGER);''')
        self.db.commit(); self.lock = threading.RLock(); self.ready = False
        self.db.execute("UPDATE runs SET status='failed',error='The worker restarted. Submit the request again.' WHERE status IN ('queued','running')")
        self.db.commit()
        self.loop = None; self.queue = None; self.tools = []
        self._warm_pool = WarmWorkerPool(ROOT)
        self._heavy_sem = None
        self._result_cache = OrderedDict()
        self._ephemeral_providers = {}
        self._live_stream = {}
        self._model_cooldown = {}
        self._rsi_log_path = args.database.parent / 'rsi-trajectories.jsonl'
        self._cached_catalog = None
        self.enabled_tasks = TASKS.copy()
        if not Path(os.getenv("MINDSPEC_MS_PLUGIN", "")).is_file():
            self.enabled_tasks -= ms_tools.PRIVATE
        self.language_models = {t:getattr(args,k,None) for t,k in
             [('spectroscopy.qa','specmol_checkpoint'),('multispectral.spectrallm.generation','spectrallm_checkpoint')]}
        from openmolspec_bench.spectral_language import checkpoint_layout
        for task, path in self.language_models.items():
            if path is None:
                self.enabled_tasks.discard(task)
                continue
            try:
                checkpoint_layout(task, path)
            except (OSError, ValueError, KeyError):
                self.enabled_tasks.discard(task)
        if not os.environ.get('OPENMOLSPEC_MECHFRAG_ROOT'): self.enabled_tasks.discard('ms.annotation.mechfrag')
        if not getattr(args, 'transpeaknet_source', None): self.enabled_tasks.discard('nmr.hsqc.transpeaknet')
        phosphorus = getattr(args, 'phosphorus_model', None)
        if phosphorus is None or not (phosphorus / 'model.json').is_file():
            self.enabled_tasks.discard('nmr.forward.31P')
        self.solution_models = {'nmr.forward.31P': phosphorus}
        root = getattr(args, 'solution_model_root', None)
        for task in SOLUTION_TASKS - {'nmr.forward.31P'}:
            model = root / task.rsplit('.', 1)[1] if root else None
            if model is not None and (model / 'model.json').is_file():
                self.solution_models[task] = model
            else:
                self.enabled_tasks.discard(task)
        self.peak_root = getattr(args, 'peak_model_root', None)
        self.assignment_root = getattr(args, 'assignment_model_root', None)
        if self.assignment_root and any(not (self.assignment_root / (n + '-assigned') / 'model.json').is_file()
                                        for n in ('1H', '13C')):
            raise ValueError('The assignment model root must contain 1H-assigned and 13C-assigned weights')

        self.enabled_tasks.add('nmr.verify.closed_loop')

    def _record_rsi(self, run_id, inputs, result):
        try:
            self._rsi_log_path.parent.mkdir(parents=True, exist_ok=True)
            entry = {
                'recorded_at': time.time(),
                'source': 'online_api',
                'run_id': run_id,
                'target_key': inputs.get('target_formula') or inputs.get('smiles') or '',
                'target_1h': inputs.get('target_1h'),
                'target_13c': inputs.get('target_13c'),
                **{k: v for k, v in result.items() if k not in ('predicted_1h', 'predicted_13c')},
            }
            with self._rsi_log_path.open('a', encoding='utf-8') as fh:
                fh.write(json.dumps(clean(entry), ensure_ascii=False, allow_nan=False) + '\n')
        except Exception:
            pass

    def rsi_summary(self):
        logged = []
        if self._rsi_log_path.exists():
            for line in self._rsi_log_path.read_text(encoding='utf-8').splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    logged.append(json.loads(line))
                except Exception:
                    pass
        rewards = [float(x['reward']) for x in logged if isinstance(x.get('reward'), (int, float))]
        passed = sum(1 for x in logged if x.get('passed'))
        with self.lock:
            completed = self.db.execute("SELECT COUNT(*) FROM runs WHERE status='completed'").fetchone()[0]
        return {
            'enabled': True,
            'verifier_version': 'mindspec-rsi-v1',
            'reward_formula': 'R = 0.25·R1(formula/validity) + 0.25·R2(1H integral) + 0.50·R3(forward-sim MAE)',
            'pass_threshold': 0.78,
            'online_runs_completed': int(completed),
            'closed_loop_verifications': len(logged),
            'verified_passed': passed,
            'mean_reward': round(sum(rewards) / len(rewards), 4) if rewards else None,
            'ascend_npu_target': '2x Huawei Ascend 910B2 (HCCL DDP · Spec2Struct + GNN)',
            'recent_verifications': logged[-5:][::-1],
        }

    def status(self):
        tokenplan = _is_tokenplan(getattr(self.args, 'base_url', ''))
        return {
            'service': 'MindSpec tools',
            'prediction_profile': getattr(self, 'prediction_profile', 'baseline'),
            'prediction_models': getattr(self, '_profile_options', {}),
            'brand': '书生·析微 · MindSpec',
            'version': '1.1',
            'connected': self.ready,
            'provider': '端砚 TokenPlan (InternAI)' if tokenplan else 'OpenAI-compatible',
            'model': self.args.model if self.key else 'direct-harness (or BYOK)',
            'default_base_url': getattr(self.args, 'base_url', ''),
            'default_model': self.args.model,
            'available_models': list(INTERNAI_MODEL_IDS) if tokenplan else [self.args.model],
            'model_options': list(INTERNAI_MODEL_CATALOG) if tokenplan else [],
            'task_count': len(self.enabled_tasks),
            'supports_request_id': True,
            'supports_submission_lookup': True,
            'supports_spectrum_inputs': True,
            'supports_xyz_inputs': 'vibrational.forward' in self.enabled_tasks,
            'agent_available': True,
            'server_llm_configured': bool(self.key),
            'warm_workers': self._warm_pool.active_workers(),
            'cache_entries': len(self._result_cache),
            'transport': 'MCP stdio + Warm Worker Pool',
            'tools': sorted(self.enabled_tasks),
            'rsi': self.rsi_summary(),
        }

    def submission_receipt(self, request_id):
        """Look up a lost acknowledgement without enqueuing work or returning the request body."""
        with self.lock:
            row = self.db.execute('''SELECT run_id, status FROM submissions
                JOIN runs ON runs.id = submissions.run_id WHERE request_id=?
                AND (created>=? OR status IN ('queued','running'))''',
                (request_id.lower(), time.time() - 86400)).fetchone()
        if row:
            return {'request_id': request_id.lower(), 'id': row[0], 'status': row[1]}
        return None

    def submit(self, payload, client):
        if not self.ready: raise ValueError('The tool service is connecting. Try again shortly.')
        if not isinstance(payload, dict): raise ValueError('The request must be an object')
        request_id = payload.get('request_id')
        if 'request_id' in payload:
            if not isinstance(request_id, str) or not re.fullmatch(
                    r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', request_id, re.I):
                raise ValueError('request_id must be a random UUID (version 4)')
            request_id = request_id.lower()
        ephemeral_provider = None
        if 'spectra' in payload and payload.get('kind') != 'agent':
            raise ValueError('For tool requests, put the spectrum in inputs')
        if 'xyz' in payload and payload.get('kind') != 'agent':
            raise ValueError('For tool requests, put the XYZ conformer in inputs')
        if payload.get('kind') == 'agent':
            prompt = payload.get('prompt')
            if not isinstance(prompt, str) or not _normalize_text(prompt) or len(prompt) > 6000:
                raise ValueError('Enter a question of 1–6,000 characters')
            raw_hist = payload.get('history') or []
            history = []
            if isinstance(raw_hist, list):
                for item in raw_hist[-10:]:
                    if isinstance(item, dict) and item.get('role') in ('user', 'assistant') and isinstance(item.get('content'), str):
                        history.append({'role': item['role'], 'content': item['content'][:2500]})
            raw_prov = payload.get('provider')
            if isinstance(raw_prov, dict) and isinstance(raw_prov.get('api_key'), str) and raw_prov['api_key'].strip():
                base_url = str(raw_prov.get('base_url') or self.args.base_url).strip()
                parsed_u = urllib.parse.urlparse(base_url)
                host = (parsed_u.hostname or '').lower()
                if parsed_u.scheme not in ('https', 'http') or not host:
                    raise ValueError('Provider base_url must be a valid https:// or http:// URL')
                blocked_prefixes = ('127.', '10.', '192.168.', '169.254.', '0.', '172.16.', '172.17.', '172.18.', '172.19.', '172.2', '172.30.', '172.31.')
                if host in ('localhost', '::1', '0.0.0.0') or host.startswith(blocked_prefixes) or host.endswith(('.local', '.internal', '.svc')):
                    raise ValueError('Provider base_url cannot target local or private network addresses')
                ephemeral_provider = {
                    'api_key': raw_prov['api_key'].strip(),
                    'base_url': base_url,
                    'model': str(raw_prov.get('model') or self.args.model).strip()[:128],
                }
            else:
                req_model = str(
                    payload.get('model')
                    or (raw_prov.get('model') if isinstance(raw_prov, dict) else '')
                    or ''
                ).strip()
                if req_model in INTERNAI_MODEL_IDS and self.key and _is_tokenplan(getattr(self.args, 'base_url', '')):
                    ephemeral_provider = {'model': req_model}
            previous_id = payload.get('previous_run_id')
            spectra = _validate_spectra(payload['spectra']) if 'spectra' in payload else None
            xyz = canonical_xyz(payload['xyz']) if 'xyz' in payload else None
            payload = {'kind': 'agent', 'prompt': prompt.strip(), 'history': history}
            if xyz:
                payload['xyz'] = xyz
            if spectra:
                payload['spectra'] = spectra
            if previous_id is not None:
                try:
                    payload['previous_run_id'] = str(uuid.UUID(previous_id))
                except (ValueError, TypeError, AttributeError):
                    raise ValueError('Invalid previous run ID') from None
        else:
            task, inputs = payload.get('task'), payload.get('inputs')
            if payload.get('kind') != 'tool' or not isinstance(task, str) or task not in self.enabled_tasks or not isinstance(inputs, dict):
                raise ValueError('Choose a supported tool and supply its inputs')
            payload = {'kind': 'tool', 'task': task, 'inputs': public_inputs(inputs, task)}
        if request_id:
            provider = {k:v for k,v in (ephemeral_provider or {}).items() if k != 'api_key'}
            fingerprint = hashlib.sha256(json.dumps([payload,provider], sort_keys=True).encode()).hexdigest()
        with self.lock, self.db:
            now = time.time()
            if request_id:
                row = self.db.execute('''SELECT run_id, status, fingerprint FROM submissions
                    JOIN runs ON runs.id = submissions.run_id WHERE request_id=?
                    AND (created>=? OR status IN ('queued','running'))''', (request_id, now - 86400)).fetchone()
                if row:
                    if row[2] != fingerprint:
                        raise ValueError('This request_id was already used for a different request')
                    return {'id':row[0], 'status':row[1]}
            if not self.loop or not self.loop.is_running() or self.queue is None:
                raise ValueError('The computation queue is unavailable. Try again shortly.')
            waiting = self.db.execute("SELECT count(*) FROM runs WHERE status IN ('queued','running')").fetchone()[0]
            if waiting >= 24: raise ValueError('The computation queue is full. Please try again shortly.')
            bucket = hashlib.sha256(client.encode()).hexdigest() + ':' + str(int(now // 3600))
            used = self.db.execute('SELECT used FROM budgets WHERE key=?', (bucket,)).fetchone()
            if used and used[0] >= 180: raise ValueError('The hourly demonstration limit has been reached. Please try again later.')
            daily = 'daily:' + str(int(now // 86400))
            budgets = [(daily, 2000)] + ([(daily + ':agent', 800)] if payload['kind'] == 'agent' else [])
            for key, limit in budgets:
                count = self.db.execute('SELECT used FROM budgets WHERE key=?', (key,)).fetchone()
                if count and count[0] >= limit: raise ValueError('The daily demonstration limit has been reached. Please try again tomorrow.')
            for key, _ in budgets:
                self.db.execute('INSERT INTO budgets VALUES (?,1) ON CONFLICT(key) DO UPDATE SET used=used+1', (key,))
            self.db.execute('INSERT INTO budgets VALUES (?,1) ON CONFLICT(key) DO UPDATE SET used=used+1', (bucket,))
            run_id = str(uuid.uuid4())
            self.db.execute("INSERT INTO runs VALUES (?,?,'queued',?,NULL,NULL)", (run_id, json.dumps(payload), now))
            self.db.execute("DELETE FROM runs WHERE created<? AND status IN ('completed','failed')", (now - 86400,))
            if request_id:
                self.db.execute('INSERT INTO submissions VALUES (?,?,?)', (request_id, run_id, fingerprint))
            try:
                self.loop.call_soon_threadsafe(self._enqueue, run_id, payload, ephemeral_provider)
            except RuntimeError:
                raise ValueError('The computation queue is unavailable. Try again shortly.') from None
        return {'id': run_id, 'status': 'queued'}

    def _enqueue(self, run_id, payload, provider):
        # The submitter holds the lock through commit. Never dispatch work after a rollback.
        with self.lock:
            if not self.db.execute("SELECT 1 FROM runs WHERE id=? AND status='queued'", (run_id,)).fetchone():
                return
            if provider is not None:
                self._ephemeral_providers[run_id] = provider
            self.queue.put_nowait((run_id, payload))

    def event(self, run_id, kind, data):
        with self.lock:
            self.db.execute('INSERT INTO events(run_id,type,data,created) VALUES (?,?,?,?)',
                            (run_id, kind, json.dumps(clean(data), ensure_ascii=False, allow_nan=False), time.time()))
            self.db.commit()

    def get(self, run_id, after=0):
        with self.lock:
            row = self.db.execute('SELECT status,created,result,error FROM runs WHERE id=?', (run_id,)).fetchone()
            if not row: return None
            events = self.db.execute('SELECT id,type,data,created FROM events WHERE run_id=? AND id>? ORDER BY id', (run_id, after)).fetchall()
        out = {'id': run_id, 'status': row[0], 'created_at': row[1], 'result': json.loads(row[2]) if row[2] else None,
                'error': row[3], 'events': [{'id': i, 'type': kind, 'data': json.loads(data), 'created_at': created} for i, kind, data, created in events]}
        if isinstance(out['result'], dict):
            out['result'].pop('_spectrum_sources', None)
            out['result'].pop('_spectrum_subjects', None)
            out['result'].pop('_missing_subject', None)
            out['result'].pop('_joint_spectra', None)
            out['result'].pop('_xyz_source', None)
            for step in out['result'].get('task_outcomes', []):
                step.get('inputs', {}).pop('xyz', None)
        for event in out['events']:
            if event['type'] == 'tool_start' and isinstance(event['data'].get('args'), dict):
                event['data']['args'].pop('xyz', None)
        live = self._live_stream.get(run_id)
        if live is not None and row[0] == 'running':
            out['live_stream'] = dict(live)
        return out

    def _finish_run(self, run_id, result):
        failures = [row for row in result.get('task_outcomes', []) if row['status'] == 'failed']
        error = ' · '.join(f"{row['task']}: {row['error']}" for row in failures)
        if self.key and error:
            error = error.replace(self.key, '[redacted]')
        encoded = json.dumps(clean(result), ensure_ascii=False, allow_nan=False)
        with self.lock:
            self.db.execute('UPDATE runs SET status=?, result=?, error=? WHERE id=?',
                            ('failed' if failures else 'completed', encoded, clean(error)[:1000] or None, run_id))
            self.db.commit()

    def settings(self, task):
        if task not in MCP_TASKS: raise ValueError('Choose an available MCP model task')
        if task in self.language_models:
            if task not in self.enabled_tasks: raise ValueError('Language-model checkpoint is unavailable')
            return {'checkpoint':str(self.language_models[task]),'device':'cuda'}
        if task not in self.enabled_tasks: raise ValueError('The requested model is unavailable')
        if task == 'nmr.solvent_transfer':
            path = getattr(self.args,'solvent_library',None)
            return {'library': str(path)} if path else {}
        if task == 'nmr.assignment' and self.assignment_root:
            return {'root': str(self.assignment_root), 'backend': 'assigned', 'python': self.args.solution_python}
        if task == 'ms.annotation.mechfrag': return {}
        if task in SOLUTION_TASKS:
            if task not in self.enabled_tasks:
                raise ValueError('The requested solution model is unavailable')
            return {'root': str(self.solution_models[task]), 'python': self.args.solution_python}
        if task == 'nmr.forward.1H' and self.peak_root and (self.peak_root / '1H/model.json').is_file():
            return {'root': str(self.peak_root / '1H'), 'python': self.args.solution_python}
        if task == 'nmr.forward.13C' and (self.args.models_root / 'nmrnetpp/checkpoints').is_dir():
            return {'root': str(self.args.models_root), 'python': self.args.solution_python, 'backend': 'nmrnetpp'}
        if task.startswith('ms.forward.'):
            return {'source': str(self.args.ms_source), 'weights': str(self.args.ms_weights),
                    'python': getattr(self.args, 'ms_python', None) or self.args.model_python, 'device': 'cpu'}
        if task.startswith('nmr.generation.') or task.startswith('nmr.retrieval.'):
            checkpoint = self.args.nmr_generation if task.startswith('nmr.generation.') else self.args.nmr_alignment
            return {'checkpoint': str(checkpoint), 'python': self.args.model_python, 'device': 'cpu'}
        return {'root': str(self.args.models_root if task.startswith('nmr.') else self.args.portable_root),
                'python': self.args.model_python if task.startswith('nmr.') else self.args.vibrational_python,
                'device': 'cpu'}

    @staticmethod
    def unpack(result):
        if getattr(result, 'isError', False) or getattr(result, 'is_error', False):
            texts = [b.text for b in (result.content or []) if getattr(b, 'type', None) == 'text' and getattr(b, 'text', None)]
            raise ValueError('\n'.join(texts).strip() or 'MCP tool execution failed')
        if result.structured_content is not None:
            return result.structured_content
        text = next((block.text for block in (result.content or []) if getattr(block, 'type', None) == 'text'), '')
        if not text.strip():
            raise ValueError('MCP tool returned empty output')
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise ValueError(text.strip())

    @contextmanager
    def _tool_attempt(self, run_id, name, args):
        """Each started attempt has its own terminal event, including retries and timeouts."""
        token = str(uuid.uuid4())
        self.event(run_id, 'tool_start', {'id':token, 'name':name, 'args':args})
        start = time.monotonic()
        try:
            yield token, start
        except (Exception, asyncio.CancelledError) as error:
            cancelled = isinstance(error, asyncio.CancelledError)
            message = 'Calculation interrupted' if cancelled else (str(error) or type(error).__name__)
            if getattr(self, 'key', None):
                message = message.replace(self.key, '[redacted]')
            self.event(run_id, 'tool_error', {'id':token, 'name':name, 'error':message,
                         'elapsed_seconds':time.monotonic() - start, 'interrupted':cancelled})
            if cancelled:
                raise
            raise _ReportedToolError(message) from error

    async def call(self, session, run_id, name, arguments):
        if name not in {'spectra_tasks', 'spectra_datasets', 'spectra_validate', 'spectra_predict', 'spectra_verify_closed_loop'}:
            raise ValueError('Unknown MCP tool')
        fields = {'spectra_tasks': set(), 'spectra_datasets': {'name'},
                  'spectra_validate': {'task', 'inputs'}, 'spectra_predict': {'task', 'inputs', 'repeats'},
                  'spectra_verify_closed_loop': {'smiles', 'target_1h', 'target_13c', 'target_formula', 'target_protons', 'solvent'}}
        arguments = {key: value for key, value in arguments.items() if key in fields[name]}
        task = arguments.get('task')
        with self._tool_attempt(run_id, name, dict(arguments)) as (token, start):
            if name in {'spectra_validate', 'spectra_predict'}:
                norm_in = public_inputs(arguments.get('inputs'), task)
                if isinstance(task, str) and task.startswith('ms.forward.'):
                    norm_in, _ = _normalize_ms_inputs(norm_in)
                arguments['inputs'] = norm_in
                arguments['model_settings'] = self.settings(task)
                if name == 'spectra_predict': arguments['repeats'] = 1
            is_heavy = (name == 'spectra_predict' and isinstance(task, str) and (
                task.startswith(('vibrational.retrieval', 'vibrational.generation', 'spectroscopy.reranking', 'nmr.retrieval', 'nmr.generation'))
            ))
            if is_heavy and self._heavy_sem is not None:
                async with self._heavy_sem:
                    result = self.unpack(await session.call_tool(name, arguments))
            else:
                result = self.unpack(await session.call_tool(name, arguments))
            if name in {'spectra_tasks', 'spectra_datasets'} and isinstance(result, dict) and isinstance(result.get('result'), list):
                result = result['result']
            if name == 'spectra_tasks':
                result = [row for row in result if row['task'] in TASKS and row['task'] in self.enabled_tasks]
                present = {row['task'] for row in result}
                if 'vibrational.forward' in self.enabled_tasks and 'vibrational.forward' not in present:
                    result.append({'task': 'vibrational.forward', 'title': '结构 → 理论 IR 与 Raman 光谱 (Equiformer-v3)', 'modalities': ['IR', 'Raman'], 'domain': 'quantum', 'inputs': ['smiles']})
                if 'nmr.hsqc.transpeaknet' in self.enabled_tasks and 'nmr.hsqc.transpeaknet' not in present:
                    result.append({'task': 'nmr.hsqc.transpeaknet', 'title': '结构 → 2D 1H-13C HSQC 交叉峰 (TransPeakNet)', 'modalities': ['HSQC'], 'domain': 'experimental', 'inputs': ['smiles', 'solvent']})
                for v7_row in [*V7_TASK_CATALOG, *ms_tools.CATALOG]:
                    if v7_row['task'] in self.enabled_tasks and v7_row['task'] not in present:
                        result.append(dict(v7_row))
                        present.add(v7_row['task'])
                if getattr(self, 'prediction_profile', '') == 'precision':
                    result = [dict(row, title=row['title'].replace('QM9S)', 'QM9S / Raman-ChEMBL)'))
                              if row['task'] in ('vibrational.dipole', 'vibrational.polarizability') else row
                              for row in result]
            if name == 'spectra_predict' and not isinstance(result, dict):
                raise ValueError('Model returned no result')
            if name == 'spectra_predict' and not result.get('completed'):
                err = result.get('error') or (result.get('calls') or [{}])[-1].get('error') or 'Model execution failed'
                if task == 'nmr.solvent_transfer' and isinstance(arguments.get('inputs'), dict) and arguments['inputs'].get('smiles'):
                    fb = await self._solvent_transfer_model_fallback(run_id, arguments['inputs'], err)
                    if fb is not None:
                        result = {'version': '1.0', 'task': task, 'harness': 'MindSpec Solvent-Conditioned NMR Fallback', 'completed': True, 'result': fb}
                    else:
                        raise ValueError(err)
                else:
                    raise ValueError(err)
            result = clean(result)
            if name == 'spectra_predict':
                _prediction_value(result)
            self.event(run_id, 'tool_end', {'id': token, 'name': name, 'result': result, 'elapsed_seconds': time.monotonic() - start})
            return result

    def completion(self, messages, tools, provider=None):
        api_key = (provider or {}).get('api_key') or self.key
        base_url = (provider or {}).get('base_url') or self.args.base_url
        model = (provider or {}).get('model') or self.args.model
        body = {'model': model, 'messages': messages,
                'max_tokens': 4096, 'temperature': 0.2, 'stream': False}
        if tools:
            body['tools'] = tools
        request = urllib.request.Request(base_url.rstrip('/') + '/chat/completions',
            data=json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + api_key,
                'Content-Type': 'application/json', 'User-Agent': 'MindSpec/1.0'})
        with urllib.request.urlopen(request, timeout=120) as response: return json.load(response)

    def completion_stream(self, run_id, messages, tools, provider=None, step=1, tool_choice=None, *, cancelled=None,
                          defer_display=False):
        '''Stream InternAI / OpenAI SSE tokens with automatic 429/5xx multi-model failover & backoff.'''
        api_key = (provider or {}).get('api_key') or self.key
        base_url = (provider or {}).get('base_url') or self.args.base_url
        primary_model = (provider or {}).get('model') or self.args.model
        is_internai = _is_tokenplan(base_url)
        is_byok = bool((provider or {}).get('api_key'))

        # Merge all leading system messages into ONE system message at index 0, and convert any mid-conversation system msg to user
        norm_msgs = []
        sys_parts = []
        for m_item in messages:
            if not norm_msgs and m_item.get('role') == 'system':
                if m_item.get('content'):
                    sys_parts.append(str(m_item['content']))
            elif m_item.get('role') == 'system':
                norm_msgs.append({'role': 'user', 'content': str(m_item.get('content') or '')})
            else:
                norm_msgs.append(m_item)
        if sys_parts:
            norm_msgs.insert(0, {'role': 'system', 'content': '\n\n'.join(sys_parts)})

        if is_internai and not is_byok:
            pool = [primary_model] + [m for m in INTERNAI_MODEL_IDS if m != primary_model]
        else:
            pool = [primary_model]

        last_err = None
        for round_idx in range(3):
            now = time.monotonic()
            ordered = [m for m in pool if self._model_cooldown.get(m, 0.0) <= now] + [m for m in pool if self._model_cooldown.get(m, 0.0) > now]
            for cand_model in ordered:
                if cancelled and cancelled.is_set():
                    raise _ProviderError('Model request cancelled')
                model = cand_model
                body = {'model': model, 'messages': norm_msgs,
                        'max_tokens': 8192, 'temperature': 0.2, 'stream': True}
                if is_internai:
                    body['stream_options'] = {'include_usage':True}
                if tools:
                    body['tools'] = tools
                    if tool_choice is not None:
                        body['tool_choice'] = tool_choice
                request = urllib.request.Request(
                    base_url.rstrip('/') + '/chat/completions',
                    data=json.dumps(body).encode(),
                    headers={
                        'Authorization': 'Bearer ' + api_key,
                        'Content-Type': 'application/json',
                        'Accept': 'text/event-stream',
                        'User-Agent': 'MindSpec/1.1',
                    },
                )
                reasoning_parts = []
                content_parts = []
                tool_calls_map = {}
                usage = {}
                finished = False
                finish_reason = None
                live = {'step': step, 'model': model, 'reasoning': '', 'content': '', 'streaming': True}
                # A spectrum summary must be checked against the grid before display.
                self._live_stream[run_id] = dict(live) if defer_display else live
                try:
                    attempt_t0 = time.monotonic()
                    last_chunk_t = attempt_t0
                    with urllib.request.urlopen(request, timeout=75) as response:
                        ctype = (response.headers.get('Content-Type') or '').lower()
                        if 'application/json' in ctype and 'event-stream' not in ctype:
                            data = json.load(response)
                            msg = _completion_message(data)
                            live.update(reasoning=msg.get('reasoning_content') or '',
                                        content=msg.get('content') or '', streaming=False)
                            data['served_model'] = model
                            return data
                        for raw_line in response:
                            if cancelled and cancelled.is_set():
                                raise _ProviderError('Model request cancelled')
                            now_t = time.monotonic()
                            if now_t - last_chunk_t > 65.0 or now_t - attempt_t0 > 240.0:
                                raise TimeoutError(f'SSE stream stalled or exceeded deadline ({model})')
                            last_chunk_t = now_t
                            line = raw_line.decode('utf-8', 'replace').strip()
                            if not line or line.startswith(':'):
                                continue
                            if line.startswith('data:'):
                                payload_str = line[5:].strip()
                                if payload_str == '[DONE]':
                                    finished = True
                                    break
                                try:
                                    chunk = json.loads(payload_str)
                                except json.JSONDecodeError:
                                    raise _ProviderError('Malformed SSE data from model') from None
                                if not isinstance(chunk, dict) or chunk.get('error'):
                                    raise _ProviderError('Model API reported a stream error')
                                if isinstance(chunk.get('usage'), dict):
                                    usage.update({k:v for k,v in chunk['usage'].items() if v is not None})
                                choices = chunk.get('choices')
                                if choices is None:
                                    continue
                                if not isinstance(choices, list) or (choices and not isinstance(choices[0], dict)):
                                    raise _ProviderError('Invalid model stream choices')
                                if not choices:
                                    continue
                                reason = choices[0].get('finish_reason')
                                _check_finish_reason(reason)
                                if reason in ('stop', 'tool_calls', 'function_call'):
                                    finished = True
                                    finish_reason = reason
                                delta = choices[0].get('delta')
                                if delta is None:
                                    continue
                                if not isinstance(delta, dict):
                                    raise _ProviderError('Invalid model stream delta')
                                rc = delta.get('reasoning_content') or delta.get('reasoning') or ''
                                ct = delta.get('content') or ''
                                batch = delta.get('tool_calls') or []
                                if not isinstance(rc, str) or not isinstance(ct, str) or not isinstance(batch, list):
                                    raise _ProviderError('Invalid model stream content')
                                if rc:
                                    reasoning_parts.append(rc)
                                if ct:
                                    content_parts.append(ct)
                                for tc in batch:
                                    if not isinstance(tc, dict):
                                        raise _ProviderError('Invalid model stream tool call')
                                    idx = tc.get('index', 0)
                                    if isinstance(idx, str) and re.fullmatch(r'[0-9]{1,6}', idx):
                                        idx = int(idx)
                                    fn = tc.get('function')
                                    if fn is None:
                                        fn = {}
                                    if (type(idx) is not int or idx < 0 or not isinstance(fn, dict)
                                            or any(fn.get(k) is not None and not isinstance(fn[k], str)
                                                   for k in ('name', 'arguments'))):
                                        raise _ProviderError('Invalid model stream tool fragment')
                                    slot = tool_calls_map.setdefault(idx, {
                                        'id': tc.get('id') or f'call_{step}_{idx}',
                                        'type': 'function',
                                        'function': {'name': '', 'arguments': ''},
                                    })
                                    if tc.get('id'):
                                        slot['id'] = tc['id']
                                    if fn.get('name'):
                                        slot['function']['name'] += fn['name']
                                    if fn.get('arguments'):
                                        slot['function']['arguments'] += fn['arguments']
                                live.update(reasoning=''.join(reasoning_parts), content=''.join(content_parts))
                        if not finished:
                            raise _ProviderError('Model stream ended before the completion marker')
                    last_err = None
                    break
                except urllib.error.HTTPError as he:
                    # A provider can echo credentials in the error body, even across a truncation boundary.
                    he.close()
                    last_err = RuntimeError(f'HTTP {he.code} ({model})')
                    if he.code in (429, 500, 502, 503, 504) or (len(pool) > 1 and he.code == 400):
                        self._model_cooldown[model] = time.monotonic() + (35.0 if he.code == 429 else 15.0)
                        continue
                    raise last_err from None
                except (TimeoutError, urllib.error.URLError, OSError) as ue:
                    last_err = ue
                    self._model_cooldown[model] = time.monotonic() + 15.0
                    continue
            if last_err is None:
                break
            if round_idx < 2:
                delay = 2.5 * (round_idx + 1)
                if cancelled is None:
                    time.sleep(delay)
                elif cancelled.wait(delay):
                    raise _ProviderError('Model request cancelled')
        if last_err is not None:
            raise last_err
        final_reasoning = ''.join(reasoning_parts)
        final_content = ''.join(content_parts)
        final_calls = [tool_calls_map[k] for k in sorted(tool_calls_map)]
        live.update(reasoning=final_reasoning, content=final_content, streaming=False)
        msg_out = {'role': 'assistant', 'content': final_content}
        if final_reasoning:
            msg_out['reasoning_content'] = final_reasoning
        if final_calls:
            msg_out['tool_calls'] = final_calls
        answer = {'choices': [{'message': msg_out, 'finish_reason': finish_reason}], 'usage': usage, 'served_model': model}
        _completion_message(answer)
        return answer

    def _previous_result(self, run_id):
        if not run_id:
            return {}
        with self.lock:
            row = self.db.execute("SELECT result FROM runs WHERE id=? AND status IN ('completed','failed')", (run_id,)).fetchone()
        return json.loads(row[0]) if row and row[0] else {}

    def _previous_steps(self, run_id):
        result = self._previous_result(run_id)
        outcomes = result.get('task_outcomes', [])
        values = result.get('results') or []
        names = result.get('tasks') or []
        # Keep the original step numbering, but never attach compacted or
        # mislabelled data from an older run to a different molecule.
        expected = sum(row.get('status') == 'completed' for row in outcomes)
        aligned = isinstance(values, list) and len(values) == expected
        index = 0
        steps = []
        for outcome in outcomes:
            value = None
            if outcome.get('status') == 'completed':
                if aligned and (not names or (index < len(names) and names[index] == outcome.get('task'))):
                    value = values[index]
                index += 1
            if outcome.get('task') in TASKS and outcome['task'] != 'nmr.verify.closed_loop':
                steps.append((outcome['task'], outcome.get('inputs', {}), value))
        return steps

    def _saved_uploads(self, previous, question, context):
        """Resolve each channel directly from its original request. Never use rounded chat text."""
        sources = context.get('_spectrum_sources')
        if not sources:
            original = context.get('upload_run_id', previous)
            if original == previous:
                return question.get('spectra', {}), {k:previous for k in question.get('spectra', {})}
            # Compatibility with single-file clarifications saved before channel references.
            with self.lock:
                row = self.db.execute("SELECT payload FROM runs WHERE id=? AND status IN ('completed','failed')", (original,)).fetchone()
            spectra = json.loads(row[0]).get('spectra', {}) if row else {}
            return spectra, {k:original for k in spectra}
        files = {previous:question.get('spectra', {})}
        for source in set(sources.values()) - {previous}:
            with self.lock:
                row = self.db.execute("SELECT payload FROM runs WHERE id=? AND status IN ('completed','failed')", (source,)).fetchone()
            if not row:
                return {}, {}
            files[source] = json.loads(row[0]).get('spectra', {})
        if any(k not in files[rid] for k, rid in sources.items()):
            return {}, {}
        return {k:files[rid][k] for k,rid in sources.items()}, sources

    def _resume_spectrum_choice(self, payload):
        previous = payload.get('previous_run_id')
        incoming = payload.get('spectra', {})
        text = _normalize_text(payload['prompt'])
        zh = bool(re.search(r'[\u4e00-\u9fff]', text))
        caption = _labelled_upload(text) if incoming else {}
        if caption:
            if caption.keys() <= incoming.keys():
                payload = {**payload, '_spectrum_subjects':caption}
            else:
                payload = {**payload, '_upload_issue':('附件与标注的谱种不符，请确认后重新上传。' if zh else
                                                      'The caption and uploaded spectrum type differ. Check the file and upload again.')}
        if _XYZ_LEGACY in text:
            return {**payload, '_upload_issue':'旧版工作台只发送了坐标预览，请更新页面后重新上传完整 XYZ 文件。'}
        repeat_xyz = bool(_REPEAT_REQUEST.search(text) and not _XYZ_ACTION.search(text)
                          and not _NO_TOOLS.search(text) and not _UPLOAD_ACTION.search(text)
                          and not re.search(r'氢谱|碳谱|核磁|质谱|nmr|ms/ms|[{}]', text, re.I))
        if payload.get('xyz'):
            if incoming:
                return {**payload, '_upload_issue':('请将 XYZ 构象和实测谱图分开发送，并分别说明要计算的任务。' if zh else
                                                    'Please send the XYZ conformer and measured spectra in separate requests.')}
            if repeat_xyz and not _extract_molecule_from_prompt(text, None, resolve_names=False)[0]:
                return _xyz_repeat(payload, self._previous_result(previous), zh)
            return payload
        if not previous and not incoming and not (_UPLOAD_REFERENCE.search(text) or _XYZ_REFERENCE.search(text)):
            return self._resume_history_labels(payload)
        if not previous and incoming:
            return payload
        row = None
        if previous:
            with self.lock:
                row = self.db.execute("SELECT payload,result FROM runs WHERE id=? AND status IN ('completed','failed')", (previous,)).fetchone()
        context = json.loads(row[1]) if row and row[1] else {}
        question = json.loads(row[0] or '{}') if row else {}
        has_xyz = bool(question.get('xyz') or context.get('has_xyz'))
        if not incoming and (has_xyz or _XYZ_REFERENCE.search(text)):
            refers = _XYZ_REFERENCE.search(text) or _UPLOAD_REFERENCE.search(text) or _MOLECULE_REFERENCE.search(text)
            change = re.search(r'换成|换为|改用|不要用|不使用|不用|忽略|另一个|instead|ignore|without|different sample', text, re.I)
            implicit = (_XYZ_ACTION.search(text) and not re.search(
                r'检索|搜索|匹配|实测|retriev|search|match|measured|[{}]|\b(?:of|for)\s+\w+|[\u4e00-\u9fff]{2,}的', text, re.I))
            # Never let an old conformer override a newly specified molecule or spectral query.
            if not change and not _extract_molecule_from_prompt(text, None, resolve_names=False)[0] and (
                    refers or (has_xyz and (repeat_xyz or implicit))):
                source = context.get('_xyz_source', previous)
                original = question
                if source != previous:
                    with self.lock:
                        saved = self.db.execute("SELECT payload FROM runs WHERE id=? AND status IN ('completed','failed')", (source,)).fetchone()
                    original = json.loads(saved[0]) if saved else {}
                if original.get('xyz') and has_xyz:
                    resumed = {**payload, 'xyz':original['xyz'], '_xyz_source':source}
                    return _xyz_repeat(resumed, context, zh) if repeat_xyz else resumed
                if has_xyz or (_XYZ_ACTION.search(text) and _XYZ_REFERENCE.search(text) and not _NO_TOOLS.search(text)
                               and re.search(r'刚才|上次|上传|附件|这份|previous|uploaded|attached', text, re.I)):
                    return {**payload, '_upload_issue':('找不到之前的 XYZ 文件，请重新上传。' if zh else
                                                         'The earlier XYZ file is unavailable. Please attach it again.')}
        expired = ('找不到之前上传的谱图，请重新上传后再计算。' if zh else
                   'The earlier upload is unavailable. Please attach the spectra again.')
        if (incoming and _REPEAT_REQUEST.search(text) and not _UPLOAD_ACTION.search(text)
                and not _NO_TOOLS.search(text)):
            # A fresh upload replaces the previous measurements. Only the identity
            # of a single assignment subject can carry over to the new sample.
            tasks = context.get('tasks', [])
            molecules = {item.get('inputs', {}).get('smiles') for item in context.get('task_outcomes', [])
                         if item.get('task') == 'nmr.assignment' and item.get('status') == 'completed'}
            if (set(tasks) == {'nmr.assignment'} and len(molecules) == 1 and None not in molecules
                    and not re.search(r'换成|换为|改用|instead|\b(?:for|with)\b', text, re.I)
                    and not _extract_molecule_from_prompt(text, None, resolve_names=False)[0]):
                action = '做归属' if zh else ' assign peaks'
                return {**payload, 'prompt':text + action + ' ' + json.dumps({'smiles':next(iter(molecules))})}
            return {**payload, '_upload_issue':('已收到新谱图，请指定分子和要做的任务。' if zh else
                                                  'New spectrum received. Specify the molecule and task.')}
        missing = set(context.get('missing_spectra', []))
        first_upload = bool(incoming and missing and not context.get('has_spectra')
                            and not context.get('upload_run_id'))
        # The original request can contain rejected files. Only an accepted result
        # can make them available to a later turn.
        if not (first_upload or context.get('has_spectra') or context.get('upload_run_id')):
            # A gap question can identify the exact channels to ask for and resume after upload.
            if (not incoming and not _GAP_REQUEST.search(text) and _UPLOAD_REFERENCE.search(text) and _UPLOAD_ACTION.search(text)
                    and not _NO_TOOLS.search(text) and _reuse_upload(text, context)):
                return {**payload, '_upload_issue':expired}
            if incoming or not context.get('clarification_kind'):
                return payload
            return self._apply_clarification(payload, context, question)

        extending_preview = False
        if incoming:
            # Explicit additions can extend a preview. A bare upload only completes
            # an existing question about specific missing channels.
            if not (_supplement_prompt(text) or caption):
                return payload
            if missing:
                resumed = {**payload, 'prompt':context['selection_prompt'],
                           'previous_run_id':context.get('source_run_id'),
                           'measured_answers':context.get('measured_answers', {}),
                           'spectrum_selection':context.get('spectrum_selection', {})}
            elif context.get('transport') == 'Spectrum preview' and _ADD_UPLOAD.match(text):
                extending_preview = True
                resumed = payload
            else:
                return payload
        else:
            resumed = self._apply_clarification(payload, context, question) if context.get('clarification_kind') else payload
            if resumed is payload and not _reuse_upload(text, context):
                return payload
        spectra, sources = ({}, {}) if first_upload else self._saved_uploads(previous, question, context)
        if not spectra and not first_upload:
            return {**payload, '_upload_issue':expired}
        declared = _supplement_channel(text) if incoming else None
        allowed = _UPLOAD_CHANNELS.difference(spectra) if extending_preview else missing
        subjects = context.get('_spectrum_subjects', {})
        expected = context.get('_missing_subject')
        mismatch = (expected and any(name != expected for name in caption.values())) or (
            context.get('_joint_spectra') and len(set(caption.values())) > 1)
        if incoming and (mismatch or not caption.keys() <= incoming.keys() or not incoming.keys() <= allowed
                         or (declared and declared not in incoming)):
            # Keep the original question and sources intact for a corrected upload.
            issue = ('谱种重复或与说明不符，未合并。原文件已保留。' if zh else
                     'The file was duplicated or mislabeled and was not merged. The earlier files are unchanged. ')
            if first_upload:
                issue = ('附件与所需的谱种不符，未合并。' if zh else 'The file does not match the requested spectrum type. ')
            if mismatch:
                issue = ('补充的谱图与当前任务的样品不一致，未合并。' if zh else
                         'The new spectra refer to a different sample and were not merged. ')
            if missing:
                issue += _missing_upload_message(missing, zh, expected)
            return {**resumed, 'spectra':spectra, '_spectrum_sources':sources,
                    '_spectrum_subjects':subjects,
                    '_upload_issue':issue, '_retry_context':context if missing else {'transport':'Spectrum preview'}}
        return {**resumed, 'spectra':{**spectra, **incoming}, '_spectrum_sources':sources,
                '_spectrum_subjects':{**subjects, **payload.get('_spectrum_subjects', {})}}

    def _resume_history_labels(self, payload):
        """Older clients send user/assistant text only. Recover labelled measurements, never guessed output peaks."""
        history = payload.get('history') or []
        if not history or not (_HC_LABEL.match(_normalize_text(payload['prompt'])) or payload['prompt'].lstrip().startswith('{')):
            return payload
        index = len(history)
        while index >= 2:
            question, reply = history[index - 2:index]
            if (question.get('role') != 'user' or reply.get('role') != 'assistant'
                    or not reply['content'].startswith(('请分别标注 ¹H 和 ¹³C 的实测峰表', 'Please label each measured peak list'))):
                break
            index -= 2
        if index == len(history):
            return payload
        original = history[index]['content']
        if not re.search(r'归属|指认|assign', original, re.I) or len(original) >= 2500:
            return payload
        # Recompute the question from the user's own input. Assistant text is only a hint.
        context = {'clarification_kind':'assignment_labels', 'selection_prompt': original}
        for turn in [*history[index+2::2], {'content':payload['prompt']}]:
            previous = self._analyze_harness_input(None, original, measured_answers=context.get('measured_answers'))
            if previous.get('clarification_kind') != 'assignment_labels':
                return payload
            context['measured_clause'] = previous['measured_clause']
            restored = self._apply_clarification({**payload, 'prompt':turn['content']}, context, {})
            if not restored.get('measured_answers'):
                return payload
            context['measured_answers'] = restored['measured_answers']
        return restored

    def _apply_clarification(self, payload, context, question):
        choice = payload['prompt'].strip()
        kind = context.get('clarification_kind')
        if kind in ('upload_channel', 'upload_grid'):
            channel = _supplement_channel(_normalize_text(choice))
            if channel not in (('ir','raman') if kind == 'upload_grid' else ('nmr_h','nmr_c')):
                return payload
            return {**payload, 'previous_run_id':context.get('source_run_id'),
                    'prompt':_SINGLE_UPLOAD.sub(_UPLOAD_LABELS[channel], context['selection_prompt'], count=1),
                    'measured_answers':context.get('measured_answers', {})}
        if kind == 'assignment_smiles' or context.get('needs_assignment_smiles'):
            name = re.sub(r'^(?:分子|结构|SMILES|molecule)\s*(?:为|是|is|:|=)?\s*', '',
                          _normalize_text(choice), flags=re.I).strip(' 。.!！')
            smiles, label, _ = _extract_molecule_from_prompt(name, None, resolve_names=False)
            if name in ('C','N','O','S','P','F','I','B'):
                smiles = label = name
            if smiles and len(name) <= 256 and label.lower() == name.lower():
                return {**payload, 'previous_run_id':context.get('source_run_id'),
                        'prompt':json.dumps({'smiles':smiles}) + ' ' + context['selection_prompt'],
                        'measured_answers':context.get('measured_answers', {})}
            if kind == 'assignment_smiles':
                return payload
        if kind in _CLAUSE_INPUT_CLARIFICATIONS:
            try:
                reply = json.loads(choice)
            except ValueError:
                reply = None
            if kind == 'assignment_labels':
                if isinstance(reply, dict) and reply.keys() <= {'1H','13C','nmr_h','nmr_c','peaks_1h','peaks_13c'}:
                    _, peaks = _assignment_peaks('', reply, None)
                else:
                    normalized = _normalize_text(choice)
                    if not _HC_LABEL.match(normalized) or re.search(r'预测|计算|检索|归属|指认|predict|calculate|assign|retrieve', normalized, re.I):
                        return payload
                    _, peaks = _assignment_peaks(normalized, {}, None)
                if not peaks:
                    return payload
            elif kind == 'nmr_formula':
                formula = reply.get('formula') if isinstance(reply, dict) else choice.strip()
                if isinstance(formula, str):
                    formula = re.sub(r'^(?:分子式|formula)\s*(?:为|是|is|:|=)?\s*', '',
                                     _normalize_text(formula), flags=re.I).rstrip('。.')
                if not isinstance(formula, str) or not re.fullmatch(r'(?:[A-Z][a-z]?\d*)+', formula):
                    return payload
                peaks = {'formula':formula}
            elif kind == 'nmr_candidates':
                candidates = reply.get('candidates') if isinstance(reply, dict) else reply
                if reply is None:
                    words = _normalize_text(choice).rstrip('。.').replace('\n', ',')
                    match = _CANDIDATE_LIST.fullmatch(words) or _CANDIDATE_LIST.fullmatch('候选 ' + words)
                    if match:
                        candidates = re.split(r'\s*(?:[,、;和与]|\band\b)\s*', match['items'], flags=re.I)
                    elif re.fullmatch(_CANDIDATE_TOKEN, words):
                        candidates = [words]
                if not isinstance(candidates, list) or not candidates or not all(isinstance(c, str) and c for c in candidates):
                    return payload
                peaks = {'candidates':candidates}
            elif isinstance(reply, dict) and reply and reply.keys() <= _SPECTRUM_FIELDS:
                peaks = reply
            elif isinstance(reply, dict) and reply and reply.keys() <= set().union(*_NMR_QUERY_ALIASES.values()):
                peaks = {'query': reply}
            else:
                normalized = _normalize_text(choice)
                remaining = _OPTICAL_PEAK_SERIES.sub(' ', normalized)
                if not re.fullmatch(r'(?:\s|[,;、。.!]|和|及|and|实测峰|峰位|峰|[:：])+', remaining, re.I):
                    if not _HC_LABEL.match(normalized):
                        return payload
                    _, groups = _assignment_peaks(normalized, {}, None)
                    peaks = {'query':groups} if groups else {}
                else:
                    peaks = _optical_retrieval_peaks('检索峰 ' + normalized)
            if not peaks or (kind == 'measured_peaks' and 'query' not in peaks and reply is None and
                             any(not math.isfinite(x) or x <= 0 for vs in peaks.values() for x in vs)):
                return payload
            answers = dict(context.get('measured_answers', {}))
            clause_key = str(context['measured_clause'])
            previous_query = answers.get(clause_key, {}).get('query')
            if previous_query and 'query' in peaks:
                query = nmr_query(peaks['query'])
                peaks = {'query':{**nmr_query(previous_query), **{k:v for k,v in query.items() if v}}}
            answers[clause_key] = {**answers.get(clause_key,{}), **peaks}
            return {**payload, 'previous_run_id':context.get('source_run_id'),
                    'prompt':context['selection_prompt'], 'measured_answers':answers,
                    'spectrum_selection':context.get('spectrum_selection', {})}
        if kind != 'spectrum_choice' or len(choice) > 96:
            return payload
        name = re.sub(r'^(?:选择|选|用|use\s+|the\s+)', '', choice, flags=re.I)
        name = re.sub(r'(?:的?那张|的?那组|光谱|谱|\bone|\bspectrum)[。.!！]?$', '', name, flags=re.I).strip(' .。!！')
        modalities = {'uvvis':'UV-Vis', 'uv-vis':'UV-Vis', '紫外':'UV-Vis', '紫外可见':'UV-Vis',
                      'ir':'IR', '实验红外':'IR', '红外':'IR', 'ir + raman':'IR + Raman', '理论红外和拉曼':'IR + Raman',
                      'hsqc':'HSQC','ei-ms':'EI-MS','ms/ms':'MS/MS',
                      '1h':'1H NMR','1h nmr':'1H NMR','氢':'1H NMR','13c':'13C NMR','13c nmr':'13C NMR','碳':'13C NMR'}
        modality = modalities.get(name.lower().replace('–','-'))
        ordinal = _ORDINAL_SOURCE.fullmatch(name)
        smiles, label, _ = _extract_molecule_from_prompt(name, None, resolve_names=False) if not (modality or ordinal) else (None,None,None)
        if not (modality or ordinal) and (not smiles or label.lower() != name.lower()):
            return payload
        choice_fields = {'option_index':_ordinal_index(ordinal[1])} if ordinal else (
            {'modality':modality} if modality else {'smiles':smiles})
        selection = {**context.get('spectrum_selection', {}), **choice_fields}
        return {**payload, 'previous_run_id': context.get('source_run_id', question.get('previous_run_id')),
                'prompt': context.get('selection_prompt') or question.get('prompt') or choice, 'spectrum_selection':selection,
                'measured_answers':context.get('measured_answers', {})}

    def _separate_predictions(self, clause, blocks=()):
        """Keep 'A's X and B's Y' separate, but keep 'A and B's X and Y' together."""
        # A solvent-only parameter is local to its clause. Keep the original
        # markers when splitting so the condition is applied to the right task.
        checked = re.sub(r'⟪(\d+)⟫', lambda m: ' ' if int(m[1]) < len(blocks)
                         and set(blocks[int(m[1])]) == {'solvent'} else m[0], clause)
        if (_SEPARATE_INPUTS.search(checked) or _REPEAT_REQUEST.search(clause)
                or _NO_TOOLS.search(clause) or _UPLOAD_HELP.search(clause)):
            return [clause]
        members = _coordinated_members(clause)
        if len(members) < 2:
            return [clause]
        subjects = [i for i, member in enumerate(members) if member.subject[0]]
        solvents = [i for i, member in enumerate(members) if member.solvents]
        anchors = subjects if len(subjects) > 1 else solvents
        if len(anchors) < 2:
            return [clause]
        # Use the same intent rules that build the real tool plan. A bare name
        # following a list of nuclei is not a second request on its own.
        whole = self._plan_harness_clause(clause, {}, *members[anchors[0]].subject, False)
        if whole['no_tools_requested']:
            return [clause]
        tasks = [self._plan_harness_clause(m.text, {}, *m.subject, False)['explicit_task_requested']
                 for m in members]
        # "1H and 13C of A and UV-Vis of B" vs "A 的氢谱和碳谱、B 的红外".
        prefix = any(re.search(r'\b(?:of|for)\s+', members[i].text, re.I) for i in anchors)
        cuts = [0]
        # A following list of bare names belongs to the next suffix in Chinese,
        # or the preceding prefix in English. Preserve task-only list members.
        last_task = max((i for i, requested in enumerate(tasks) if requested), default=-1)
        previous = 0
        found = False
        for left, right in zip(anchors, anchors[1:]):
            cut = left+1 if prefix else right
            found |= any(tasks[previous:cut])
            previous = cut
            if found and (any(tasks[cut:right+1]) if prefix else last_task >= cut):
                cuts.append(cut)
                found = False
        cuts.append(len(members))
        groups = [clause[members[a].start:members[b-1].end].strip() for a, b in zip(cuts, cuts[1:])]
        # A standalone trailing condition applies to the coordinated predictions.
        if (len(groups) > 1 and len(solvents) == 1 and solvents[0] == len(members)-1
                and not members[-1].subject[0] and not tasks[-1] and len(members[-1].solvents) == 1
                and re.search(r'溶剂|都用|均用|均在|\b(?:both|all|solvent)\b', members[-1].text, re.I)):
            solvent = members[-1].solvents[0]
            groups[:-1] = [group + ' ' + solvent for group in groups[:-1]]
        return groups

    def _analyze_harness_input(self, run_id, prompt, has_llm=False, *, previous_run_id=None, history=(), selection=None,
                               measured_answers=None, spectra=None, xyz=None, spectrum_subjects=None):
        text = _normalize_text(prompt)
        if xyz:
            # A structure file defines its own sample, independent of the chat history.
            previous_run_id, history = None, ()
            xyz = canonical_xyz(xyz)
            elements = {line.split()[0] for line in xyz.splitlines()[2:]}
            xyz_conflict = False
        blocks = []
        decoder = json.JSONDecoder()
        parts = []
        cursor = 0
        while (start := text.find('{', cursor)) >= 0:
            try:
                obj, length = decoder.raw_decode(text[start:])
            except ValueError:
                parts.append(text[cursor:start+1])
                cursor = start+1
                continue
            parts.extend((text[cursor:start], f' ⟪{len(blocks)}⟫ '))
            blocks.append(obj)
            cursor = start + length
        intent = ''.join([*parts, text[cursor:]])
        # Mask axes before both attachment binding and task planning, outside JSON inputs.
        intent = _HC_AXES.sub(' ', intent)
        if re.search(r'NMRGym', intent, re.I):
            # "Unassigned" describes the peak list. It does not request assignment.
            intent = re.sub(r'未(?:指认|归属)(?=的?峰)|\bunassigned\b', '', intent, flags=re.I)
        caption = _labelled_upload(text) if spectra else None
        global_no_tools = bool(_NO_TOOLS.search(intent) or (_CONDITION_WORD.search(intent) and _METHOD_QUESTION.search(intent))
                               or caption)
        original_intent = intent
        excluded = []
        if not global_no_tools:
            intent, excluded = _without_excluded_actions(intent)
        condition = None if global_no_tools else _conditional_request(intent)
        if condition:
            intent = condition['before'] + ', then ⟬conditional⟭ ' + condition['action']
        active_blocks = [blocks[int(i)] for i in re.findall(r'⟪(\d+)⟫', intent) if int(i) < len(blocks)]
        shared = active_blocks[0] if len(active_blocks) == 1 else {}
        short = _SHORT_REPLACEMENT.fullmatch(intent.strip()) if (previous_run_id or history) else None
        if short:
            name = (short[1] or short[2]).strip()
            _, recognized, _ = _extract_molecule_from_prompt(name, None, resolve_names=False)
            if recognized and recognized.lower() == name.lower():
                intent = f'换成{name}再算一次' if short[1] else f'Repeat for {name}'
        repeat = bool(_REPEAT_REQUEST.search(intent))
        refers_to_spectrum = bool(_SPECTRUM_REFERENCE.search(intent) or _ORDINAL_SOURCE.search(intent)
                                  or _BOTH_SPECTRA.search(intent) or _ASSIGN_EACH.search(intent))
        refers_to_molecule = bool(_MOLECULE_REFERENCE.search(intent))
        plural = bool(_PLURAL_MOLECULES.search(intent))
        continues = bool(_FOLLOWUP_ACTION.search(intent))
        follows_up = repeat or refers_to_spectrum or refers_to_molecule or continues or plural
        prior = self._previous_steps(previous_run_id) if follows_up and (
            not spectra or refers_to_molecule or (repeat and not _UPLOAD_ACTION.search(intent))) else []
        if selection:
            prior = [(task, fields, val) for task, fields, val in prior if task in _FORWARD_RETRIEVAL and
                     (not selection.get('smiles') or fields.get('smiles') == selection['smiles']) and
                     (not selection.get('modality') or _FORWARD_RETRIEVAL[task][1] == selection['modality'])]
        # Candidate structures are alternatives for ranking, never the query molecule.
        subject_text = _CANDIDATE_LIST.sub(' candidates ', intent)
        resolve_names = (not xyz and not blocks and subject_text == intent and not _UPLOAD_HELP.search(intent)
                         and not (repeat or refers_to_spectrum or refers_to_molecule or plural)
                         and not (spectra and _GAP_REQUEST.search(intent) and _gap_of_labelled_files(intent))
                         and not (spectra and _supplement_prompt(text)))
        smiles, label, unresolved = _extract_molecule_from_prompt(subject_text, shared, resolve_names=resolve_names)
        if smiles is None and shared.get('molecule'):
            smiles, label, unresolved = _extract_molecule_from_prompt('', {'smiles': shared['molecule']})
        zh_action = r'(?:分别|各自|依次)?(?:按|用|根据|做|给|预测|计算|检索|搜索|生成|指认|归属|反演|估算|算(?!一次)|测)'
        split = (r'\b(?:and\s+then|then|and(?:\s+also)?(?=\s+(?:predict|calculate|perform|search|retrieve|generate|rank|rerank|estimate|assign|annotate|denoise|calibrate)))\s+'
                 rf'|(?:然后|之后再|随后|接着|最后(?={zh_action})|(?:之?后|再)(?=\s*{zh_action})|[，,;]\s*再)'
                 r'|(?:[，,;]\s*并?|并)\s*(?=(?:分别|各自|逐一|依次)(?:做|进行|给出|给)?(?:峰位?|原子)?(?:归属|指认))'
                 r'|[，,;]\s*(?=(?:用|按|根据)第\s*(?:\d|[一二两三四五六七八九十]))')
        # A shared object in "predict and assign the carbon spectrum" belongs to both verbs.
        intent = re.sub(r'\b(predict|calculate)\s+and\s+(?=assign\b)', r'\1 ', intent, flags=re.I)
        if spectra:
            split += r'|并(?=(?:预测|计算|估算))'
        clauses = [part.strip(' ,;') for part in re.split(split, intent, flags=re.I) if part.strip(' ,;')]
        if global_no_tools:
            clauses = [intent]
        elif spectra and not condition:
            # In "A's 1H, B's 13C, assign both", the list is the object of
            # the verb. It must not become a set of extra forward predictions.
            joined = []
            for part in clauses:
                if (joined and _HC_LABEL.search(joined[-1]) and not _PREDICT_ACTION.search(joined[-1])
                        and not _UPLOAD_ACTION.search(joined[-1]) and _ASSIGN_ACTION.search(part)
                        and not _HC_LABEL.search(part) and not _PREDICT_ACTION.search(part)
                        and not _extract_molecule_from_prompt(part, None, resolve_names=False)[0]):
                    joined[-1] += ', ' + part
                elif (joined and _ASSIGN_ACTION.search(joined[-1]) and _HC_LABEL.search(part)
                      and not (_UPLOAD_ACTION.search(part) or _PREDICT_ACTION.search(part))
                      and re.match(r'(?:the\s+)?(?:13C|1H|¹³C|¹H|氢谱|碳谱)', part, re.I)):
                    joined.append(('归属 ' if re.search(r'[\u4e00-\u9fff]', part) else 'Assign ') + part)
                else:
                    joined.append(part)
            clauses = []
            for clause in joined:
                if _ASSIGN_ACTION.search(clause):
                    clauses.extend(_separate_upload_assignments(clause))
                elif (len(_GAP_REQUEST.findall(clause)) == 1
                      and re.search(r'红外|拉曼|(?<![a-z])(?:ir|raman)(?![a-z])', clause, re.I)
                      and not re.search(r'偶极矩|极化率|紫外|质谱|dipole|polarizab|uv.vis|ms/ms', clause, re.I)):
                    # A list of measured inputs to one gap is not a list of new predictions.
                    clauses.append(clause)
                else:
                    clauses.extend(self._separate_predictions(clause))
        elif not (xyz or spectra or condition or measured_answers):
            clauses = [part for clause in clauses for part in self._separate_predictions(clause, blocks)]
        molecules = {fields['smiles'] for _, fields, _ in prior if fields.get('smiles')}
        if not smiles and refers_to_molecule and excluded:
            excluded_subjects = {_extract_molecule_from_prompt(phrase, None, resolve_names=False)[0] for phrase in excluded}
            if len(excluded_subjects) == 1 and None not in excluded_subjects:
                smiles = label = next(iter(excluded_subjects))
                unresolved = None
        explicit_smiles = smiles
        if not previous_run_id and history and (refers_to_molecule or continues or repeat):
            question = next((turn['content'] for turn in reversed(history) if turn.get('role') == 'user'), '')
            question = _CANDIDATE_LIST.sub(' candidates ', _normalize_text(question))
            if len(question) < 2500 and not re.search(r'[{}]|检索|搜索|匹配|retriev|search|match|\bcandidates?\b|候选', question, re.I):
                for part in re.split(r'[,;、]|和|与|然后|再|\b(?:and|then)\b', question, flags=re.I):
                    earlier, _, _ = _extract_molecule_from_prompt(part, None, resolve_names=False)
                    if earlier:
                        molecules.add(earlier)
                if repeat and len(molecules) == 1 and not _CONDITION_WORD.search(question):
                    earlier = next(iter(molecules))
                    previous = self._plan_harness_clause(question, {}, earlier, earlier, None, False)
                    if (previous['explicit_task_requested'] and not previous['asks_assign']
                            and not previous['no_tools_requested'] and not _EXCLUSION.search(question)
                            and all(set(fields) <= {'smiles', 'solvent'} and fields.get('smiles') == earlier
                                    for _, fields in previous['plan'])):
                        prior = [(task, fields, None) for task, fields in previous['plan']]
        may_inherit = refers_to_molecule or refers_to_spectrum or (continues and not re.search(r'\b(?:of|for)\s+|的', intent, re.I))
        if not smiles and len(molecules) == 1 and may_inherit:
            smiles = label = next(iter(molecules))
            unresolved = None
        analyses = []
        planned_sources = []
        source_steps = {}
        previous_assignment_indices = []
        guarded_steps = {}
        step_count = 0
        molecule = (smiles, label, unresolved)
        shared_subjects = ([(s, s, None) for s in dict.fromkeys(f.get('smiles') for _, f, _ in prior if f.get('smiles'))]
                           if plural and not smiles else [])
        mentioned = {}
        upload_subjects = {k:{v} for k,v in (spectrum_subjects or {}).items()}
        grid_groups = []
        joint_upload = False
        ambiguous_upload = False
        for clause_index, clause in enumerate(clauses or [intent]):
            guarded = bool(condition and '⟬conditional⟭' in clause)
            clause = clause.replace('⟬conditional⟭', '')
            fields = {}
            markers = re.findall(r'⟪(\d+)⟫', clause)
            for marker in markers:
                if int(marker) < len(blocks):
                    fields.update(blocks[int(marker)])
            if 'molecule' in fields and 'smiles' not in fields:
                fields['smiles'] = fields['molecule']
            clause = re.sub(r'⟪\d+⟫', ' ', clause)
            candidate_list = _CANDIDATE_LIST.search(clause)
            if candidate_list:
                candidates = re.split(r'\s*(?:[,、;和与]|\band\b)\s*', candidate_list['items'], flags=re.I)
                fields.setdefault('candidates', candidates)
                clause = clause[:candidate_list.start('items')] + ' ' + clause[candidate_list.end('items'):]
            if (_HC_LABEL.search(clause) and re.search(r'\d\s*ppm|实测|测得|measured|observed', clause, re.I)
                    and re.search(r'检索|搜索|生成|retriev|search|generat|\brank\b', clause, re.I)):
                _, groups = _assignment_peaks(clause, {}, None)
                if groups:
                    query = nmr_query(fields.get('query', fields))
                    for nucleus, values in groups.items():
                        channel = _NMR_FORWARD_CHANNELS['nmr.forward.' + nucleus]
                        if not query[channel]:
                            query[channel] = values
                    fields['query'] = query
            replacement = (measured_answers or {}).get(str(clause_index))
            if replacement:
                if 'query' in replacement and isinstance(fields.get('query'), dict):
                    old_query = nmr_query(fields['query'])
                    new_query = nmr_query(replacement['query'])
                    replacement = {**replacement, 'query':{**old_query, **{k:v for k,v in new_query.items() if v}}}
                if _SPECTRUM_FIELDS.intersection(replacement):
                    fields = {k:v for k,v in fields.items() if k not in _SPECTRUM_FIELDS}
                fields.update(replacement)
            uploaded, upload_issue = {}, None
            choose_grid = (spectra and {'ir','raman'} <= spectra.keys() and _GAP_REQUEST.search(clause)
                           and _SINGLE_UPLOAD.search(clause)
                           and not re.search(r'红外|拉曼|核磁|(?<![a-z])(?:ir|raman|nmr)(?![a-z])', clause, re.I))
            use_prediction = bool(spectra and planned_sources and _ASSIGN_ACTION.search(clause)
                                  and not _UPLOAD_REFERENCE.search(clause)
                                  and not re.search(r'实测|测得|measured|observed', clause, re.I)
                                  and (_SPECTRUM_REFERENCE.search(clause) or _ORDINAL_SOURCE.search(clause)
                                       or (_ASSIGN_EACH.search(clause) and not _HC_LABEL.search(clause)
                                           and not _extract_molecule_from_prompt(clause, None, resolve_names=False)[0])))
            if spectra and not use_prediction:
                clause, uploaded, upload_issue = _upload_clause(clause, fields, spectra, molecule[0])
                fields.update(uploaded)
            has_spectrum = bool(uploaded) or any(fields.get(key) for key in _SPECTRUM_FIELDS)
            measured = {} if has_spectrum else _optical_retrieval_peaks(clause)
            if measured:
                fields.update(measured)
            local = molecule
            if len(clauses) > 1:
                local = _extract_molecule_from_prompt(clause, fields if markers else None, resolve_names=False)
                if (not xyz and not local[0] and not fields and not _PLURAL_MOLECULES.search(clause)
                        and re.search(r'\bof\s+(?!(?:this|the|its|these|those)\b)\w+|[\u4e00-\u9fff]{2,}的', clause, re.I)):
                    local = _extract_molecule_from_prompt(clause, None)
                if local[0] or local[2]:
                    molecule = local
                    shared_subjects = []
            # Lists can contain both molecule names and modality-only members.
            members = [] if fields.get('smiles') or _REPEAT_REQUEST.search(clause) else _coordinated_members(clause)
            named = [m for m in members if m.subject[0]]
            subjects = [m.subject for m in named] if len(named) > 1 else []
            if subjects:
                shared_subjects = subjects
            elif (_PLURAL_MOLECULES.search(clause) and not local[0] and not fields and mentioned
                  and not shared_subjects and not _SEPARATE_INPUTS.search(clause)
                  and not re.search(r'归属|指认|assign', clause, re.I)):
                subjects = list(mentioned.values())
            elif (shared_subjects and not local[0] and not local[2] and not fields and not guarded
                  and not _SEPARATE_INPUTS.search(clause) and not _SPECTRUM_REFERENCE.search(clause)
                  and not re.search(r'归属|指认|assign', clause, re.I)):
                subjects = shared_subjects
            for subject in subjects or [local]:
                if subject[0]:
                    mentioned[subject[0]] = subject
            if xyz and _XYZ_ACTION.search(clause) and not re.search(r'结构|分子式|structure|molecule|formula', clause, re.I):
                clause = re.sub(r'\bgenerate\b', 'predict', clause.replace('生成', '预测'), flags=re.I)
            target = subjects[0] if subjects else molecule
            labelled = {}
            if (uploaded and spectrum_subjects and not target[0] and _ASSIGN_ACTION.search(clause)
                    and _assignment_of_labelled_files(clause)):
                channels = uploaded.keys() & {'nmr_h','nmr_c'}
                if channels and channels <= spectrum_subjects.keys():
                    labelled = {k:spectrum_subjects[k] for k in channels}
                    sample = labelled.get('nmr_h') or labelled['nmr_c']
                    target = (sample,sample,None)
                elif 'hsqc_peaks' in uploaded and 'hsqc_peaks' in spectrum_subjects:
                    sample = spectrum_subjects['hsqc_peaks']
                    target = (sample,sample,None)
            analysis = self._plan_harness_clause(clause, fields, *target, has_llm)
            if uploaded and not analysis['no_tools_requested']:
                if analysis['asks_assign']:
                    if _unknown_list_subject(members or [_ListMember(0,len(clause),clause,local,[])]):
                        ambiguous_upload = True
                    if not local[0] and len(mentioned) > 1:
                        # A plural reference after two predictions may be bound
                        # only if every uploaded nucleus has a unique subject.
                        for task, inputs in analysis['plan']:
                            matching = {f.get('smiles') for t,f,_ in planned_sources
                                        if t == 'nmr.forward.' + inputs.get('nucleus','')}
                            if (task == 'nmr.assignment' and _ASSIGN_EACH.search(clause)
                                    and len(matching) == 1 and None not in matching):
                                inputs['smiles'] = next(iter(matching))
                            else:
                                ambiguous_upload = True
                    for task, inputs in analysis['plan']:
                        channel = ('hsqc_peaks' if task == 'nmr.hsqc.transpeaknet' else
                                   _UPLOAD_NUCLEI.get(inputs.get('nucleus')))
                        if task == 'nmr.assignment' and channel in labelled:
                            inputs['smiles'] = labelled[channel]
                        if channel in uploaded and channel in spectra and inputs.get('smiles'):
                            upload_subjects.setdefault(channel, set()).add(inputs['smiles'])
                query = uploaded.get('query', {})
                if ((query.get('h_nmr') and query.get('c_nmr')) or
                        (not analysis['asks_assign'] and {'nmr_h', 'nmr_c'} <= uploaded.keys())):
                    joint_upload = True
                    for member in named:
                        for match in _HC_LABEL.finditer(member.text):
                            channel = 'nmr_h' if match['proton'] else 'nmr_c'
                            upload_subjects.setdefault(channel, set()).add(member.subject[0])
            if (named and _unknown_list_subject(members) and not analysis['no_tools_requested']
                    and analysis['explicit_task_requested'] and not _SEPARATE_INPUTS.search(clause)):
                analysis['clarification'] = ('有分子名称未识别，请分别提供分子名称或 SMILES 和对应的任务。'
                                             if analysis['is_zh'] else
                                             'Please provide the name or SMILES and task for each molecule.')
            if xyz:
                xyz_conflict |= bool(molecule[0] or subjects or fields.keys() - {'reference_profile'} or measured)
                full_gap = 'vibrational.gap.ir_raman_hc'
                if (full_gap in analysis['requested_task_names'] and not {'C', 'H'} <= elements
                        and not re.search(r'nmr|核磁|四模态|four.modal|1h|13c|氢谱|碳谱', clause, re.I)):
                    reduced = 'vibrational.gap.ir_raman'
                    analysis['requested_task_names'] = [reduced if t == full_gap else t for t in analysis['requested_task_names']]
                    analysis['plan'] = [(reduced if t == full_gap else t, f) for t, f in analysis['plan']]
                analysis['plan'] = [(t, {**{k:v for k,v in f.items() if k == 'reference_profile'}, 'xyz':xyz}
                                     if t in _XYZ_TASKS else f)
                                    for t, f in analysis['plan']]
            if spectra and not analysis['no_tools_requested']:
                if uploaded:
                    missing = set()
                    for task, values in analysis['plan']:
                        needs_gallery = task.startswith(('vibrational.retrieval', 'spectroscopy.reranking'))
                        needs_candidates = task.startswith('nmr.retrieval.') and task.endswith('.s2m')
                        if needs_gallery or needs_candidates:
                            candidates = values.get('candidates')
                            if isinstance(candidates, str):
                                candidates = public_inputs({'candidates':candidates})['candidates']
                            if not isinstance(candidates, list) or len(candidates) < (2 if needs_gallery else 1):
                                analysis['clarification'] = (
                                    '请提供候选分子 SMILES 列表，例如 ["CCO","COC"]。' if analysis['is_zh'] else
                                    'Supply candidate SMILES, for example ["CCO","COC"].')
                                analysis['clarification_kind'] = 'nmr_candidates'
                        if task.startswith('nmr.generation.') and not values.get('query', {}).get('formula'):
                            analysis['clarification'] = ('请提供用于结构生成的分子式，例如 C2H6O。' if analysis['is_zh'] else
                                                         'Provide the molecular formula for structure generation, for example C2H6O.')
                            analysis['clarification_kind'] = 'nmr_formula'
                        if task in SPECTRAL_CHAIN_TASKS:
                            required = _spectral_channels(task)
                            missing.update(required.difference(values))
                            used = required.intersection(uploaded)
                            if used:
                                grid_groups.append(used)
                                if values.get('smiles'):
                                    for k in used:
                                        upload_subjects.setdefault(k, set()).add(values['smiles'])
                                known = set().union(*(upload_subjects.get(k, set()) for k in used))
                                if len(known) == 1 and task in GAP_TASKS and not values.get('smiles'):
                                    sample = next(iter(known))
                                    analysis['_missing_subject'] = sample
                                    if _gap_of_labelled_files(clause):
                                        values['smiles'] = sample
                                        analysis.update(smiles=sample, mol_label=sample, unresolved=None)
                                    elif (_unknown_list_subject(members or [_ListMember(0,len(clause),clause,local,[])])
                                          or re.search(r'未知|给\s*[a-zA-Z0-9_-]{3,}|\b(?:of|for)\s+(?!the\b|this\b|that\b|both\b)\w+', clause, re.I)):
                                        ambiguous_upload = True
                    if missing:
                        analysis['missing_spectra'] = sorted(missing)
                        upload_issue = _missing_upload_message(missing, analysis['is_zh'], analysis['mol_label'])
                elif (not upload_issue and (caption or _supplement_prompt(clause) or
                      re.search(r'分析|解读|解释|描述|查看|analy[sz]|interpret|describe|explain', clause, re.I))
                      and not re.search(r'预测|计算|生成|predict|calculate|generate', clause, re.I)):
                    analysis.update(no_tools_requested=True, explicit_task_requested=False, plan=[],
                                    requested_task_names=[], unavailable=[], chain_assign=False)
            if (may_inherit and not molecule[0] and not subjects and len(molecules) > 1 and not refers_to_spectrum
                    and not analysis['no_tools_requested']):
                analysis['clarification'] = ('请指定要计算的分子。' if analysis['is_zh'] else
                                             'Which molecule should I use?')
            if analysis['needs_peak_labels'] and not analysis['no_tools_requested']:
                analysis['clarification'] = (
                    '请分别标注 ¹H 和 ¹³C 的实测峰表，例如「¹H: 1.2, 3.6 ppm; ¹³C: 12, 58 ppm」。'
                    if analysis['is_zh'] else 'Please label each measured peak list, e.g. “1H: 1.2, 3.6 ppm; 13C: 12, 58 ppm”.')
                analysis['clarification_kind'] = 'assignment_labels'
            joint_task = _NMR_JOINT_TASKS.intersection(analysis['requested_task_names'])
            if joint_task and previous_run_id and not spectra and not follows_up and not prior:
                prior = self._previous_steps(previous_run_id)
            steps = []
            for task, inputs in analysis['plan']:
                steps.append((task, inputs))
                if analysis['chain_assign'] and task in ('nmr.forward.1H', 'nmr.forward.13C'):
                    steps.append(('nmr.assignment', {**inputs, 'nucleus': task.rsplit('.', 1)[1]}))
            steps.extend((task, {}) for task in analysis['unavailable'])
            solvents = [v for m in members for v in m.solvents]
            compare_solvents = (len(set(solvents)) > 1 and 'solvent' not in fields and
                                all(t in _NMR_FORWARD_CHANNELS or t in SOLUTION_TASKS or t in
                                    ('nmr.assignment', 'nmr.hsqc.transpeaknet') for t, _ in steps))
            if (subjects or compare_solvents) and steps and all('smiles' in inputs for _, inputs in steps):
                paired = bool(_PAIR_IN_ORDER.search(clause))
                bind_tasks = paired and len(analysis['plan']) > 1
                bind_solvents = compare_solvents and (paired or (
                    len(named) > 1 and all(len(member.solvents) == 1 for member in named)))
                order = []
                if bind_tasks:
                    # Task catalog order may differ from the word order in "13C and 1H ... respectively".
                    for member in members:
                        parsed = self._plan_harness_clause(member.text, {}, *member.subject, False)
                        if parsed['explicit_task_requested']:
                            order.extend(t for t, _ in parsed['plan'])
                if (subjects and not compare_solvents and len(steps) == 1 and steps[0][0] == 'nmr.assignment'
                        and uploaded and _SHARED_UPLOAD.search(clause)):
                    analysis['plan'] = steps = _expand_predictions(steps, [{'smiles':s[0]} for s in subjects], [])
                elif any(key in fields for key in ('peaks_ppm','peaks','hsqc_peaks','query','ir','raman')) or analysis['peaks_ppm']:
                    analysis['clarification'] = ('请分别标明每个分子对应的谱峰。' if analysis['is_zh'] else
                                                 'Please specify which spectrum belongs to each molecule.')
                elif ((bind_tasks and (len(order) != len(subjects)
                                       or set(order) != {t for t,_ in analysis['plan']}))
                      or (bind_solvents and len(subjects) != len(solvents))):
                    analysis['clarification'] = ('请逐一写明每个分子的谱种和溶剂。' if analysis['is_zh'] else
                                                 'Please specify the spectrum and solvent for each molecule.')
                else:
                    variants = []
                    for number, (smi, _, _) in enumerate(subjects or [molecule]):
                        if compare_solvents:
                            choices = [solvents[number]] if bind_solvents else dict.fromkeys(solvents)
                            variants.extend({'smiles':smi, 'solvent':solvent} for solvent in choices)
                        else:
                            variants.append({'smiles':smi})
                    analysis['plan'] = _expand_predictions(analysis['plan'], variants, order)
                    steps = _expand_predictions(steps, variants, order)
                    if subjects:
                        analysis['recognition']['summary'] = ', '.join(label for _, label, _ in subjects)
            analysis['steps'] = steps
            # Reuse a unique, compatible prediction for a later named assignment in this request.
            # Keep explicit requests for a new prediction, a different solvent, or measured peaks separate.
            reuse_assignment = (planned_sources and analysis['chain_assign'] and analysis['explicit_task_requested']
                                and not has_spectrum and not follows_up and not subjects
                                and not re.search(r'预测|重算|实测|测得|\b(?:predict|recalculate|measured|observed)\b', clause, re.I)
                                and len(steps) in (2, 4) and all(
                                    steps[i][0] in _NMR_FORWARD_CHANNELS and steps[i+1][0] == 'nmr.assignment'
                                    for i in range(0, len(steps), 2)))
            if reuse_assignment:
                assignments = []
                for i in range(0, len(steps), 2):
                    forward, required = steps[i]
                    matches = [(f, idx) for t, f, idx in planned_sources if t == forward and f.get('smiles')
                               and all(f.get(key) == value for key, value in required.items())]
                    if len(matches) != 1:
                        break
                    source, idx = matches[0]
                    assignments.append((idx, ('nmr.assignment', {**source, **steps[i+1][1]})))
                else:
                    analysis['plan'] = analysis['steps'] = [step for _, step in assignments]
                    analysis['requested_task_names'] = ['nmr.assignment']
                    analysis['chain_assign'] = False
                    for offset, (idx, _) in enumerate(assignments):
                        source_steps[step_count + offset] = idx
            implicit_spectrum = bool(analyses and not analysis['explicit_task_requested'] and
                                     re.search(r'检索|搜索|retriev|search|归属|指认|assign', clause, re.I))
            named_spectrum = bool(planned_sources and local[0] and
                                  (not markers or _extract_molecule_from_prompt(clause, None, resolve_names=False)[0]) and
                                  any('retrieval' in task for task, _ in steps) and
                                  any(_retrieval_target(t, analysis['requested_task_names']) for t, _, _ in planned_sources))
            joint_request = bool(joint_task)
            repeat_here = (analyses and local[0] and not analysis['explicit_task_requested']
                           and not fields and not spectra and not guarded and not _SPECTRUM_REFERENCE.search(clause)
                           and (_REPEAT_REQUEST.search(clause) or re.search(
                               r'(?:算|做|预测|测).{1,48}的[。!?？]*$|也一样|也来一份|(?:做|算|重复)一遍', clause)))
            if not xyz and (joint_request or (not uploaded and (follows_up or implicit_spectrum or named_spectrum or repeat_here))) and not analysis['no_tools_requested']:
                # A molecule reference can supply the SMILES, never a missing measured channel.
                sources = [] if uploaded else prior
                if repeat_here:
                    sources = [(t, f, None) for t, f in analyses[-1]['steps']]
                    if len({f.get('smiles') for _,f,_ in sources}) > 1:
                        # Repeating a shared list for one new molecule runs each condition only once.
                        first = sources[0][1].get('smiles')
                        sources = [row for row in sources if row[1].get('smiles') == first]
                    if (analyses[-1].get('clarification') or
                            any(not f.get('smiles') or t == 'nmr.assignment' for t,f,_ in sources)):
                        sources = []
                ordinal = _ORDINAL_SOURCE.search(clause)
                assign_each = ((planned_sources or prior) and not local[0] and not uploaded
                               and not has_spectrum and not analysis['peaks_ppm']
                               and _ASSIGN_EACH.search(clause) and not re.search(r'预测|predict', clause, re.I))
                spectrum_ref = (implicit_spectrum or named_spectrum or joint_request or
                                bool(_SPECTRUM_REFERENCE.search(clause) or _BOTH_SPECTRA.search(clause) or ordinal or assign_each))
                deferred = bool(not uploaded and spectrum_ref and planned_sources and
                                not re.search(r'上一轮|上次|previous (?:turn|request)|last (?:turn|request)', clause, re.I))
                if deferred:
                    sources = planned_sources
                    if selection:
                        sources = [(t, f, i) for t, f, i in sources
                                   if (not selection.get('smiles') or f.get('smiles') == selection['smiles']) and
                                   (not selection.get('modality') or _FORWARD_RETRIEVAL[t][1] == selection['modality'])]
                    if not ordinal and (joint_request or _BOTH_SPECTRA.search(clause)):
                        current_nmr = {(t, f.get('smiles')) for t, f, _ in sources if t in _NMR_FORWARD_CHANNELS}
                        current_molecules = {mol for _, mol in current_nmr}
                        saved = [(t, f, val) for t, f, val in prior if t in _NMR_FORWARD_CHANNELS
                                 and (t, f.get('smiles')) not in current_nmr
                                 and (not current_molecules or f.get('smiles') in current_molecules)]
                        sources = [*sources, *saved]
                if ordinal:
                    number, unit = ordinal.groups()
                    index = _ordinal_index(number)
                    if unit == '步' and deferred:
                        sources = [item for item in sources if item[2] == index]
                    else:
                        if unit != '步':
                            sources = [item for item in sources if item[0] in _FORWARD_RETRIEVAL]
                        sources = sources[index:index + 1]
                self._resolve_followup(analysis, clause, fields, sources, bool(_REPEAT_REQUEST.search(clause) or repeat_here),
                                       spectrum_ref, explicit_smiles if len(clauses) == 1 else local[0], deferred,
                                       (selection or {}).get('option_index'), (selection or {}).get('smiles'))
            if (not analysis['no_tools_requested'] and
                    any(t in _ALTERNATIVE_SPECTRUM_INPUTS for t, _ in analysis['steps']) and
                    _optical_peaks_need_clarification(clause, measured, fields)):
                analysis['clarification'] = ('请按谱种分别给出有效的实测峰值和单位。' if analysis['is_zh'] else
                                             'Please list valid measured peak positions and units for each spectrum.')
                analysis['clarification_kind'] = 'measured_peaks'
            elif (not analysis['no_tools_requested'] and not has_spectrum and not measured and
                  re.search(r'实测|测得|\bmeasured\b|\bobserved\b', clause, re.I) and
                  re.search(r'检索|搜索|匹配|retriev|search|match', clause, re.I) and
                  (not analysis['steps'] or any(t in _ALTERNATIVE_SPECTRUM_INPUTS for t, _ in analysis['steps']))):
                analysis['clarification'] = ('请提供要检索的实测峰值和单位。' if analysis['is_zh'] else
                                             'Please provide the measured peaks and their units for retrieval.')
                analysis['clarification_kind'] = 'measured_peaks'
            if spectra and not analysis['no_tools_requested']:
                if choose_grid:
                    analysis.update(clarification=('请指定红外谱或拉曼谱。' if analysis['is_zh'] else
                                                   'Which spectrum should I use, IR or Raman?'),
                                    clarification_kind='upload_grid', missing_spectra=[])
                elif (not upload_issue and uploaded and spectra.keys() == {'nmr_h', 'nmr_c'}
                        and _SINGLE_UPLOAD.search(clause) and not _HC_LABEL.search(clause)):
                    analysis['clarification'] = ('请指定氢谱或碳谱。' if analysis['is_zh'] else
                                                 'Which spectrum should I use, 1H or 13C?')
                    analysis['clarification_kind'] = 'upload_channel'
                elif upload_issue:
                    if not uploaded and not analysis.get('missing_spectra'):
                        for task, values in analysis['plan']:
                            if task in GAP_TASKS and _spectral_channels(task).isdisjoint(spectra):
                                missing = _spectral_channels(task).difference(values)
                                if missing:
                                    analysis['missing_spectra'] = sorted(missing)
                                    upload_issue = _missing_upload_message(missing, analysis['is_zh'], analysis['mol_label'])
                    if not uploaded and not analysis.get('missing_spectra') and analysis['asks_assign']:
                        requested = {'nmr_h' if m['proton'] else 'nmr_c' for m in _HC_LABEL.finditer(clause)}
                        if requested and requested.isdisjoint(spectra) and 'hsqc' not in clause.lower():
                            analysis['missing_spectra'] = sorted(requested)
                            upload_issue = _missing_upload_message(requested, analysis['is_zh'], analysis['mol_label'])
                    analysis['clarification'] = upload_issue
                    analysis['clarification_kind'] = 'missing_spectra' if analysis.get('missing_spectra') else None
                elif uploaded and analysis.get('clarification_kind') in ('assignment_labels', 'measured_peaks'):
                    if 'query' in uploaded:
                        query = nmr_query(uploaded['query'])
                        missing = {name for name,k in [('nmr_h','h_nmr'),('nmr_c','c_nmr')] if not query[k]}
                    else:
                        missing = {'nmr_h', 'nmr_c'}.difference(uploaded)
                    if len(missing) == 1:
                        analysis['missing_spectra'] = sorted(missing)
                        analysis['clarification'] = _missing_upload_message(missing, analysis['is_zh'])
                elif (uploaded and analysis['asks_assign'] and not analysis['smiles'] and not analysis.get('clarification')):
                    analysis['clarification'] = ('请提供需要归属的分子 SMILES，例如 CCO。' if analysis['is_zh'] else
                                                 'Provide the SMILES of the molecule to assign, for example CCO.')
                    analysis['clarification_kind'] = 'assignment_smiles'
            if not analysis['no_tools_requested']:
                for task, values in analysis['steps']:
                    if task not in SPECTRAL_CHAIN_TASKS:
                        continue
                    if values.get('reference_profile') == 'qm9s':
                        analysis.update(clarification=('QM9S 谱有 997 个点，此任务需要 1024 点的 openSpec 谱。'
                                       if analysis['is_zh'] else 'QM9S has 997 points. This task needs a 1024-point openSpec spectrum.'),
                                        clarification_kind=None, missing_spectra=[])
                        break
                    if task not in GAP_TASKS or analysis.get('clarification'):
                        continue
                    required = _spectral_channels(task)
                    measured_grid = _MEASURED_GRID.search(clause)
                    if measured_grid and any((spectra or {}).get(k, {}).get('domain') == 'theoretical' for k in required):
                        analysis.update(clarification=('附件标为理论谱，请上传实测谱。' if analysis['is_zh'] else
                                                       'The attachment is labelled theoretical. Please upload a measured spectrum.'),
                                        clarification_kind=None)
                    elif not spectra and (measured_grid or (not xyz and _UPLOAD_REFERENCE.search(clause))):
                        missing = required.difference(values)
                        if missing:
                            analysis.update(clarification=_missing_upload_message(missing, analysis['is_zh']),
                                            clarification_kind='missing_spectra', missing_spectra=sorted(missing))
            if analysis.get('uses_previous_peaks'):
                previous_assignment_indices.extend(range(step_count, step_count + len(analysis['steps'])))
            for offset, index in analysis.get('assignment_sources', {}).items():
                source_steps[step_count + offset] = index
            if 'source_step' in analysis:
                source_steps[step_count] = analysis['source_step']
            if previous_run_id and _REPEAT_REQUEST.search(clause) and not analysis['explicit_task_requested']:
                saved = self._previous_result(previous_run_id).get('step_conditions', {})
                if saved and [t for t,_ in analysis['steps']] == [t for t,_,_ in prior]:
                    for index, (source_index, field, unit, op, limit) in saved.items():
                        guarded_steps[step_count + int(index)] = (step_count + source_index, field, unit, op, limit)
                elif saved and not analysis.get('clarification'):
                    analysis['clarification'] = ('请指定要重复的步骤和判断条件。' if analysis['is_zh'] else
                                                 'Specify the steps and condition to repeat.')
            if guarded:
                previous_steps = [item for a in analyses for item in a['steps']]
                subject_smiles, _, _ = _extract_molecule_from_prompt(condition['subject'], None, resolve_names=False)
                sources = [(i, t) for i, (t, f) in enumerate(previous_steps)
                           if t in (condition['tasks'] or _CONDITION_PROPERTIES)
                           and (not subject_smiles or f.get('smiles') == subject_smiles)]
                if not condition['tasks']:
                    sources = [(i, t) for i,t in sources if i == step_count - 1]
                if len(sources) == 1 and analysis['steps']:
                    i, t = sources[0]
                    key, unit, _, allowed_units = _CONDITION_PROPERTIES[t]
                    if not condition['unit'] or condition['unit'] in allowed_units:
                        for target_index in range(step_count, step_count + len(analysis['steps'])):
                            guarded_steps[target_index] = (i, key, unit, condition['op'], condition['threshold'])
            for task, inputs in analysis['steps']:
                if task in _FORWARD_RETRIEVAL:
                    planned_sources.append((task, inputs, step_count))
                step_count += 1
            analyses.append(analysis)
        info = dict(analyses[0])
        info['text'] = text
        info['upload_caption'] = bool(caption)
        info['source_steps'] = source_steps
        info['previous_assignment_indices'] = previous_assignment_indices
        info['guarded_steps'] = guarded_steps
        info['ordered'] = len(analyses) > 1 or any(len(a['steps']) != len(set(task for task, _ in a['steps'])) for a in analyses)
        unresolved_clause = next((i for i, a in enumerate(analyses) if a.get('clarification')), None)
        clarification = analyses[unresolved_clause] if unresolved_clause is not None else {}
        info['clarification'] = clarification.get('clarification')
        info['clarification_kind'] = clarification.get('clarification_kind')
        info['missing_spectra'] = clarification.get('missing_spectra', [])
        if info['missing_spectra'] and any(t in SPECTRAL_CHAIN_TASKS for t,_ in clarification['steps']):
            info['_joint_spectra'] = True
            info['_missing_subject'] = clarification.get('_missing_subject') or clarification.get('smiles')
        elif info['missing_spectra'] and clarification.get('asks_assign') and not clarification.get('unavailable'):
            info['_missing_subject'] = clarification.get('smiles')
        info['needs_assignment_smiles'] = bool(info['missing_spectra'] and clarification.get('asks_assign')
                                               and not clarification.get('smiles'))
        if condition is not None and not guarded_steps:
            info['clarification'] = ('请明确用哪一步的数值判断条件，并给出比较符、阈值、单位和满足条件时要执行的任务。'
                                     if any('\u4e00' <= ch <= '\u9fff' for ch in original_intent) else
                                     'Specify the result to compare, the threshold and unit, and the task to run when the condition is met.')
            info['clarification_kind'] = None
        if info['clarification_kind'] in _CLAUSE_INPUT_CLARIFICATIONS:
            info['measured_clause'] = unresolved_clause
        for key in ('plan', 'steps'):
            info[key] = [item for analysis in analyses for item in analysis[key]]
        for key in ('unavailable', 'requested_task_names'):
            info[key] = list(dict.fromkeys(task for analysis in analyses for task in analysis[key]))
        for flag in ('asks_assign', 'needs_peak_labels', 'chain_assign', 'is_open_ended', 'explicit_task_requested'):
            info[flag] = any(analysis[flag] for analysis in analyses)
        info['no_tools_requested'] = global_no_tools or all(a['no_tools_requested'] for a in analyses)
        if info['explicit_task_requested'] and info['steps']:
            # "Comprehensive" must not make explicitly requested predictions optional.
            info['is_open_ended'] = False
        if excluded:
            info['is_open_ended'] = False
            planned_names = {task for task, _ in info['steps']}
            for phrase in excluded:
                bound_smiles, label, unknown = _extract_molecule_from_prompt(phrase, None, resolve_names=False)
                negative = self._plan_harness_clause(phrase, {}, bound_smiles, label, unknown, False)
                info.setdefault('declined_models', []).extend((task, bound_smiles) for task in negative['requested_task_names'])
                denied = planned_names.intersection(negative['requested_task_names'])
                if denied and any(task in denied and (not bound_smiles or bound_smiles == f.get('smiles'))
                                  for task, f in info['steps']):
                    tasks = ', '.join(sorted(denied))
                    info['clarification'] = (f'当前请求既需要又排除了 {tasks}。请补充所需的实测输入，或明确允许执行的步骤。'
                                             if info['is_zh'] else f'The request both requires and excludes {tasks}. '
                                             'Supply the measured input or specify which steps to run.')
                    info['clarification_kind'] = None
                    break
            if not info['steps']:
                info['no_tools_requested'] = True
                info['exclusions_only'] = not re.search(r'解释|说明|为什么|什么|explain|describe|why|what', intent, re.I)
        info['is_zh'] = any('\u4e00' <= ch <= '\u9fff' for ch in original_intent)
        if spectra and not info['no_tools_requested']:
            mixed_grid = not _bind_joint_channels(grid_groups, upload_subjects)
            different_samples = len(upload_subjects.get('nmr_h', set()) | upload_subjects.get('nmr_c', set())) > 1
            reused = any(len(names) > 1 for names in upload_subjects.values())
            if info['clarification_kind'] == 'upload_grid':
                issue = None
            elif mixed_grid:
                issue = ('谱图的分子标注冲突。联合计算需要同一样品的谱图，请按样品分别提交。' if info['is_zh'] else
                         'The spectrum labels refer to different molecules. Use spectra from the same sample for each calculation.')
            elif joint_upload and different_samples:
                issue = ('联合计算需要同一样品的氢谱和碳谱，请分开提交不同分子的谱图。' if info['is_zh'] else
                         'Joint analysis requires 1H and 13C spectra from the same sample. Submit different molecules separately.')
            elif ambiguous_upload or (reused and not _SHARED_UPLOAD.search(intent)):
                issue = ('请分别标明每个分子对应的谱峰。同一核种的不同样品请分开发送。' if info['is_zh'] else
                         'Specify which peaks belong to each molecule. Send different samples for the same nucleus separately.')
            else:
                issue = None
            if issue:
                info.update(clarification=issue, clarification_kind=None, steps=[], plan=[], missing_spectra=[])
            elif not info['clarification'] or info['missing_spectra']:
                info['_spectrum_subjects'] = {k:next(iter(names)) for k,names in upload_subjects.items()
                                               if len(names) == 1 and k in spectra and not _SHARED_UPLOAD.search(intent)}
        if xyz:
            summary = xyz_summary(xyz)
            info.update(is_open_ended=False, smiles=None, mol_label=summary['formula'], unresolved=None)
            info['recognition'].update(input_type='xyz', molecule=summary['formula'], smiles=None,
                                       summary=f"XYZ · {summary['formula']} · {summary['atom_count']} atoms",
                                       **summary)
            tasks = {task for task, _ in info['steps']}
            error = None
            if xyz_conflict:
                error = ('请将 XYZ 构象和其他分子或谱图输入分开发送。' if info['is_zh'] else
                         'Please send the XYZ conformer separately from other structures or spectra.')
            elif 'vibrational.gap.ir_raman_hc' in tasks and not {'C','H'} <= elements:
                error = ('此构象缺少氢或碳原子，无法计算四模态能隙。可改用红外和拉曼。' if info['is_zh'] else
                         'The four-channel gap requires both H and C atoms. Try IR and Raman instead.')
            elif tasks - _XYZ_TASKS or info['asks_assign']:
                error = ('XYZ 坐标只用于理论红外、拉曼和能隙预测。其他结构任务请提供 SMILES，实测峰归属还需提供峰表。'
                         if info['is_zh'] else 'XYZ supports theoretical IR, Raman and gap predictions. '
                         'Supply SMILES for other structure tasks and a peak list for measured assignments.')
            if error and not info['no_tools_requested']:
                info.update(clarification=error, clarification_kind=None, steps=[], plan=[])
            if not info['steps']:
                info['no_tools_requested'] = True
        if spectra and not info['steps'] and not info.get('clarification'):
            info['no_tools_requested'] = True
        stage = info.pop('planning')
        stage['tasks'] = [task for task, inputs in info['steps']]
        if stage['tasks'] and not info['clarification']:
            stage['mode'] = info['mode'] = 'hybrid_mcp_llm' if has_llm else 'spectroscopy_tools'
        if info.get('clarification'):
            stage['summary'] = info['clarification']
        elif len(analyses) > 1 or follows_up:
            stage['summary'] = ' → '.join(stage['tasks']) or stage['summary']
        recognition = info.pop('recognition')
        if run_id is not None:
            self.event(run_id, 'harness_stage', recognition)
            self.event(run_id, 'harness_stage', stage)
        return info

    def _resolve_followup(self, info, intent, supplied, prior, repeat, spectrum_ref, explicit_smiles, deferred, option_index,
                          selected_smiles=None):
        zh = info['is_zh']
        plan = info['steps']
        missing = ('请提供要使用的分子、谱峰或任务名称。' if zh else
                   'Please specify the molecule, spectrum or task to use.')
        joint = next((task for task, _ in plan if task in _NMR_JOINT_TASKS), None)
        if (not joint and _BOTH_SPECTRA.search(intent) and
                {t for t, _, _ in prior if t in _FORWARD_RETRIEVAL} == _NMR_FORWARD_CHANNELS.keys()):
            if re.search(r'检索|搜索|retriev|search', intent, re.I):
                joint = 'nmr.retrieval.hc.s2m'
            elif re.search(r'生成|generat', intent, re.I):
                joint = 'nmr.generation.hc'
        if joint and spectrum_ref:
            self._plan_joint_nmr(info, joint, supplied, prior, explicit_smiles or selected_smiles, option_index)
            return
        if (spectrum_ref and len(plan) == 1 and plan[0][0] in GAP_TASKS
                and not VIB_CHANNELS.intersection(supplied)
                and not (_MEASURED_GRID.search(intent) or _UPLOAD_REFERENCE.search(intent))):
            task, inputs = plan[0]
            options = [(fields, value) for name, fields, value in prior if name == 'vibrational.forward'
                       and (not explicit_smiles or fields.get('smiles') == explicit_smiles)]
            if len(options) != 1:
                info['clarification'] = ('请指定一张用于计算能隙的理论振动谱。' if zh else
                                         'Specify one predicted vibrational spectrum for the gap.')
                return
            fields, value = options[0]
            if fields.get('reference_profile') == 'qm9s':
                inputs['reference_profile'] = 'qm9s'
                return
            if fields.get('smiles'):
                inputs['smiles'] = fields['smiles']
            if deferred and type(value) is int:
                info['source_step'] = value
            else:
                try:
                    inputs = _gap_from_prediction(task, inputs, ('vibrational.forward', fields.get('smiles'), value))
                except ValueError:
                    info['clarification'] = missing
                    return
            info['plan'] = info['steps'] = [(task, inputs)]
            return
        if spectrum_ref and re.search(r'检索|搜索|匹配|指认|归属|retriev|search|assign|match', intent, re.I):
            assignment = bool(re.search(r'归属|指认|assign', intent, re.I))
            if not assignment and supplied and not plan:
                peak_inputs = public_inputs(supplied)
                targets = []
                for task, keys in (
                    ('uvvis.retrieval', ('peaks_nm', 'peaks_ev', 'lambda_max_nm')),
                    ('vibrational.exp_ir.retrieval', ('peaks_cm1', 'wavenumbers')),
                    ('nmr.hsqc.retrieval', ('hsqc_peaks',)),
                ):
                    if any(peak_inputs.get(key) for key in keys):
                        targets.append(task)
                query = peak_inputs.get('query', {})
                if query.get('c_nmr') or query.get('h_nmr'):
                    channel = ('h' if query.get('h_nmr') else '') + ('c' if query.get('c_nmr') else '')
                    targets.append(f'nmr.retrieval.{channel}.s2m')
                if len(targets) == 1:
                    task = targets[0]
                    plan = [(task, _planned_inputs(task, peak_inputs, {}))]
                    info['plan'] = info['steps'] = plan
                    info['requested_task_names'] = [task]
                    info['unavailable'] = [] if task in self.enabled_tasks else [task]
                    return
            options = []
            requested = {task for task, fields in plan} if info['explicit_task_requested'] else set()
            for source, fields, value in prior:
                if source not in _FORWARD_RETRIEVAL or (explicit_smiles and fields.get('smiles') != explicit_smiles):
                    continue
                target, modality = _FORWARD_RETRIEVAL[source]
                if assignment:
                    if source not in ('nmr.forward.1H', 'nmr.forward.13C'):
                        continue
                    if requested.intersection(('nmr.forward.1H','nmr.forward.13C')) and source not in requested:
                        continue
                    target = 'nmr.assignment'
                else:
                    target = _retrieval_target(source, requested)
                    if not target:
                        continue
                options.append((target, modality, source, fields, value))
            if option_index is not None and len(options) > 1:
                options = options[option_index:option_index + 1]
            # A fresh, explicitly supplied spectrum takes precedence over the reference.
            supplied_peaks = any(supplied.get(key) for key in _SPECTRUM_FIELDS - {'query'}) or (
                isinstance(supplied.get('query'), dict) and any(k != 'formula' and v for k, v in supplied['query'].items()))
            if len(plan) == 1 and supplied_peaks and (plan[0][0] == 'nmr.assignment' or 'retrieval' in plan[0][0]):
                return
            assign_each = assignment and _ASSIGN_EACH.search(intent) and not supplied_peaks
            if not options or (len(options) > 1 and not assign_each):
                labels = ', '.join(f"{modality} ({fields.get('smiles') or '?'})" for _, modality, _, fields, _ in options)
                info['clarification'] = ((f'请选择要使用的谱图：{labels}。' if zh else
                                          f'Which spectrum should I use? {labels}.') if labels else missing)
                if labels:
                    info['clarification_kind'] = 'spectrum_choice'
                return
            plan = []
            for task, _, source, fields, value in options:
                if not (deferred and type(value) is int) and not isinstance(value, dict):
                    info['clarification'] = missing
                    return
                previous = (source, fields.get('smiles'), value)
                inputs = _planned_inputs(task, supplied, {})
                if assignment:
                    inputs = {**{k: fields[k] for k in ('smiles', 'solvent') if k in fields},
                              'nucleus': source.rsplit('.', 1)[1], **inputs}
                if deferred and type(value) is int:
                    if assignment:
                        info.setdefault('assignment_sources', {})[len(plan)] = value
                    else:
                        info['source_step'] = value
                else:
                    try:
                        inputs = _use_previous_spectrum(task, inputs, previous)
                        if not any(inputs.get(key) for key in _SPECTRUM_FIELDS):
                            raise ValueError('No compatible spectrum in the referenced result')
                        if assignment:
                            info['uses_previous_peaks'] = True
                    except ValueError:
                        info['clarification'] = missing
                        return
                plan.append((task, inputs))
        elif repeat and not info['explicit_task_requested']:
            if not prior or any(not fields for _, fields, _ in prior):
                info['clarification'] = missing
                return
            replacing = bool(re.search(r'换成|换为|改用|\b(?:for|with|instead)\b', intent, re.I))
            if replacing and not explicit_smiles:
                info['clarification'] = missing
                return
            plan = []
            for task, fields, _ in prior:
                overrides = dict(supplied)
                if info['solvent']:
                    overrides.setdefault('solvent', info['solvent'])
                if explicit_smiles and fields.get('smiles') != explicit_smiles:
                    if 'smiles' not in fields or any(key in fields for key in (
                            'peaks', 'peaks_ppm', 'query', 'ir', 'raman', 'signal', 'hsqc_peaks', 'source_ppm')):
                        info['clarification'] = missing
                        return
                    fields = {**fields, 'smiles': explicit_smiles}
                plan.append((task, {**fields, **_planned_inputs(task, overrides, {})}))
        elif not info['smiles'] and _MOLECULE_REFERENCE.search(intent):
            info['clarification'] = info.get('clarification') or missing
            return
        else:
            return
        info['plan'] = info['steps'] = plan
        info['chain_assign'] = False
        info['requested_task_names'] = list(dict.fromkeys(task for task, fields in plan))
        info['unavailable'] = [task for task in info['requested_task_names'] if task not in self.enabled_tasks]

    def _plan_joint_nmr(self, info, task, supplied, sources, smiles, option_index):
        query = nmr_query(supplied.get('query', supplied))
        if 'formula' in supplied and 'formula' not in query:
            query['formula'] = supplied['formula']
        needed = [name for name, channel in _NMR_FORWARD_CHANNELS.items() if not query[channel]]
        inputs = _planned_inputs(task, supplied, {})
        inputs['query'] = query
        grouped = {}
        for source, fields, value in sources:
            molecule = fields.get('smiles')
            if source in needed and molecule and (not smiles or smiles == molecule):
                grouped.setdefault(molecule, {}).setdefault(source, []).append((fields, value))
        options = {mol: rows for mol, rows in grouped.items() if all(name in rows for name in needed)}
        if option_index is not None and len(options) > 1:
            options = dict(list(options.items())[option_index:option_index + 1])
        if needed and len(options) != 1:
            if len(options) > 1:
                labels = ', '.join(options)
                info['clarification'] = (f'请选择要联合使用氢谱和碳谱的分子：{labels}。' if info['is_zh'] else
                                         f'Which molecule should supply the paired NMR spectra? {labels}.')
                info['clarification_kind'] = 'spectrum_choice'
            else:
                info['clarification'] = ('请提供同一分子的氢谱和碳谱，或补充缺少的实测峰。' if info['is_zh'] else
                                         'Provide 1H and 13C spectra for the same molecule, including any missing measured peaks.')
                info['clarification_kind'] = 'measured_peaks'
            return
        if task == 'nmr.retrieval.hc.s2m' and not inputs.get('candidates'):
            info['clarification'] = ('请提供要排序的候选分子 SMILES 列表，例如 ["CCO","COC"]。' if info['is_zh'] else
                                     'Provide the candidate SMILES to rank, for example ["CCO","COC"].')
            info['clarification_kind'] = 'nmr_candidates'
            return
        if task == 'nmr.generation.hc' and not query.get('formula'):
            info['clarification'] = ('请提供用于结构生成的分子式，例如 C2H6O。' if info['is_zh'] else
                                     'Provide the molecular formula for structure generation, for example C2H6O.')
            info['clarification_kind'] = 'nmr_formula'
            return
        if not needed and info['steps'] and info['steps'][0][0] == task:
            return
        indices = []
        if needed:
            molecule, rows = next(iter(options.items()))
            for source in needed:
                if len(rows[source]) != 1:
                    info['clarification'] = (f'有多张 {source.rsplit(".",1)[1]} 谱，请指定这组峰值。' if info['is_zh'] else
                                             f'Multiple {source.rsplit(".",1)[1]} spectra match. Specify the peak list to use.')
                    info['clarification_kind'] = 'measured_peaks'
                    return
                _, value = rows[source][0]
                if isinstance(value, int):
                    indices.append(value)
                else:
                    try:
                        if not isinstance(value, dict):
                            raise ValueError
                        inputs = _use_previous_spectrum(task, inputs, (source, molecule, value))
                    except ValueError:
                        info['clarification'] = ('请补充缺失的核磁谱峰。' if info['is_zh'] else 'Please supply the missing NMR peaks.')
                        info['clarification_kind'] = 'measured_peaks'
                        return
        if indices:
            info['source_step'] = tuple(indices)
        info['steps'] = info['plan'] = [(task, inputs)]
        info['requested_task_names'] = [task]
        info['unavailable'] = [] if task in self.enabled_tasks else [task]

    def _plan_harness_clause(self, text, embedded, smiles, mol_label, unresolved, has_llm):
        lower = text.lower()
        is_zh = any('\u4e00' <= ch <= '\u9fff' for ch in text)
        solvent = (embedded or {}).get('solvent')
        if not solvent and (solvent_match := _SOLVENT_LABEL.search(lower)):
            solvent = _SOLVENT_NAMES[solvent_match[0]]

        peaks_ppm = (embedded or {}).get('peaks_ppm')
        asks_assign_kw = '指认' in text or '归属' in text or 'assign' in lower
        assignment_groups = {}
        if asks_assign_kw:
            peaks_ppm, assignment_groups = _assignment_peaks(text, embedded, smiles)
        elif peaks_ppm is None and ('验证' in text or 'verify' in lower or 'ppm' in lower):
            cleaned_for_peaks = re.sub(r'(?i)\b(?:1h|13c|31p|19f|11b|29si|15n|2d|1d)\b', ' ', text)
            cleaned_for_peaks = re.sub(r'[A-Za-z][A-Za-z0-9()=#\[\]@+\-]{2,}', ' ', cleaned_for_peaks)
            nums = parse_peaks_list(cleaned_for_peaks)
            if isinstance(nums, list) and len(nums) >= 2:
                peaks_ppm = nums

        planned = []
        # Structure elucidation ('解谱') via NMR retrieval when candidates + peaks are supplied
        retrieval = bool(re.search(r'retriev|search|library match|\brank\b|检索|搜索|搜库|库匹配|匹配候选|候选排序|反推|解谱|鉴定结构', lower))
        generation = bool(re.search(r'generat|de[\s-]*novo|生成|从头', lower))
        reranking = bool(re.search(r're[\s-]*rank|重排|重新排序', lower))

        if smiles:
            in_type = 'molecule+spectrum' if peaks_ppm else 'molecule'
            in_summary = (
                f"{mol_label} → {smiles}" + (f" · 溶剂 {solvent}" if solvent else "") + (f" · 含 {len(peaks_ppm)} 个实测峰" if peaks_ppm else "")
                if (mol_label and mol_label != smiles) else
                f"SMILES: {smiles}" + (f" · {solvent}" if solvent else "")
            )
        elif peaks_ppm:
            in_type = 'spectrum'
            in_summary = f"检测到实测谱峰 ({len(peaks_ppm)} peaks)" if is_zh else f"Detected measured peaks ({len(peaks_ppm)})"
        elif unresolved:
            in_type = 'name_for_llm' if has_llm else 'unresolved_molecule'
            in_summary = (
                f"检测到分子名「{unresolved}」（交由大模型解析标准 SMILES）" if has_llm else f"未收录分子名「{unresolved}」（拒绝误判子结构）"
            )
        else:
            in_type = 'general_chemistry'
            in_summary = "通用化学 / 谱学概念问答" if is_zh else "General chemistry / spectroscopy question"

        recognition = {
            'step': 1,
            'key': 'input_recognition',
            'title': '输入与分子识别' if is_zh else 'Input & Molecule Recognition',
            'status': 'done',
            'input_type': in_type,
            'molecule': mol_label,
            'smiles': smiles,
            'solvent': solvent,
            'peaks_count': len(peaks_ppm) if isinstance(peaks_ppm, list) else 0,
            'summary': in_summary,
        }

        # Stage 2: Task Recognition & Planning (preserve any retrieval tasks already planned above)
        base_in = {'smiles': smiles, **({'solvent': solvent} if solvent else {})} if smiles else {}

        no_tools_requested = bool(_NO_TOOLS.search(lower) or _UPLOAD_HELP.search(lower)
                                  or (_CONDITION_WORD.search(lower) and _METHOD_QUESTION.search(lower)))
        specific_value = smiles and re.match(
            r'\s*what (?:is|are) (?:the |its )?(?:predicted |expected )?(?:dipole moment|polarizability|'
            r'hplc retention time|retention time|homo.lumo gap|(?:1h|13c)(?: nmr)? chemical shifts?)\b', lower)
        if (re.search(r'^\s*(?:why\b|what (?:is|are)\b|(?:first\s+)?explain\b|为什么|请?先?解释|什么是)', lower)
                and not specific_value and not re.search(r'\b(?:predict|calculate|retrieve|generate|assign)\b|请(?:预测|计算|检索|指认)', lower)):
            no_tools_requested = True
        if (re.search(r'区别是什么|有什么区别|有何区别|有何不同|(?:什么|哪些|怎样的)影响|有什么作用|原理是什么|'
                      r'有什么差异|有什么不同|有何影响|如何影响|分别用于|各自用于|什么是|'
                      r'^\s*how (?:is|are)\b.*\b(?:calculated|defined|measured)\b', lower)
                and not re.search(r'预测|计算|检索|归属|指认|生成|反演|估算|\b(?:predict|calculate|retrieve|generate|assign)\b', lower)):
            no_tools_requested = True
        is_open_ended = bool(re.search(r'(?:全面(?:分析|表征|预测)|所有波谱|全谱|综合(?:分析|表征)|全套|多步推理|comprehensive|all spectra|full characterization)', lower))

        wants_hsqc = 'hsqc' in lower
        wants_hsqc_ret = wants_hsqc and (retrieval or '匹配' in lower)
        wants_hmbc = 'hmbc' in lower
        wants_cosy = bool(re.search(r'(?<![a-z])cosy(?![a-z])', lower))
        wants_jcoupling = bool(re.search(r'(?:j[\s\-_]*coupl|偶合常数|耦合常数|3j[\s_]*hh|j\s*耦合|j\s*偶合)', lower))
        wants_assign = asks_assign_kw and bool(peaks_ppm)
        wants_verify = ('rsi' in lower or '闭环' in text or '验证' in text or 'verify' in lower) and bool(peaks_ppm)
        nuclei = {'1H' if label['proton'] else '13C' for label in _HC_LABEL.finditer(text)}
        wants_1h = ('1H' in assignment_groups or '1H' in nuclei or
                    (not nuclei and ('积分' in text or 'integral' in lower)))
        wants_13c = '13C' in assignment_groups or '13C' in nuclei
        needs_peak_labels = wants_assign and wants_1h and wants_13c and (
            len(assignment_groups) != 2 or sum(map(len, assignment_groups.values())) != len(peaks_ppm))
        wants_31p = bool(re.search(r'(?:31p|³¹p|磷谱|磷峰|(?<![a-z0-9])p\s*(?:谱|峰))', lower))
        wants_19f = bool(re.search(r'(?:19f|¹⁹f|氟谱|氟峰|(?<![a-z0-9])f\s*(?:谱|峰))', lower))
        wants_11b = bool(re.search(r'(?:11b|¹¹b|硼谱)', lower))
        wants_29si = bool(re.search(r'(?:29si|²⁹si|硅谱)', lower))
        wants_15n = bool(re.search(r'(?:15n|¹⁵n|氮谱)', lower))
        wants_195pt = bool(re.search(r'(?:195pt|¹⁹⁵pt|铂谱)', lower))
        wants_119sn = bool(re.search(r'(?:119sn|¹¹⁹sn|锡谱)', lower))
        wants_77se = bool(re.search(r'(?:77se|⁷⁷se|硒谱)', lower))
        wants_17o = bool(re.search(r'(?:17o|¹⁷o|氧谱)', lower))
        wants_solvent_tr = bool(re.search(r'(?:跨溶剂|溶剂迁移|溶剂转移|solvent[\s\-_]*transfer)', lower)
                                or (re.search(r'\btransfer\b', lower) and 'ppm' in lower and _SOLVENT_LABEL.search(lower)))
        wants_noe_t1 = bool(re.search(r'(?:t1\s*弛豫|noe|纵弛豫|弛豫前向|relaxation\s*forward)', lower))
        wants_gap = bool(_GAP_REQUEST.search(lower))
        wants_nist_cal = bool(re.search(r'(?:nist|实验红外校准|实验\s*ir\s*校准|dft\s*→\s*实验|dft.*实验.*ir|calibrate.*ir|experimental\s*ir\s*calibrat)', lower))
        wants_exp_ir = (bool(re.search(r'(?:(?:实验|实测)红外|(?:实验|实测)\s*ir|exp(?:erimental)?[\s\-_]*ir)', lower)) or
                        (retrieval and 'peaks_cm1' in embedded and not re.search(r'拉曼|raman', lower))) and not wants_nist_cal
        wants_exp_raman = bool(re.search(r'(?:实验拉曼|实验\s*raman|exp(?:erimental)?[\s\-_]*raman)', lower))
        wants_ir_kw = bool(re.search(r'(?:红外|(?<![a-z])ir(?![a-z]))', lower))
        wants_raman_kw = bool(re.search(r'(?:拉曼|raman)', lower))
        explicit_theory = bool(re.search(r'(?:理论|计算的|theoretical|simulated)\s*(?:红外|拉曼|振动|ir\b|raman|vibrational)', lower))
        wants_vib = (not wants_gap and not wants_nist_cal and (explicit_theory or not (wants_exp_ir or wants_exp_raman))
                     and bool(re.search(r'(?:红外|拉曼|振动光谱|(?<![a-z])ir(?![a-z])|raman|vibrational)', lower)))
        wants_eims = bool(re.search(r'(?:ei[\s\-_]*ms|gc[\s\-_]*ms|电子轰击)', lower))
        wants_eims_ret = wants_eims and retrieval
        wants_magma = bool(re.search(r'(?:magma|碎片子结构|子结构注释|碎片树)', lower))
        wants_ms_fp = bool(re.search(r'(?:质谱指纹|分子指纹|ms.*fingerprint|fingerprint.*ms)', lower))
        wants_mech = 'mechfrag' in lower
        named_search = [t for t in sorted(ms_tools.SEARCH) if t.split('.')[-1] in lower
                        and (retrieval or re.search(r'候选排序|rank candidates|library search', lower))]
        wants_casmi = 'casmi' in lower or ('yifan' in lower and bool(re.search(r'de.?novo|生成', lower)))
        wants_ultrams = 'ultrams' in lower or (not named_search and not wants_eims and bool(re.search(r'质谱|ms/ms|\bms2?\b', lower)) and
                                              (retrieval or 'analog' in lower))
        wants_ms_denovo = not wants_casmi and generation and bool(re.search(r'ms/ms|\bms2?\b|质谱', lower))
        wants_cross_inst = bool(re.search(r'(?:跨仪器|qtof.*orbitrap|orbitrap.*qtof|cross[\s\-_]*instrument)', lower))
        wants_ms_specific = any([named_search, wants_casmi, wants_eims, wants_magma, wants_ms_fp, wants_ultrams, wants_ms_denovo, wants_cross_inst])
        wants_ms = wants_mech or not wants_ms_specific and bool(re.search(r'二级质谱|串级质谱|碎裂谱|碎片离子|ms/ms|ms2|tandem\s*ms|glacier|iceberg|质谱|\bms\b', lower))
        if wants_eims and not (retrieval or wants_magma or wants_ms_fp or wants_ultrams or wants_ms_denovo or wants_cross_inst):
            wants_ms = bool(re.search(r'二级质谱|串级质谱|ms/ms|ms2\b|tandem\s*ms|glacier|iceberg', lower))
        wants_formula = bool(re.search(r'(?:分子式.*推|精确质量|exact\s*mass|formula\s*(?:from|predict))', lower))
        wants_elucidate_multi = bool(re.search(r'(?:多谱联合|联合解谱|multispectral.*elucidat)', lower))
        wants_dipole = bool(re.search(r'(?:偶极矩|dipole)', lower))
        wants_polar = bool(re.search(r'(?:极化率|polarizab)', lower))
        wants_uvvis = bool(_UV_REQUEST.search(lower)) or (
            retrieval and any(key in embedded for key in ('peaks_nm', 'peaks_ev', 'lambda_max_nm')))
        wants_hplc = bool(re.search(r'(?:hplc|保留时间|retention\s*time)', lower))
        wants_denoise = bool(re.search(r'(?:去噪|基线校正|signalnet|denois)', lower))
        inversion = bool(re.search(r'反演|\binver(?:sion|t)\b', lower))
        wants_inv_t1 = inversion and 't1' in lower
        wants_inv_t2 = inversion and 't2' in lower
        wants_inv_diff = inversion and bool(re.search(r'扩散|dosy|diffusion', lower))
        property_tasks = [task for wanted, task in (
            (wants_dipole, 'vibrational.dipole'), (wants_polar, 'vibrational.polarizability'),
            (wants_uvvis, 'uvvis.forward'), (wants_hplc, 'chromatography.hplc_rt'),
            (wants_noe_t1 and not wants_inv_t1, 'nmr.relaxation.noe_t1_forward'),
        ) if wanted]

        specialized = None
        if wants_uvvis and retrieval:
            specialized = 'uvvis.retrieval'
        elif wants_exp_ir and retrieval:
            specialized = 'vibrational.exp_ir.retrieval'
        elif wants_hsqc_ret:
            specialized = 'nmr.hsqc.retrieval'
        elif wants_eims_ret:
            specialized = 'ms.eims.retrieval'
        elif wants_solvent_tr:
            specialized = 'nmr.solvent_transfer'
        elif (wants_ir_kw or wants_raman_kw) and (retrieval or generation or reranking):
            hc = wants_1h or wants_13c or '四模态' in text
            if reranking:
                specialized = 'spectroscopy.reranking' + ('.hc' if hc else '')
            elif generation:
                specialized = 'vibrational.generation' + ('.hc' if hc else '')
            else:
                suffix = '.hc' if hc else '' if wants_ir_kw and wants_raman_kw else '.ir' if wants_ir_kw else '.raman'
                specialized = 'vibrational.retrieval' + suffix
        elif (generation or retrieval) and not (wants_elucidate_multi or wants_ms_specific):
            query = embedded.get('query') or embedded
            if isinstance(query, dict):
                proton = wants_1h or any(query.get(key) for key in _NMR_QUERY_ALIASES['h_nmr'])
                carbon = wants_13c or any(query.get(key) for key in _NMR_QUERY_ALIASES['c_nmr'])
                channel = ('h' if proton else '') + ('c' if carbon else '')
                if channel:
                    reverse = re.search(r'retriev\w*\s+(?:1h|13c|¹h|¹³c).*?spectr|reference spectra|molecule.to.spectr|'
                                        r'(?:按|用|根据)(?:分子)?结构\s*(?:检索|搜索).*谱|结构检索谱|(?:检索|搜索).*参考谱', lower)
                    specialized = (f'nmr.generation.{channel}' if generation else
                                   f'nmr.retrieval.{channel}.' + ('m2s' if reverse else 's2m'))

        requested_task_names = []
        unavailable = []
        explicit_task_requested = False
        if not no_tools_requested:
            if wants_verify: requested_task_names.append('nmr.verify.closed_loop')
            if wants_hsqc_ret: requested_task_names.append('nmr.hsqc.retrieval')
            elif wants_hsqc: requested_task_names.append('nmr.hsqc.transpeaknet')
            if wants_hmbc: requested_task_names.append('nmr.hmbc.forward')
            if wants_cosy: requested_task_names.append('nmr.cosy.forward')
            if wants_jcoupling: requested_task_names.append('nmr.forward.jcoupling')
            if wants_assign: requested_task_names.append('nmr.assignment')
            else:
                if wants_1h: requested_task_names.append('nmr.forward.1H')
                if wants_13c: requested_task_names.append('nmr.forward.13C')
            if wants_31p: requested_task_names.append('nmr.forward.31P')
            if wants_19f: requested_task_names.append('nmr.forward.19F')
            if wants_11b: requested_task_names.append('nmr.forward.11B')
            if wants_29si: requested_task_names.append('nmr.forward.29Si')
            if wants_15n: requested_task_names.append('nmr.forward.15N')
            if wants_195pt: requested_task_names.append('nmr.forward.195Pt')
            if wants_119sn: requested_task_names.append('nmr.forward.119Sn')
            if wants_77se: requested_task_names.append('nmr.forward.77Se')
            if wants_17o: requested_task_names.append('nmr.forward.17O')
            if wants_solvent_tr: requested_task_names.append('nmr.solvent_transfer')
            if wants_vib: requested_task_names.append('vibrational.forward')
            if wants_nist_cal: requested_task_names.append('vibrational.ir.nist_calibrate')
            if wants_exp_ir: requested_task_names.append('vibrational.exp_ir.forward')
            if wants_exp_raman: requested_task_names.append('vibrational.exp_raman.forward')
            if wants_gap:
                if wants_1h or wants_13c or 'nmr' in lower or '核磁' in text or '四模态' in text:
                    requested_task_names.append('vibrational.gap.ir_raman_hc')
                elif wants_ir_kw and wants_raman_kw:
                    requested_task_names.append('vibrational.gap.ir_raman')
                elif wants_raman_kw and not wants_ir_kw:
                    requested_task_names.append('vibrational.gap.raman')
                elif wants_ir_kw and not wants_raman_kw:
                    requested_task_names.append('vibrational.gap.ir')
                else:
                    requested_task_names.append('vibrational.gap.ir_raman_hc')
            if wants_ms:
                if wants_mech: requested_task_names.append(ms_tools.PREDICT)
                wants_ice_r = 'iceberg' in lower and not named_search
                wants_gla_r = 'glacier' in lower and not named_search
                if wants_ice_r: requested_task_names.append('ms.forward.iceberg')
                if wants_gla_r or not (wants_ice_r or wants_mech): requested_task_names.append('ms.forward.glacier')
            if wants_eims_ret: requested_task_names.append('ms.eims.retrieval')
            elif wants_eims: requested_task_names.append('ms.eims.forward')
            if wants_magma: requested_task_names.append('ms.annotation.magma')
            if wants_ms_fp: requested_task_names.append('ms.fingerprint.predict')
            requested_task_names.extend(named_search)
            if wants_casmi: requested_task_names.append(ms_tools.GENERATE)
            if wants_ultrams: requested_task_names.append('ms.retrieval.ultrams')
            if wants_ms_denovo: requested_task_names.append('ms.generation.denovo')
            if wants_cross_inst: requested_task_names.append('ms.transfer.cross_instrument')
            if wants_formula: requested_task_names.append('multispectral.formula')
            if wants_elucidate_multi: requested_task_names.append('multispectral.elucidate')
            if wants_denoise: requested_task_names.append('signal.denoise_peakpick')
            if wants_inv_t1: requested_task_names.append('nmr.inversion.t1')
            if wants_inv_t2: requested_task_names.append('nmr.inversion.t2')
            if wants_inv_diff: requested_task_names.append('nmr.inversion.diffusion')
            requested_task_names.extend(property_tasks)
            explicit_task_requested = bool(requested_task_names)
            unavailable = [t for t in dict.fromkeys(requested_task_names) if t not in self.enabled_tasks]
            requested_task_names = [t for t in dict.fromkeys(requested_task_names) if t in self.enabled_tasks]

        wants_any_spec = (not no_tools_requested) and (bool(requested_task_names) or any([asks_assign_kw, 'nmr' in lower, '核磁' in text, '峰位' in text, '谱峰' in text, '预测' in text, 'predict' in lower]))

        if smiles and not no_tools_requested:
            if wants_verify:
                planned.append(('nmr.verify.closed_loop', {**base_in, 'target_1h': peaks_ppm}))
            if wants_hsqc and not wants_hsqc_ret:
                h_in = {'smiles': smiles, 'solvent': solvent or 'CDCl3'}
                if (embedded or {}).get('hsqc_peaks'):
                    h_in['hsqc_peaks'] = embedded['hsqc_peaks']
                planned.append(('nmr.hsqc.transpeaknet', h_in))
            if wants_hmbc and 'nmr.hmbc.forward' in self.enabled_tasks:
                planned.append(('nmr.hmbc.forward', {'smiles': smiles}))
            if wants_cosy and 'nmr.cosy.forward' in self.enabled_tasks:
                planned.append(('nmr.cosy.forward', {'smiles': smiles}))
            if wants_jcoupling and 'nmr.forward.jcoupling' in self.enabled_tasks:
                planned.append(('nmr.forward.jcoupling', {'smiles': smiles}))
            if wants_assign:
                # Case B: User supplied experimental peaks -> direct nmr.assignment ONLY (no redundant forward)
                if wants_1h and wants_13c:
                    if not needs_peak_labels:
                        for nucleus, values in assignment_groups.items():
                            planned.append(('nmr.assignment', {**base_in, 'nucleus': nucleus, 'peaks_ppm': values}))
                elif wants_1h:
                    planned.append(('nmr.assignment', {**base_in, 'nucleus': '1H', 'peaks_ppm': peaks_ppm}))
                else:
                    nuc = (embedded or {}).get('nucleus') or '13C'
                    planned.append(('nmr.assignment', {**base_in, 'nucleus': nuc, 'peaks_ppm': peaks_ppm}))
            else:
                if wants_1h:
                    planned.append(('nmr.forward.1H', dict(base_in)))
                if wants_13c:
                    planned.append(('nmr.forward.13C', dict(base_in)))
            for flag, t_id in (
                (wants_31p, 'nmr.forward.31P'), (wants_19f, 'nmr.forward.19F'),
                (wants_11b, 'nmr.forward.11B'), (wants_29si, 'nmr.forward.29Si'),
                (wants_15n, 'nmr.forward.15N'), (wants_195pt, 'nmr.forward.195Pt'),
                (wants_119sn, 'nmr.forward.119Sn'), (wants_77se, 'nmr.forward.77Se'),
                (wants_17o, 'nmr.forward.17O'),
                (wants_exp_ir, 'vibrational.exp_ir.forward'), (wants_exp_raman, 'vibrational.exp_raman.forward'),
                (wants_nist_cal, 'vibrational.ir.nist_calibrate'),
                (wants_eims and not wants_eims_ret, 'ms.eims.forward'),
                (wants_magma, 'ms.annotation.magma'), (wants_ms_fp, 'ms.fingerprint.predict'),
                (wants_cross_inst, 'ms.transfer.cross_instrument'),
            ):
                if flag and t_id in self.enabled_tasks:
                    planned.append((t_id, dict(base_in) if t_id.startswith('nmr.forward.') and t_id not in ('nmr.forward.15N', 'nmr.forward.195Pt', 'nmr.forward.119Sn', 'nmr.forward.77Se', 'nmr.forward.17O') else {'smiles': smiles}))
            if wants_vib and 'vibrational.forward' in self.enabled_tasks:
                planned.append(('vibrational.forward', {'smiles': smiles}))
            if wants_gap:
                planned.extend((task, {'smiles': smiles}) for task in requested_task_names if task in GAP_TASKS)
            if wants_ms:
                ms_in = {'smiles': smiles}
                m_add = re.search(r'\[M[^\]]+\][+-]', text)
                if m_add:
                    ms_in['adduct'] = m_add.group(0)
                elif '负离子' in text or 'negative' in lower:
                    ms_in['adduct'] = '[M-H]-'
                if 'qtof' in lower or 'q-tof' in lower:
                    ms_in['instrument'] = 'QTOF'
                elif 'it-ft' in lower or 'cid' in lower:
                    ms_in['instrument'] = 'IT-FT'
                elif 'orbitrap' in lower or 'hcd' in lower:
                    ms_in['instrument'] = 'Orbitrap'
                m_ce = re.search(r'(?:ce\s*[=:]?\s*|碰撞能(?:量)?\s*[=:]?\s*)(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*ev\b', lower)
                if m_ce:
                    ms_in['collision_energy'] = float(m_ce.group(1) or m_ce.group(2))
                ms_in, _ = _normalize_ms_inputs(ms_in)
                if wants_mech:
                    planned.append((ms_tools.PREDICT, dict(ms_in)))
                wants_ice = 'iceberg' in lower and not named_search
                wants_gla = 'glacier' in lower and not named_search
                if wants_ice and 'ms.forward.iceberg' in self.enabled_tasks:
                    planned.append(('ms.forward.iceberg', dict(ms_in)))
                if (wants_gla or not (wants_ice or wants_mech)) and 'ms.forward.glacier' in self.enabled_tasks:
                    planned.append(('ms.forward.glacier', dict(ms_in)))
            if not planned and wants_any_spec and not explicit_task_requested:
                planned.append(('nmr.forward.1H', dict(base_in)))
                planned.append(('nmr.forward.13C', dict(base_in)))

        # Channel names identify the input to a composite task, not additional predictions.
        if not no_tools_requested and not specialized and (wants_gap or wants_elucidate_multi or wants_formula):
            if (VIB_CHANNELS.intersection(embedded) or
                    (wants_gap and (_MEASURED_GRID.search(text) or _UPLOAD_REFERENCE.search(text)))):
                implied = {'nmr.forward.1H', 'nmr.forward.13C', 'vibrational.forward',
                           'vibrational.exp_ir.forward', 'vibrational.exp_raman.forward'}
                requested_task_names = [t for t in requested_task_names if t not in implied]
                unavailable = [t for t in unavailable if t not in implied]
                planned = [(t, f) for t, f in planned if t not in implied]
        if specialized and not no_tools_requested:
            requested_task_names = [specialized] if specialized in self.enabled_tasks else []
            unavailable = [] if specialized in self.enabled_tasks else [specialized]
            planned = []
        if no_tools_requested:
            planned = []
        supplied = dict(embedded)
        if named_search or wants_casmi:
            if hit := re.search(r'top[ -]?(10|[1-9])\b', lower):
                supplied.setdefault('top_k', int(hit[1]))
            if hit := re.search(r'(?:precursor(?:_mz| m/z)?|母离子|前体离子)\s*[=:：]?\s*(\d+(?:\.\d+)?)', lower):
                supplied.setdefault('precursor_mz', float(hit[1]))
            if hit := re.search(r'\[M[^\]]+\][+-]', text):
                supplied.setdefault('adduct', hit[0])
            if hit := re.search(r'(\d+(?:\.\d+)?)\s*ev\b', lower):
                supplied.setdefault('collision_energy', float(hit[1]))
            if 'qtof' in lower or 'q-tof' in lower:
                supplied.setdefault('instrument', 'QTOF')
        if specialized == 'nmr.solvent_transfer':
            supplied = {**_transfer_fields(text, wants_1h, wants_13c), **supplied}
        if smiles:
            supplied['smiles'] = smiles
        if solvent:
            supplied.setdefault('solvent', solvent)
        if specialized and specialized.startswith(('nmr.generation.', 'nmr.retrieval.')) and not specialized.endswith('.m2s'):
            supplied['query'] = embedded.get('query') or embedded
            if 'formula' in embedded and isinstance(supplied['query'], dict):
                supplied['query'] = {'formula':embedded['formula'], **supplied['query']}
        if not needs_peak_labels:
            for task in requested_task_names:
                if not any(name == task for name, fields in planned):
                    planned.append((task, {}))
        planned = [(task, _planned_inputs(task, supplied, inputs)) for task, inputs in planned if task in self.enabled_tasks]
        if wants_uvvis and not solvent and (medium := _UV_MEDIUM.search(text)):
            for task, inputs in planned:
                if task == 'uvvis.forward':
                    inputs['solvent'] = _UV_MEDIA[medium['name'].lower()]
        if re.search(r'(?<![a-z0-9])qm9s(?![a-z0-9])', lower):
            for task, inputs in planned:
                if task in SPECTRAL_CHAIN_TASKS or task == 'vibrational.forward':
                    inputs.setdefault('reference_profile', 'qm9s')
        seen = set()
        unique_plan = []
        for item in planned:
            key = (item[0], item[1].get('nucleus') if isinstance(item[1], dict) else None)
            if key not in seen:
                seen.add(key)
                unique_plan.append(item)

        task_names = [t for t, _ in unique_plan]
        if task_names and has_llm:
            mode = 'hybrid_mcp_llm'
            plan_summary = f"规划 {len(task_names)} 项 MCP 工具 ({', '.join(task_names)}) + 端砚 AI 解读" if is_zh else f"Planned {len(task_names)} MCP tool(s) ({', '.join(task_names)}) + LLM synthesis"
        elif task_names:
            mode = 'spectroscopy_tools'
            plan_summary = f"规划执行 {', '.join(task_names)}" if is_zh else f"Planned tools: {', '.join(task_names)}"
        elif has_llm:
            mode = 'general_qa'
            plan_summary = "通用化学推理 / 由端砚 AI 动态决定是否调用 MCP 工具" if is_zh else "General chemistry reasoning (LLM decides tool calls dynamically)"
        else:
            mode = 'needs_llm_or_smiles'
            plan_summary = "需补充 SMILES 或配置端砚 / OpenAI 兼容 API 开启通用化学问答" if is_zh else "Needs SMILES or LLM API key for general chemistry Q&A"

        planning = {
            'step': 2,
            'key': 'task_planning',
            'title': '任务识别与规划' if is_zh else 'Task Recognition & Planning',
            'status': 'done',
            'mode': mode,
            'tasks': task_names,
            'summary': plan_summary,
        }

        chain_assign = bool(asks_assign_kw and not peaks_ppm and not embedded.get('hsqc_peaks'))
        return {
            'recognition': recognition, 'planning': planning,
            'text': text,
            'is_zh': is_zh,
            'smiles': smiles,
            'mol_label': mol_label,
            'unresolved': unresolved,
            'solvent': solvent,
            'peaks_ppm': peaks_ppm,
            'plan': unique_plan,
            'mode': mode,
            'asks_assign': asks_assign_kw,
            'needs_peak_labels': needs_peak_labels,
            'chain_assign': chain_assign,
            'requested_task_names': requested_task_names or task_names,
            'explicit_task_requested': explicit_task_requested or bool(specialized),
            'unavailable': unavailable,
            'no_tools_requested': no_tools_requested,
            'is_open_ended': is_open_ended,
        }

    async def _direct_harness_fallback(self, session, run_id, prompt, *, info=None, progress=None, completed=None,
                                       failed_steps=None):
        '''Execute planned multi-task MindSpec tools directly with transparent 2-step Harness stage events.'''
        if info is None:
            info = self._analyze_harness_input(run_id, prompt, has_llm=False)
        if info.get('clarification'):
            self.event(run_id, 'answer', {'content':info['clarification']})
            return {'answer':info['clarification'],'tasks':[],'model':'MindSpec Harness','transport':'Input clarification'}
        is_zh = info['is_zh']
        smiles, mol_label, unresolved = info['smiles'], info['mol_label'], info['unresolved']
        unique_plan = info['steps']
        if info.get('exclusions_only'):
            answer = '已跳过指定的计算。' if is_zh else 'Skipped the requested calculations.'
            self.event(run_id, 'answer', {'content':answer})
            return {'answer':answer,'tasks':[],'results':[],'task_outcomes':[],'model':'MindSpec Direct Harness',
                    'transport':'MCP stdio + Warm Worker'}

        if not completed and not failed_steps and unresolved and not smiles and not any(inputs for _, inputs in unique_plan):
            msg = (
                f"暂未能将「**{unresolved}**」直接解析为标准 SMILES（为避免化学误判，系统不会将其截断为子结构）。\n"
                f"- 请直接粘贴该分子的 **SMILES**（或英文 IUPAC 名称）；\n"
                f"- 或点击右上角 **「⚙ API 设置」** 填入你的端砚 TokenPlan / OpenAI 兼容 API Key，启用大模型自动解析分子名并支持通用化学问答。"
                if is_zh else
                f"Could not unambiguously resolve **{unresolved}** to a SMILES. Supply its SMILES or configure an LLM key in API Settings."
            )
            self.event(run_id, 'answer', {'content': msg})
            return {'answer': msg, 'model': 'MindSpec Direct Harness', 'transport': 'MCP stdio + Warm Worker'}

        if not unique_plan:
            msg = (
                '当前处于 **MindSpec 谱学工具直连模式**。\n'
                '- 谱学预测可直接输入分子名/SMILES 与谱种，例如：`预测苯甲酸的 C 谱和 H 谱`、`预测对苯二甲酸的 13C`、`预测布洛芬的 1H 氢谱和积分`；\n'
                '- 如需进行 **通用化学问答、机理解释、复杂名称自动解析与完整实时思考流**，请点击右上角 **「⚙ API 设置」** 填入你的端砚 TokenPlan / OpenAI 兼容 API Key。'
                if is_zh else
                'Running in MindSpec Direct Tool mode (no LLM key configured). Ask for a molecule spectrum (e.g. "Predict 1H and 13C NMR of benzoic acid"), or configure a TokenPlan or OpenAI-compatible key in API Settings for general chemistry Q&A.'
            )
            self.event(run_id, 'answer', {'content': msg})
            return {'answer': msg, 'model': 'MindSpec Direct Harness', 'transport': 'MCP stdio + Warm Worker'}

        all_lines = []
        if progress is None:
            progress = _AgentProgress()
        if completed is None:
            completed = {}
        all_results = progress.results
        outcomes = progress.outcomes
        progress.conditions = info['guarded_steps']
        previous = None
        step_results = {}
        for index, (task, t_inputs) in enumerate(unique_plan):
            if failed_steps and index in failed_steps:
                failure = failed_steps[index]
                outcomes.append(failure)
                all_lines.append(f"`{task}` · {failure['error']}")
                previous = None
                continue
            step_smiles = t_inputs.get('smiles')
            header_mol = (f"{mol_label} (`{step_smiles}`)" if step_smiles and step_smiles == smiles and mol_label != smiles and mol_label
                          else f"`{step_smiles}`" if step_smiles else ('输入谱图' if is_zh else 'Input spectrum'))
            try:
                guard = info['guarded_steps'].get(index)
                if guard:
                    source_index, field, unit, comparison, threshold = guard
                    source = step_results.get(source_index)
                    observed = source[2].get(field) if source else None
                    if type(observed) not in (int, float) or not math.isfinite(observed):
                        raise ValueError(f'Step {source_index + 1} has no usable value for {field}')
                    if not _COMPARE_OP[comparison](observed, threshold):
                        detail = f'{observed:g} {unit} {comparison} {threshold:g} {unit}'
                        reason = f'条件未满足（{detail}）' if is_zh else f'Condition was false ({detail})'
                        outcomes.append({'task':task,'status':'skipped','inputs':t_inputs,'reason':reason})
                        all_lines.append(f'`{task}` · {reason}')
                        previous = None
                        continue
                if task not in self.enabled_tasks:
                    raise ValueError('The requested model is unavailable')
                if index in completed:
                    t_inputs, val = completed[index]
                    step_smiles = t_inputs.get('smiles')
                else:
                    t_inputs = _route_spectrum_inputs(task, t_inputs, previous, info['source_steps'].get(index), step_results)
                    result = await self.tool(session, run_id, {'task': task, 'inputs': public_inputs(t_inputs, task)})
                    val = _prediction_value(result)
            except asyncio.CancelledError:
                # A provider may have completed independent steps out of order before handing off.
                progress.pending = []
                for number in range(index, len(unique_plan)):
                    name, fields = unique_plan[number]
                    if number in completed:
                        fields, value = completed[number]
                        outcomes.append({'task': name, 'status': 'completed', 'inputs': fields})
                        all_results.append(value)
                    else:
                        if failed_steps and number in failed_steps:
                            outcomes.append(failed_steps[number])
                        else:
                            progress.pending.append((name, t_inputs if number == index else fields))
                raise
            except Exception as err:
                previous = None
                err_msg = str(err) or type(err).__name__
                outcomes.append({'task': task, 'status': 'failed', 'error': err_msg, 'inputs': t_inputs})
                if not isinstance(err, _ReportedToolError):
                    self.event(run_id, 'tool_error', {'name': task, 'error': err_msg})
                all_lines.append(
                    f"**{header_mol} · `{task}` 未能生成信号**：{err_msg}"
                    if is_zh else
                    f"**{header_mol} · `{task}` unavailable**: {err_msg}"
                )
                all_lines.append("")
                continue
            previous = (task, step_smiles, val)
            step_results[index] = previous
            outcomes.append({'task': task, 'status': 'completed', 'inputs': t_inputs})
            all_results.append(val)
            try:
                all_lines.extend(_prediction_summary(task, val, header_mol, is_zh, prompt))
            except (KeyError, IndexError, TypeError, AttributeError, ValueError, OverflowError):
                # A missing presentation field must not discard this result or later steps.
                all_lines.append(f"`{task}` 的摘要生成失败，请查看下方原始结果。" if is_zh else
                                 f"Could not summarize `{task}`. See the raw result below.")
            all_lines.append("")

        answer_text = '\n'.join(all_lines).strip()
        self.event(run_id, 'answer', {'content': answer_text})
        return {
            'answer': answer_text,
            'result': all_results[0] if all_results else None,
            'results': all_results,
            'tasks': [row['task'] for row in outcomes if row['status'] == 'completed'],
            'task_outcomes': outcomes,
            **({'step_conditions':info['guarded_steps']} if info['guarded_steps'] else {}),
            'task': next((row['task'] for row in outcomes if row['status'] == 'completed'), None),
            'model': 'MindSpec Direct Harness',
            'transport': 'MCP stdio + Warm Worker',
        }

    async def agent(self, session, run_id, payload, *, timeout=600.0):
        token = _DECLINED_MODELS.set(())
        generic_ms = _GENERIC_MS.set(False)
        proton_list = _PROTON_LIST.set(False)
        progress = _AgentProgress()
        try:
            payload = self._resume_spectrum_choice(payload)
            try:
                out = await asyncio.wait_for(self._run_agent(session, run_id, payload, progress), timeout)
            except asyncio.TimeoutError:
                out = progress.timeout_result(payload['prompt'])
                self.event(run_id, 'error', {'message': out['answer']})
                self.event(run_id, 'answer', {'content': out['answer']})
            if payload.get('spectra') and (not payload.get('_upload_issue') or payload.get('_spectrum_sources')):
                sources = payload.get('_spectrum_sources', {})
                out['has_spectra'] = True
                out['_spectrum_sources'] = {k:sources.get(k, run_id) for k in payload['spectra']}
                subjects = {**payload.get('_spectrum_subjects', {}), **progress.spectrum_subjects}
                for row in out.get('task_outcomes', []):
                    if row.get('task') == 'nmr.assignment' and row.get('status') == 'completed':
                        inputs = row.get('inputs', {})
                        channel = _UPLOAD_NUCLEI.get(inputs.get('nucleus'))
                        if (channel in payload['spectra'] and inputs.get('smiles')
                                and inputs.get('peaks_ppm') == payload['spectra'][channel]['values']
                                and not _SHARED_UPLOAD.search(payload['prompt'])):
                            subjects[channel] = inputs['smiles']
                if subjects:
                    out['_spectrum_subjects'] = subjects
            if payload.get('xyz') and not payload.get('_upload_issue'):
                out.update(has_xyz=True, _xyz_source=payload.get('_xyz_source', run_id))
            return out
        finally:
            self._ephemeral_providers.pop(run_id, None)
            _DECLINED_MODELS.reset(token)
            _GENERIC_MS.reset(generic_ms)
            _PROTON_LIST.reset(proton_list)

    def _xyz_preview(self, run_id, xyz, zh):
        summary = xyz_summary(xyz)
        formula, count = summary['formula'], summary['atom_count']
        answer = (f'已读取 XYZ 构象，分子式为 {formula}，共 {count} 个原子，坐标单位为 Å。可继续说“预测红外和拉曼谱”。'
                  if zh else f'Read an XYZ conformer with formula {formula} and {count} atoms in Å. '
                  'You can now ask for predicted IR and Raman spectra.')
        self.event(run_id, 'answer', {'content':answer})
        return {'answer':answer, 'tasks':[], 'model':'MindSpec Harness', 'transport':'XYZ preview'}

    async def _run_agent(self, session, run_id, payload, progress):
        provider = self._ephemeral_providers.pop(run_id, None)
        if payload.get('_upload_issue'):
            # Retain only the pending clarification, never a stale answer or tool result.
            out = dict(payload.get('_retry_context', {}))
            out.update(answer=payload['_upload_issue'], tasks=[], model='MindSpec Harness')
            out.setdefault('transport','Input clarification')
            self.event(run_id, 'answer', {'content':out['answer']})
            return out
        effective_key = (provider or {}).get('api_key') or self.key
        effective_model = (provider or {}).get('model') or self.args.model
        spectra = payload.get('spectra')
        xyz = payload.get('xyz')
        if xyz and _normalize_text(payload['prompt']) == _normalize_text(_FILE_ONLY_PROMPT):
            return self._xyz_preview(run_id, xyz, True)
        info = self._analyze_harness_input(run_id, payload['prompt'], has_llm=bool(effective_key), spectra=spectra, xyz=xyz,
                                           spectrum_subjects=payload.get('_spectrum_subjects'),
                                           previous_run_id=payload.get('previous_run_id'), history=payload.get('history') or (),
                                           selection=payload.get('spectrum_selection'), measured_answers=payload.get('measured_answers'))
        _DECLINED_MODELS.set(info.get('declined_models', ()))
        # Respect named models and exclusions, including those in prior turns.
        ms_text = ' '.join([payload['prompt'], str(payload.get('history') or '')])
        _GENERIC_MS.set(bool(
            getattr(self, 'prediction_profile', '') == 'precision'
            and not payload.get('previous_run_id') and not info.get('declined_models')
            and 'ms.forward.iceberg' in self.enabled_tasks
            and not re.search(r'glacier|iceberg|mechfrag', ms_text, re.I)
            and re.search(r'二级质谱|串级质谱|串联质谱|ms/ms|ms2|tandem\s*ms', payload['prompt'], re.I)
        ))
        _PROTON_LIST.set(bool(
            getattr(self, 'prediction_profile', '') == 'precision'
            and re.search(r'(?<![a-z0-9])NMRGym(?![a-z0-9])', payload['prompt'], re.I)
            and not re.search(r'(?:不要|不用|不按|排除|without|avoid|not|no)\s*(?:用|按|use|using)?\s*NMRGym', payload['prompt'], re.I)
        ))
        progress.spectrum_subjects = info.get('_spectrum_subjects', {})
        if info.get('clarification'):
            answer = info['clarification']
            self.event(run_id, 'answer', {'content': answer})
            out = {'answer': answer, 'tasks': [], 'model': 'MindSpec Harness', 'transport': 'Input clarification'}
            if info['clarification_kind']:
                out.update(clarification_kind=info['clarification_kind'], source_run_id=payload.get('previous_run_id'),
                           selection_prompt=payload['prompt'], spectrum_selection=payload.get('spectrum_selection') or {})
                if info['clarification_kind'] in _CLAUSE_INPUT_CLARIFICATIONS:
                    out['measured_clause'] = info['measured_clause']
                if info.get('missing_spectra'):
                    out['missing_spectra'] = info['missing_spectra']
                    if info.get('_joint_spectra'):
                        out['_joint_spectra'] = True
                    if info.get('_missing_subject'):
                        out['_missing_subject'] = info['_missing_subject']
                    if info.get('needs_assignment_smiles'):
                        out['needs_assignment_smiles'] = True
                if payload.get('measured_answers'):
                    out['measured_answers'] = payload['measured_answers']
            return out
        if xyz and not info['steps'] and not info.get('exclusions_only') and (
                not effective_key or re.search(r'分子式|多少.*原子|原子数|formula|how many atoms|atom count', payload['prompt'], re.I)):
            return self._xyz_preview(run_id, xyz, info['is_zh'])
        if (spectra and not info['steps'] and not info.get('exclusions_only')
                and (not effective_key or _supplement_prompt(payload['prompt']) or info.get('upload_caption'))):
            answer = _upload_preview(spectra, info['is_zh'])
            self.event(run_id, 'answer', {'content':answer})
            return {'answer':answer, 'tasks':[], 'model':'MindSpec Harness', 'transport':'Spectrum preview'}
        if (not effective_key or info['guarded_steps'] or info.get('exclusions_only')
                or (info['unavailable'] and not info['plan'])):
            return await self._direct_harness_fallback(session, run_id, payload['prompt'], info=info, progress=progress)
        progress.pending = list(info['steps'])
        base_url = (provider or {}).get('base_url') or getattr(self.args, 'base_url', '')
        label = '端砚 TokenPlan' if _is_tokenplan(base_url) else 'OpenAI-compatible API'
        self.event(run_id, 'status', {'stage': 'connecting', 'label': f'Connecting {label} & MindSpec MCP tools'})
        listing = await session.list_tools()
        definitions = []
        for tool in listing.tools:
            schema = copy.deepcopy(tool.input_schema)
            schema.get('properties', {}).pop('model_settings', None)
            schema['required'] = [name for name in schema.get('required', []) if name != 'model_settings']
            if 'task' in schema.get('properties', {}):
                schema['properties']['task']['enum'] = sorted(TASKS & self.enabled_tasks)
            definitions.append({'type': 'function', 'function': {'name': tool.name,
                'description': tool.description, 'parameters': schema}})
        self.event(run_id, 'discovery', {'transport': 'MCP stdio', 'tools': [row['function']['name'] for row in definitions]})
        if self._cached_catalog is None:
            self._cached_catalog = await self.call(session, run_id, 'spectra_tasks', {})

        assignments = [fields for task, fields in info['steps'] if task == 'nmr.assignment']
        ready_assignments = [fields for fields in assignments if fields.get('peaks_ppm')]
        pre_hint = {
            'recognized_molecule': info['mol_label'],
            'recognized_smiles': info['smiles'],
            'recognized_solvent': info['solvent'],
            'detected_peaks_ppm': (ready_assignments[0]['peaks_ppm'] if len(ready_assignments) == 1
                                   else info['peaks_ppm']),
            'suggested_tasks': [t for t, _ in info['plan']],
            'suggested_calls': [
                {'task': t, 'inputs': _model_inputs(inp, spectra), **({'peak_source': 'previous_prediction'}
                  if index in info['previous_assignment_indices'] else {})}
                for index, (t, inp) in enumerate(info['steps'])],
            'assignment_workflow': (
                'predict_then_assign' if info.get('chain_assign')
                else ('direct_assignment_only' if ready_assignments and len(ready_assignments) == len(info['steps'])
                      else 'standard')
            ),
            'chain_assignment_after_forward': bool(info.get('chain_assign')),
            'mode': info['mode'],
        }
        if xyz:
            pre_hint['uploaded_xyz'] = xyz_summary(xyz)
        if spectra:
            pre_hint['uploaded_spectra'] = _upload_summary(spectra)
            pre_hint.pop('detected_peaks_ppm', None)
        multi_subject = len({f['smiles'] for _, f in info['steps'] if isinstance(f.get('smiles'), str)}) > 1
        multi_solvent = len({f['solvent'] for _, f in info['steps'] if isinstance(f.get('solvent'), str)}) > 1
        if multi_subject:
            pre_hint.pop('recognized_molecule', None)
            pre_hint.pop('recognized_smiles', None)
        if multi_solvent:
            pre_hint.pop('recognized_solvent', None)
        for i, source in info['source_steps'].items():
            if info['steps'][i][0] == 'nmr.assignment' and type(source) is int:
                pre_hint['suggested_calls'][i]['peak_source'] = f'prediction in step {source + 1}'
        expected_tasks = set(info.get('requested_task_names') or [])
        if info.get('chain_assign'):
            expected_tasks.add('nmr.assignment')
        pre_hint['strict_scope_tasks'] = sorted(expected_tasks) if (expected_tasks and not info.get('is_open_ended')) else []
        scope_directive = (
            f" STRICT SCOPE: Call ONLY these requested task(s): {json.dumps(sorted(expected_tasks))}. "
            "Do NOT call any unrequested extra tasks (such as nmr.forward.13C, nmr.assignment, nmr.hsqc.transpeaknet, nmr.forward.jcoupling, or ms.annotation.magma unless listed)."
            if (expected_tasks and not info.get('is_open_ended')) else ""
        )
        if xyz:
            scope_directive += (' Use the uploaded XYZ conformer. It is bound server-side. Call spectra_predict '
                                'with the suggested task and inputs {}. Do not supply SMILES, coordinates or peaks. '
                                'You have only the XYZ summary and tool results. Do not infer unreported geometry.')
        if multi_subject or multi_solvent:
            scope_directive += (' Follow suggested_calls in order, including repeated tasks. Use the molecule '
                                'and solvent from each individual call. Label each result with its own inputs.')
        if spectra:
            scope_directive += (' Uploaded spectra are bound server-side to the planned calls. Use the suggested calls '
                                'without repeating arrays. Never invent peaks. Respect the indicated data source, '
                                'and distinguish theoretical spectra from measurements. Previews may be incomplete.')
        messages = [
            {'role': 'system', 'content': SYSTEM},
            {'role': 'system', 'content': 'Pre-Harness analysis: follow assignment_workflow strictly — if direct_assignment_only, call ONLY nmr.assignment (do NOT call nmr.forward.*); if predict_then_assign, call nmr.forward.* FIRST then pass predicted peaks into nmr.assignment.' + scope_directive + ' ' + json.dumps(pre_hint, ensure_ascii=False)},
            {'role': 'system', 'content': 'Currently available MCP tasks: ' + json.dumps(self._cached_catalog, ensure_ascii=False)},
        ]
        if expected_tasks:
            if 'vibrational.forward' in expected_tasks:
                messages.append({'role':'system', 'content':(
                    'For predicted IR or Raman, include the strongest local peak for each requested channel '
                    'using the exact cm-1 values in predicted_local_maxima_by_intensity. '
                    'Never supply literature frequencies or claim an assignment without tool evidence.')})
            guidance = (
                '除非用户另指定语言或格式，请全程用中文回答。按用户要求逐项简述每个工具的结果、数值和单位。'
                '区分预测值与实测值，保留必要的科学符号。不要直接粘贴工具 JSON。'
                if info['is_zh'] else
                'Unless another language or format was requested, answer in English. Summarize every requested '
                'result with its units, distinguish predictions from measurements, and avoid copying tool JSON.'
            )
            messages.append({'role': 'system', 'content': guidance})
        for turn in payload.get('history') or []:
            messages.append({'role': turn['role'], 'content': turn['content']})
        messages.append({'role': 'user', 'content': payload['prompt']})

        fallback_smiles = info['smiles']

        usage = []
        served_models = []
        all_tool_results = progress.results
        all_reasoning = []
        last_err_sig = None
        same_err_streak = 0
        err_msg = ''
        seen_ok_calls = {}
        dup_call_streak = 0
        pending = [item for item in info['steps'] if item[0] in self.enabled_tasks] if not info['is_open_ended'] else []
        pending_indices = [i for i,item in enumerate(info['steps']) if item[0] in self.enabled_tasks] if pending else []
        step_results = {}
        previous = None
        progress.pending = pending

        def remind_pending():
            calls = [{'task':name, 'inputs':_model_inputs(fields, spectra)} for name, fields in pending]
            messages.append({'role':'system', 'content':
                'Use spectra_predict with one task per call. Next arguments: ' +
                json.dumps(calls[0], ensure_ascii=False) +
                ('. Then call in order: ' + json.dumps(calls[1:], ensure_ascii=False) if len(calls) > 1 else '') +
                '. Report a missing input if necessary.'})

        outcomes = progress.outcomes
        completed_steps = {}
        failed_steps = {}
        failed_calls = {}
        unplanned_failures = {}
        reminded = False
        check_vibration = expected_tasks == {'vibrational.forward'} and not info['is_open_ended']

        def render_shift_results():
            if (all_tool_results and len(outcomes) == len(all_tool_results) and not info['is_open_ended']
                    and all(isinstance(v, dict) and (v.get('multi_requested') or v.get('hc_requested')
                            or (v.get('task') == 'nmr.hsqc.transpeaknet' and v.get('prediction_profile') == 'hc2'
                                and v.get('hsqc_predicted'))) for v in all_tool_results)):
                return True
            # Never infer symmetry, solvent or a compound name from 29Si shifts.
            if (len(outcomes) == len(all_tool_results) == 1 and not info['is_open_ended']
                    and outcomes[0].get('task') == 'nmr.forward.29Si'
                    and isinstance(all_tool_results[0], dict) and all_tool_results[0].get('records')
                    and all_tool_results[0]['records'][0].get('environments')):
                return True
            # Unassigned lists have no atom labels. The spectral tool alone is
            # authoritative for shifts, integrals, and splitting estimates.
            if getattr(self, 'prediction_profile', '') != 'precision' or not all_tool_results:
                return False
            if any(isinstance(v, dict) and v.get('nmrgym') for v in all_tool_results):
                return True
            return (len(outcomes) == 1 and outcomes[0].get('task') == 'nmr.forward.1H'
                    and isinstance(all_tool_results[0], dict) and all_tool_results[0].get('records')
                    and not info['is_open_ended'])

        def unmatched_assignment():
            return any(row['task'] == 'nmr.assignment' and isinstance(value, dict) and value.get('unmatched_ppm')
                       for row,value in zip(outcomes,all_tool_results))

        cancelled = threading.Event()

        async def request_message(tools, step, tool_choice=None, *, conversation=None):
            try:
                answer = await asyncio.to_thread(self.completion_stream, run_id, conversation or messages, tools,
                                                 provider, step, tool_choice, cancelled=cancelled,
                                                 **({'defer_display':True} if check_vibration or unmatched_assignment() or render_shift_results()
                                                    or (spectra and all_tool_results) else {}))
                message = _completion_message(answer)
            except _CompletionLength:
                raise
            except Exception as exc:
                detail = (str(exc) or type(exc).__name__).replace(effective_key, '[redacted]')
                raise _ProviderError(detail[:400]) from None
            usage.append(answer.get('usage', {}))
            served_models.append(answer.get('served_model') or effective_model)
            return message, served_models[-1]

        async def final_answer(step):
            message, model = await request_message([], step)
            text = re.sub(r'^\s*<answer>\s*|\s*</answer>\s*$', '', message.get('content') or '', flags=re.IGNORECASE).strip()
            if message.get('tool_calls') or not text:
                raise _ProviderError('The model did not return a final answer')
            return text, model

        def summary_conversation():
            compact_ms = (getattr(self, 'prediction_profile', '') == 'precision'
                          and any(str(v.get('task','')).startswith('ms.forward.') for v in outcomes)
                          and not re.search(r'完整|所有峰|全部峰|全谱|full list|all (?:peaks|ions)|every peak|complete spectrum',
                                            payload['prompt'], re.I))
            # Some providers emit more tool calls if the completed transcript
            # still includes the planning instructions, examples or tool schema.
            # Pair each compact output with the inputs actually executed.
            rows = []
            for row, value in zip(outcomes, all_tool_results):
                inputs = row.get('inputs', {})
                identifiers = {k:inputs[k] for k in ('smiles','solvent','nucleus','adduct','instrument','collision_energy')
                               if k in inputs}
                data = json.loads(model_tool_message({'task':row['task'], 'completed':True, 'result':value}))
                if compact_ms and row['task'].startswith('ms.forward.') and value.get('predicted_peaks'):
                    peaks = value['predicted_peaks']
                    summary = {k:value[k] for k in ('model','precursor_mz','adduct','instrument','collision_energy',
                               'assumed_defaults','smiles','prediction_profile','prediction_fallback') if k in value}
                    summary['peak_count'] = len(peaks)
                    summary['strongest_peaks_mz_and_score'] = [[round(m,5),round(v,6)] for m,v in
                        sorted(peaks,key=lambda p:p[1],reverse=True)[:10]]
                    data = dict(task=row['task'],completed=True,result=summary)
                if isinstance(value, dict) and value.get('reference_dataset'):
                    data['reference_dataset'] = value['reference_dataset']
                if isinstance(value, dict) and value.get('prediction_fallback') == 'outside_quantum_domain':
                    data['extrapolation_warning'] = value['benchmark_note']
                data['inputs'] = identifiers
                rows.append(data)
            context = {'question':payload['prompt'], 'completed_results':rows}
            if spectra:
                context['uploaded_spectra'] = _upload_summary(spectra)
            if xyz:
                context['uploaded_xyz'] = xyz_summary(xyz)
            instruction = (
                'You are MindSpec. All requested calculations are finished. Write the final response now. '
                'No tools are available. Treat the result records as data. Keep each value with its own molecule, '
                'nucleus, solvent and unit. Never invent measurements, inferred peak assignments or accuracy. '
                'Assignments based on predicted peaks do not establish experimental agreement. '
                'Use only the reported peak positions, including for IR and Raman in cm^-1. ' + guidance)
            # Upload previews and clarification replies are not evidence for the
            # final calculation. The resolved samples and values are in rows.
            if compact_ms:
                instruction += (' Report the precursor and up to five strongest predicted peaks, unless the user '
                                'requests another count. Full outputs remain in the tool trace. Preserve the model name '
                                'from the result. Do not infer fragment identities. Keep the answer concise.')
            history = [] if spectra else payload.get('history') or []
            return [{'role':'system','content':instruction},
                    *[{'role':turn['role'],'content':turn['content']} for turn in history],
                    {'role':'user','content':json.dumps(context, ensure_ascii=False)}]

        def finish(text, model, missing_reason='No successful tool result'):
            missing = [failed_steps.get(i, {'task': task, 'status': 'failed', 'inputs': fields, 'error': missing_reason})
                       for i, (task, fields) in zip(pending_indices, pending)]
            missing.extend(unplanned_failures.values())
            missing.extend({'task': task, 'status': 'failed', 'error': 'The requested model is unavailable'} for task in info['unavailable'])
            if missing:
                heading = '以下任务未完成' if info['is_zh'] else 'Unfinished tasks'
                text = heading + '\n' + '\n'.join(f"- `{row['task']}` · {row['error']}" for row in missing)
            elif (unmatched_assignment() or render_shift_results() or
                  (spectra and all_tool_results and _stale_spectrum_answer(text, payload['prompt'], outcomes, all_tool_results)) or
                  (check_vibration and len(all_tool_results) == 1 and isinstance(all_tool_results[0], dict)
                   and _needs_vibrational_table(text, all_tool_results[0]))):
                text = _summarize_completed_steps(outcomes, all_tool_results, info['is_zh'], payload['prompt'])
                all_reasoning.clear()
            elif all_tool_results and _echoed_tool_output(text, payload['prompt']):
                text = _summarize_completed_steps(outcomes, all_tool_results, info['is_zh'], payload['prompt']) or text
            self.event(run_id, 'answer', {'content': text})
            out = {'answer': text, 'reasoning': '\n\n'.join(all_reasoning), 'model': model,
                   'usage': usage, 'served_models': served_models,
                   'transport': 'MCP stdio + Warm Worker + SSE Stream',
                   'tasks': [row['task'] for row in outcomes if row['status'] == 'completed'],
                   'task_outcomes': [*outcomes, *missing]}
            if all_tool_results:
                out.update(result=all_tool_results[0], results=all_tool_results)
            return out

        try:
            step = 0
            while True:
                step += 1
                if step > 12 + 3 * len(info['steps']):
                    raise _ProviderError('已达到本次工具调用上限。' if info['is_zh'] else 'Tool call limit reached.')
                scope_satisfied = bool(expected_tasks) and not info['is_open_ended'] and not pending
                # No text completion can determine the identity of an unmatched
                # peak. Use the recorded matches directly, with every unmatched
                # shift retained, before the model can speculate about it.
                if scope_satisfied and (unmatched_assignment() or render_shift_results()) and not info['unavailable']:
                    return finish('', served_models[-1])
                # Some gateways still propose calls with tool_choice=none. Withhold
                # the tool definitions once only a textual summary remains.
                step_defs = [] if info.get('no_tools_requested') or scope_satisfied else definitions
                self.event(run_id, 'status', {'stage': 'model', 'label': f'{effective_model} is thinking & streaming…', 'step': step})
                summary_only = scope_satisfied and bool(all_tool_results) and not info['unavailable']
                ms_summary = (getattr(self, 'prediction_profile', '') == 'precision' and outcomes
                              and outcomes[0]['task'].startswith('ms.forward.'))
                conversation = summary_conversation() if summary_only and (len(outcomes) > 1 or ms_summary) else None
                truncated = False
                try:
                    message, served_m = await request_message(step_defs, step, conversation=conversation)
                except _CompletionLength:
                    if not summary_only:
                        raise
                    truncated = True
                if summary_only and (truncated or message.get('tool_calls')):
                    # Do not dispatch a malformed or redundant call after the last planned result.
                    self.event(run_id, 'status', {'stage':'summary_retry', 'label':'Preparing the final response'})
                    instruction = ('The prior response hit the output limit. Give one short line per result '
                                   'with its molecule, main value and unit. Do not call tools.' if truncated else
                                   'Give only the final text answer. Do not request any tools.')
                    retry = [*(conversation or summary_conversation()),
                             {'role':'user','content':instruction}]
                    message, served_m = await request_message([], step + 1, conversation=retry)
                    if message.get('tool_calls') or not (message.get('content') or '').strip():
                        raise _ProviderError('The model did not return a final answer')
                rc = (message.get('reasoning_content') or '').strip()
                if rc:
                    all_reasoning.append(rc)
                calls = message.get('tool_calls') or []
                public = {'role': 'assistant', 'content': message.get('content') or ''}
                if calls:
                    public['tool_calls'] = calls
                    if rc:
                        public['reasoning_content'] = rc
                messages.append(public)
                if not calls:
                    if pending and not reminded and any(fields or i in info['source_steps']
                                                        for i, (_, fields) in zip(pending_indices, pending)):
                        reminded = True
                        remind_pending()
                        continue
                    if pending:
                        # A premature final message can follow a successful first step.
                        # Use the same plan-preserving recovery as a dropped stream,
                        # without guessing an unresolved molecule or retrying a failed tool.
                        untried = [(i, fields) for i, (_, fields) in zip(pending_indices, pending)
                                   if i not in failed_steps]
                        if (reminded and untried and not info.get('unresolved')
                                and all(task != 'nmr.verify.closed_loop' for task, _ in info['steps'])
                                and all(any(fields.get(k) for k in _PLAN_DATA_FIELDS)
                                        or i in info['source_steps'] for i, fields in untried)):
                            raise _ProviderError('The model stopped before running all requested tools')
                        return finish('', served_m)
                    text = re.sub(r'^\s*<answer>\s*|\s*</answer>\s*$', '', public['content'], flags=re.IGNORECASE).strip()
                    if not text:
                        messages.append({'role': 'system', 'content': 'Output your clear, complete final answer directly to the user now without omitting the content field.'})
                        text, served_m = await final_answer(step + 1)
                    return finish(text, served_m)
                for part in calls:
                    name = part['function']['name']
                    arguments = {}
                    matched = None
                    matched_position = None
                    prediction_inputs = None
                    try:
                        raw_args = part['function'].get('arguments') or '{}'
                        arguments = json.loads(raw_args)
                        if not isinstance(arguments, dict):
                            raise ValueError('Tool arguments must be a JSON object')
                        if info['no_tools_requested']:
                            raise ValueError('This request calls for a text answer only')
                        is_prediction = name in ('spectra_predict', 'spectra_verify_closed_loop')
                        task_name = 'nmr.verify.closed_loop' if name == 'spectra_verify_closed_loop' else arguments.get('task')
                        if (is_prediction or name == 'spectra_validate') and not isinstance(task_name, str):
                            raise ValueError('Specify a task name')
                        if name == 'spectra_tasks':
                            arguments = {}
                        call_sig = (name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))
                        grid_task = isinstance(task_name, str) and (task_name in SPECTRAL_CHAIN_TASKS or task_name == 'vibrational.forward')
                        upload_validation = bool((spectra or xyz or grid_task) and name == 'spectra_validate')
                        if not xyz and isinstance(arguments.get('inputs'), dict) and 'xyz' in arguments['inputs']:
                            raise ValueError('XYZ coordinates must come from an uploaded file')
                        if (is_prediction or upload_validation) and expected_tasks and not info['is_open_ended']:
                            # Validation is read-only. A model can preflight both nuclei before
                            # executing the first prediction. Execution still follows plan order.
                            ordered = (info['ordered'] or info['chain_assign']) and not upload_validation
                            options = pending[:1] if ordered else pending
                            inputs = arguments if name == 'spectra_verify_closed_loop' else arguments.get('inputs', {})
                            if not isinstance(inputs, dict):
                                raise ValueError('Model inputs must be an object')
                            alternatives = _ALTERNATIVE_SPECTRUM_INPUTS.get(task_name, set())
                            if grid_task:
                                # Only user inputs and verified tool outputs can provide spectral data.
                                alternatives = alternatives | VIB_CHANNELS | {'reference_profile', 'molecule'}
                            if xyz:
                                alternatives = {'xyz', 'reference_profile'}
                            if task_name in _NMR_JOINT_TASKS:
                                alternatives = {'query'}
                            if (task_name == 'nmr.assignment' and pending_indices
                                    and pending_indices[0] in info['previous_assignment_indices']):
                                # Use the stored full precision spectrum, even if the model repeated a rounded display value.
                                alternatives = {'peaks_ppm'}
                            if spectra:
                                alternatives = alternatives | _UPLOAD_CHANNELS | {'peaks_ppm', 'peaks_cm1', 'query'}
                                if task_name in ('nmr.assignment', 'multispectral.formula', 'multispectral.elucidate') or task_name.startswith(('nmr.retrieval.', 'nmr.generation.')):
                                    alternatives |= set().union(*_NMR_QUERY_ALIASES.values())
                            matched_position = next((i for i, item in enumerate(options) if item[0] == task_name and
                                                     all(key in alternatives or key not in inputs or inputs[key] == value
                                                         for key, value in item[1].items())), None)
                            matched = pending[matched_position] if matched_position is not None else None
                            if matched is None and call_sig not in seen_ok_calls:
                                next_task, next_fields = pending[0] if pending else ('all steps finished', {})
                                if next_fields.get('nucleus') in ('1H', '13C'):
                                    next_task += f" ({next_fields['nucleus']})"
                                raise ValueError('Call the requested task with its planned inputs. Next: ' + next_task)
                            if matched is not None and name in ('spectra_predict', 'spectra_validate'):
                                source_index = info['source_steps'].get(pending_indices[matched_position])
                                fields = _route_spectrum_inputs(task_name, matched[1], previous, source_index, step_results)
                                if grid_task and VIB_CHANNELS.intersection(fields) and 'smiles' not in fields:
                                    alternatives = alternatives | {'smiles'}
                                if grid_task or alternatives.intersection(fields):
                                    inputs = {key: value for key, value in inputs.items() if key not in alternatives}
                                # An invented medium changes the UV-Vis wavelength. Preserve
                                # the condition bound to this step, including an unspecified one.
                                if task_name == 'uvvis.forward' and 'solvent' not in fields:
                                    inputs = {k:v for k,v in inputs.items() if k != 'solvent'}
                                arguments['inputs'] = dict(fields) if xyz else {**inputs, **fields}
                        elif grid_task and (is_prediction or upload_validation) and isinstance(arguments.get('inputs'), dict):
                            if spectra or xyz:
                                raise ValueError('Specify which task should use the uploaded data')
                            # Open-ended analysis has no planned measurement to bind.
                            arguments['inputs'] = {k:v for k,v in arguments['inputs'].items()
                                                   if k not in VIB_CHANNELS and k != 'reference_profile'}
                        if call_sig in seen_ok_calls and matched is None:
                            dup_call_streak += 1
                            result = {'already_completed': True, 'note': 'This exact tool call already succeeded earlier in this run. Do NOT repeat it; synthesize your complete answer now.', 'cached_result': seen_ok_calls[call_sig]}
                        elif name == 'spectra_verify_closed_loop':
                            res = await self.tool(session, run_id, {'task': 'nmr.verify.closed_loop', 'inputs': public_inputs(arguments)})
                            all_tool_results.append(res)
                            result = {'completed': True, 'task': 'nmr.verify.closed_loop', 'result': res}
                        elif name == 'spectra_validate' and arguments.get('task') in (LOCAL_TASKS | {'nmr.forward.1H', 'nmr.forward.13C', 'nmr.verify.closed_loop'}):
                            t_name = arguments['task']
                            t_in = public_inputs(arguments.get('inputs') or {}, t_name)
                            assumed_v = {}
                            _check_model_allowed(t_name, t_in)
                            needs_prediction = (t_name in SPECTRAL_CHAIN_TASKS
                                                and bool(_spectral_channels(t_name).difference(t_in)))
                            if needs_prediction:
                                _check_model_allowed('vibrational.forward', t_in)
                                if 'vibrational.forward' not in self.enabled_tasks:
                                    raise ValueError('Supply all required channels. Vibrational prediction is unavailable.')
                            if t_in.get('xyz') and t_name in _XYZ_TASKS:
                                ok_v = True
                            elif t_name.startswith('ms.forward.'):
                                t_in, assumed_v = _normalize_ms_inputs(t_in)
                                ok_v = bool(t_in.get('smiles'))
                            elif t_name in GAP_TASKS or t_name in V7_TASKS or t_name in ms_tools.TASKS:
                                ok_v = bool(t_in)
                            else:
                                ok_v = bool(t_in.get('smiles'))
                            result = {'valid': ok_v, 'task': t_name, 'harness': 'MindSpec Warm Worker'}
                            if assumed_v:
                                result.update(normalized_inputs=t_in, assumed_defaults=assumed_v)
                            if needs_prediction and ok_v:
                                result['note'] = 'Missing channels will be predicted by vibrational.forward.'
                            if not ok_v:
                                result['error'] = 'Supply required task inputs'
                            self.event(run_id, 'tool_end', {'id': str(uuid.uuid4()), 'name': 'spectra_validate', 'result': result, 'elapsed_seconds': 0.001})
                            same_err_streak = 0
                        elif name == 'spectra_predict':
                            t_name = arguments['task']
                            t_in = public_inputs(arguments.get('inputs') or {}, t_name)
                            if t_name not in self.enabled_tasks:
                                raise ValueError('The requested task is unavailable')
                            if matched is None or (t_name in ms_tools.TASKS and not t_in.get('peaks')):
                                t_in = _use_previous_spectrum(t_name, t_in, previous)
                            if (not t_in.get('smiles') and fallback_smiles
                                    and t_name in MS_PEAK_HYDRATE_TASKS and not t_in.get('peaks')):
                                t_in['smiles'] = fallback_smiles
                            prediction_inputs = t_in
                            res = await self.tool(session, run_id, {'task': t_name, 'inputs': t_in})
                            val = _prediction_value(res)
                            previous = (t_name, t_in.get('smiles'), val)
                            all_tool_results.append(val)
                            result = {'completed': True, 'task': t_name, 'result': val}
                            same_err_streak = 0
                        else:
                            result = await self.call(session, run_id, name, arguments)
                            same_err_streak = 0
                    except asyncio.CancelledError:
                        if prediction_inputs is not None and matched is None:
                            progress.pending.append((task_name, prediction_inputs))
                        raise
                    except (ValueError, KeyError, TypeError, RuntimeError, OSError) as error:
                        err_msg = str(error).strip() or f'{type(error).__name__}: model execution failed'
                        if not isinstance(arguments, dict):
                            arguments = {}
                        if prediction_inputs is not None:
                            failure = {'task': task_name, 'status': 'failed', 'inputs': prediction_inputs, 'error': err_msg}
                            if matched is not None:
                                index = pending_indices[matched_position]
                                failed_steps[index] = failure
                                # An out-of-order request between identical failures must not
                                # reset the retry budget for an expensive prediction.
                                key = (index, json.dumps(prediction_inputs, sort_keys=True), err_msg)
                                failed_calls[key] = failed_calls.get(key, 0) + 1
                                if failed_calls[key] >= 2:
                                    if not isinstance(error, _ReportedToolError):
                                        self.event(run_id, 'tool_error', {'name': name, 'error': err_msg})
                                    raise _ProviderError('Repeated failure for the same planned prediction') from None
                            else:
                                unplanned_failures[call_sig] = failure
                        raw_smi_err = (arguments.get('inputs') or {}).get('smiles') if isinstance(arguments.get('inputs'), dict) else None
                        if isinstance(raw_smi_err, str) and ('Invalid SMILES' in err_msg or 'Explicit valence' in err_msg):
                            sig = ('invalid_smiles', raw_smi_err.strip())
                        else:
                            sig = (name, arguments.get('task'), err_msg)
                        if sig == last_err_sig:
                            same_err_streak += 1
                        else:
                            last_err_sig = sig
                            same_err_streak = 1
                        result = {'error': err_msg, 'available_tasks': sorted(TASKS & self.enabled_tasks)}
                        if same_err_streak >= 3:
                            result['instruction'] = 'This exact call failed repeatedly with the same error. Do NOT retry with the same invalid format; either fix the input (e.g. pass smiles) or answer the user directly.'
                        if not isinstance(error, _ReportedToolError):
                            self.event(run_id, 'tool_error', {'name': name, 'error': err_msg})
                    if isinstance(result, list) or (isinstance(result, dict) and not result.get('error')
                                                    and not result.get('already_completed')):
                        seen_ok_calls[call_sig] = result
                        dup_call_streak = 0
                        if is_prediction:
                            unplanned_failures.pop(call_sig, None)
                            outcomes.append({'task': task_name, 'status': 'completed',
                                             'inputs': t_in if name == 'spectra_predict' else public_inputs(arguments)})
                            if matched is not None:
                                index = pending_indices.pop(matched_position)
                                failed_steps.pop(index, None)
                                step_results[index] = previous
                                completed_steps[index] = (outcomes[-1]['inputs'], all_tool_results[-1])
                                pending.pop(matched_position)
                    try:
                        encoded = model_tool_message(result)
                    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
                        raise _ProviderError('Could not summarize the tool output for the model') from None
                    messages.append({'role': 'tool', 'tool_call_id': part['id'], 'content': encoded})
                if same_err_streak >= 2 or dup_call_streak >= 1:
                    if pending:
                        if not reminded and (dup_call_streak or err_msg == 'Specify a task name'):
                            reminded = True
                            dup_call_streak = 0
                            remind_pending()
                            continue
                        raise _ProviderError('The model repeatedly attempted the same tool call')
                    if dup_call_streak >= 1:
                        synth_prompt = "Answer in the user's language using the tool results already returned."
                    else:
                        synth_prompt = f'Stop calling failing tools immediately. Explain clearly in the user\'s language any successful results and the exact input/SMILES chemical error ({err_msg}) so the user can fix it.'
                    messages.append({'role': 'user', 'content': synth_prompt})
                    final_txt, final_model = await final_answer(step + 1)
                    return finish(final_txt, final_model)
        except _ProviderError as exc:
            self._live_stream.pop(run_id, None)
            if (pending and not info['no_tools_requested']
                    and all(task != 'nmr.verify.closed_loop' for task, _ in info['steps'])):
                self.event(run_id, 'status', {'stage': 'direct_fallback',
                                              'label': 'Running the remaining spectroscopy tools directly'})
                # Rebuild the answer in plan order and reuse exact outputs by step, including repeated tasks.
                progress.results = []
                progress.outcomes = []
                result = await self._direct_harness_fallback(session, run_id, payload['prompt'], info=info,
                                                             progress=progress, completed=completed_steps, failed_steps=failed_steps)
                result['provider_error'] = str(exc)
                result.update(usage=usage, served_models=served_models)
                return result
            error = f'Model API error ({effective_model}): {exc}'
            if not outcomes and not pending and not unplanned_failures:
                raise ValueError(error) from None
            outcomes.append({'task': 'LLM', 'status': 'failed', 'error': error})
            text = ('模型解读未完成，已保存工具结果。' if info['is_zh'] else
                    'Model interpretation failed. The tool results are available below.')
            return finish(text, effective_model, missing_reason=error)
        finally:
            cancelled.set()
            self._live_stream.pop(run_id, None)

    def _cache_get(self, key):
        with self.lock:
            val = self._result_cache.get(key)
            if val is not None:
                self._result_cache.move_to_end(key)
                return copy.deepcopy(val)
        return None

    def _cache_put(self, key, value):
        with self.lock:
            self._result_cache[key] = copy.deepcopy(value)
            self._result_cache.move_to_end(key)
            while len(self._result_cache) > 256:
                self._result_cache.popitem(last=False)

    async def _hydrate_spectral_inputs(self, session, run_id, task, inputs):
        """Fill omitted channels through the same policy and exact-input cache as a normal prediction."""
        expected = _spectral_channels(task)
        out = {k:v for k,v in inputs.items() if k not in VIB_CHANNELS or k in expected}
        keep_smiles = task in GAP_TASKS or task == 'vibrational.ir.nist_calibrate'
        missing = check_spectra(task, inputs, require_all=False)
        if missing and out.get('smiles') and 'vibrational.forward' in self.enabled_tasks:
            vib = await self.tool(session, run_id, {'task':'vibrational.forward', 'inputs':{'smiles':out['smiles']}})
            if vib.get('smiles', out['smiles']) != out['smiles'] or vib.get('reference_profile', 'openspec') != 'openspec':
                raise ValueError('The generated spectrum does not match the requested molecule or openSpec grid')
            out.update({k:vib[k] for k in missing if k in vib})
            if keep_smiles:
                out['spectrum_source'] = 'Equiformer-v3 vibrational.forward · ' + ', '.join(sorted(missing))
        check_spectra(task, out, require_all=True)
        out.pop('reference_profile', None)
        if not keep_smiles:
            out.pop('smiles', None)
        return out

    async def _solvent_transfer_model_fallback(self, run_id, inputs, reason):
        """Fallback for 1H/13C solvent pairs absent from the paired library (e.g. 1H CDCl3 <-> DMSO-d6) using solvent-conditioned forward shift delta."""
        nuc = inputs.get('nucleus')
        smi = inputs.get('smiles')
        src_s, tgt_s = inputs.get('source_solvent'), inputs.get('target_solvent')
        src_ppm = inputs.get('source_ppm')
        if nuc not in ('1H', '13C') or not smi or not src_s or not tgt_s or src_ppm is None:
            return None
        try:
            src_ppm = float(src_ppm)
            if not math.isfinite(src_ppm):
                return None
        except (TypeError, ValueError):
            return None
        peak_dir = None
        for cand in [self.peak_root / nuc if self.peak_root else None, self.assignment_root / f'{nuc}-assigned' if self.assignment_root else None]:
            if cand and (cand / 'model.json').is_file():
                peak_dir = cand.resolve()
                break
        if peak_dir is None:
            return None
        try:
            r_src = await asyncio.to_thread(self.local_worker, 'online_api.peak_spectrum',
                dict(model_dir=str(peak_dir), nucleus=nuc, smiles=smi, solvent=src_s), self.args.solution_python)
            r_tgt = await asyncio.to_thread(self.local_worker, 'online_api.peak_spectrum',
                dict(model_dir=str(peak_dir), nucleus=nuc, smiles=smi, solvent=tgt_s), self.args.solution_python)
            s_sites = (r_src.get('records') or [{}])[0].get('sites') or []
            t_sites = (r_tgt.get('records') or [{}])[0].get('sites') or []
            if not s_sites or len(s_sites) != len(t_sites):
                return None
            best_i = min(range(len(s_sites)), key=lambda i: abs(float(s_sites[i]['shift_ppm']) - src_ppm))
            delta = float(t_sites[best_i]['shift_ppm']) - float(s_sites[best_i]['shift_ppm'])
            return {
                'nucleus': nuc,
                'smiles': smi,
                'source_solvent': src_s,
                'target_solvent': tgt_s,
                'source_ppm': src_ppm,
                'predicted_delta_ppm': round(delta, 4),
                'predicted_target_ppm': round(src_ppm + delta, 4),
                'matched_site_atom_indices': s_sites[best_i].get('atom_indices'),
                'method': 'solvent_conditioned_nmr_delta_fallback',
                'fallback_note': f'Paired reference/ridge library does not cover {nuc} {src_s}->{tgt_s} ({reason}); computed site-matched delta via solvent-conditioned MindSpec {nuc} model.',
            }
        except Exception:
            return None

    async def _hydrate_ms_peaks(self, session, run_id, inputs, prior_results=None, fallback_smiles=None):
        out = dict(inputs or {})
        if out.get('peaks'):
            return out
        smiles = out.get('smiles') or fallback_smiles
        for src in reversed(prior_results or []):
            pks = (src.get('peaks') or src.get('predicted_peaks')) if isinstance(src, dict) else None
            if pks and (not smiles or not src.get('smiles') or src.get('smiles') == smiles):
                out['peaks'] = pks
                if 'parent_mass' not in out and src.get('precursor_mz'):
                    out['parent_mass'] = src['precursor_mz']
                return out
        if smiles and 'ms.forward.glacier' in self.enabled_tasks:
            ms_res = await self.tool(session, run_id, {'task': 'ms.forward.glacier', 'inputs': {'smiles': smiles}})
            if isinstance(prior_results, list):
                prior_results.append(ms_res)
            pks = (ms_res.get('peaks') or ms_res.get('predicted_peaks')) if isinstance(ms_res, dict) else None
            if pks:
                out['peaks'] = pks
                if 'parent_mass' not in out and ms_res.get('precursor_mz'):
                    out['parent_mass'] = ms_res['precursor_mz']
        return out

    async def tool(self, session, run_id, payload):
        task, inputs = payload['task'], payload['inputs']
        _check_model_allowed(task, inputs)
        if task in GAP_TASKS and inputs.get('xyz'):
            result = await self.tool(session, run_id, {'task':'vibrational.forward', 'inputs':inputs})
            channels = _spectral_channels(task)
            if not all(result.get(key) for key in channels):
                raise ValueError('The XYZ conformer lacks a required channel. Select IR or Raman for the gap.')
            inputs = {**{key:result[key] for key in channels}, 'spectrum_source':'Equiformer-v3 · XYZ'}
        if task in SPECTRAL_CHAIN_TASKS:
            inputs = await self._hydrate_spectral_inputs(session, run_id, task, inputs)
        if task == 'vibrational.forward' and inputs.get('reference_profile') == 'openspec':
            inputs = {k:v for k,v in inputs.items() if k != 'reference_profile'}
        if task in ms_tools.TASKS:
            if task not in self.enabled_tasks:
                raise ValueError('The requested model is unavailable')
            inputs = ms_tools.validate(task, {k: v for k, v in inputs.items() if k in ms_tools.FIELDS[task]})
        elif task in MS_PEAK_HYDRATE_TASKS and not inputs.get('peaks') and inputs.get('smiles'):
            inputs = await self._hydrate_ms_peaks(session, run_id, inputs, fallback_smiles=inputs.get('smiles'))
        profile = getattr(self, '_profile_options', {}).get(task, {})
        if task == 'nmr.forward.1H' and profile and _PROTON_LIST.get() and not inputs.get('solvent'):
            profile = dict(profile, proton_list=True)
        if task == 'ms.forward.glacier' and _GENERIC_MS.get():
            from online_api.precision import REVISION
            _check_model_allowed('ms.forward.iceberg', inputs)
            profile = dict(prediction_profile='precision', prediction_revision=REVISION)
        cache_key = hashlib.sha256(json.dumps({'task': task, 'inputs': inputs, **profile}, sort_keys=True, allow_nan=False).encode()).hexdigest()
        if task in ms_tools.TASKS:
            cache_key = hashlib.sha256((cache_key + ms_tools.revision(task)).encode()).hexdigest()
        cached = self._cache_get(cache_key)
        if cached is not None:
            token = str(uuid.uuid4())
            self.event(run_id, 'tool_start', {'id': token, 'name': task, 'args': inputs})
            self.event(run_id, 'tool_end', {'id': token, 'name': task, 'result': cached, 'elapsed_seconds': 0.002, 'cache_hit': True})
            return cached
        peak_dir = None
        if task in ('nmr.forward.1H', 'nmr.forward.13C'):
            nuc = task.rsplit('.', 1)[1]
            candidates = []
            if self.peak_root:
                candidates.append(self.peak_root / nuc)
            if self.assignment_root:
                candidates.append(self.assignment_root / f'{nuc}-assigned')
            for candidate in candidates:
                if (candidate / 'model.json').is_file():
                    peak_dir = candidate.resolve()
                    break
        if task == 'nmr.verify.closed_loop':
            token = str(uuid.uuid4())
            norm_inputs = dict(inputs or {})
            if norm_inputs.get('smiles'):
                norm_inputs['smiles'] = normalize_smiles(norm_inputs['smiles'])
            if 'target_1h' not in norm_inputs and 'peaks_ppm' in norm_inputs:
                norm_inputs['target_1h'] = norm_inputs['peaks_ppm']
            if 'target_formula' not in norm_inputs and 'formula' in norm_inputs:
                norm_inputs['target_formula'] = norm_inputs['formula']
            self.event(run_id, 'tool_start', {'id': token, 'name': task, 'args': norm_inputs})
            start = time.monotonic()
            req = {**norm_inputs, 'peak_root': str(self.peak_root) if self.peak_root else ''}
            result = await asyncio.to_thread(self.local_worker, 'online_api.rsi_verify', req, self.args.solution_python)
            self._record_rsi(run_id, norm_inputs, result)
            self._cache_put(cache_key, result)
            self.event(run_id, 'tool_end', {'id': token, 'name': task, 'result': result, 'elapsed_seconds': time.monotonic() - start})
            return result
        if task in LOCAL_TASKS or peak_dir:
            with self._tool_attempt(run_id, task, inputs) as (token, start):
                if peak_dir:
                    if not inputs.get('smiles'):
                        raise ValueError('Enter a molecular SMILES')
                    req = dict(model_dir=str(peak_dir), nucleus=task.rsplit('.', 1)[1], smiles=inputs['smiles'], solvent=inputs.get('solvent'), **profile)
                    result = await asyncio.to_thread(self.local_worker, 'online_api.peak_spectrum', req, self.args.solution_python)
                elif task in SOLUTION_TASKS:
                    result = await asyncio.to_thread(self.solution_shifts, task, inputs)
                elif task in ms_tools.TASKS:
                    req = dict(task=task, inputs=inputs, source=str(self.args.ms_source), weights=str(self.args.ms_weights))
                    exe = getattr(self.args, 'ms_python', None) or self.args.model_python
                    result = await asyncio.to_thread(self._warm_pool.call, exe, 'online_api.ms_tools', req, timeout=240.)
                elif task.startswith('ms.forward.'):
                    result = await asyncio.to_thread(self.ms_predict, task, inputs)
                elif task in GAP_TASKS:
                    result = await asyncio.to_thread(self.vib_gap, task, inputs)
                elif task in V7_TASKS:
                    result = await asyncio.to_thread(self.local_worker, 'online_api.v7_task', {'task': task, 'inputs': inputs, **profile}, self.args.solution_python)
                else:
                    adapter = {'vibrational.forward': self.geometry,
                               'nmr.hsqc.transpeaknet': self.transpeaknet}[task]
                    result = await asyncio.to_thread(adapter, inputs)
                _prediction_value(result)
                if profile.get('proton_list') and result.get('nmrgym'):
                    result = dict(result, proton_list=True)
                if not profile or all(result.get(k) == v for k, v in profile.items()):
                    self._cache_put(cache_key, result)
                self.event(run_id, 'tool_end', {'id': token, 'name': task, 'result': result, 'elapsed_seconds': time.monotonic() - start})
                return result
        valid = await self.call(session, run_id, 'spectra_validate', {'task': task, 'inputs': inputs})
        if not valid.get('valid'):
            raise _ReportedToolError(valid.get('error') or 'Invalid model input')
        result = await self.call(session, run_id, 'spectra_predict', {'task': task, 'inputs': inputs})
        self._cache_put(cache_key, result)
        return result

    def ms_predict(self, task, inputs):
        norm, assumed = _normalize_ms_inputs(inputs)
        if not norm.get('smiles'):
            raise ValueError('Supply smiles')
        model_name = task.rsplit('.', 1)[-1]
        exe = getattr(self.args, 'ms_python', None) or self.args.model_python
        req = {
            'model': model_name,
            'source': str(self.args.ms_source),
            'weights': str(self.args.ms_weights),
            'device': 'cpu',
            'threads': 2,
            'smiles': norm['smiles'],
            'adduct': norm['adduct'],
            'instrument': norm['instrument'],
            'collision_energy': norm['collision_energy'],
            'precursor_mz': norm.get('precursor_mz'),
            'assumed_defaults': assumed,
        }
        if task == 'ms.forward.glacier' and _GENERIC_MS.get():
            from online_api.precision import REVISION
            req.update(prediction_profile='precision', prediction_revision=REVISION)
        return self._warm_pool.call(exe, 'online_api.ms', req, timeout=150.0)

    def vib_gap(self, task, inputs):
        req = {
            'task': task,
            'root': str(self.args.portable_root),
            'device': 'cpu',
            **{k: inputs[k] for k in ('ir', 'raman', 'nmr_h', 'nmr_c', 'smiles', 'spectrum_source') if k in inputs and inputs[k] is not None},
        }
        return self._warm_pool.call(self.args.vibrational_python, 'online_api.vib_gap', req, timeout=150.0)

    def geometry(self, inputs):
        source = {'xyz': inputs['xyz']} if inputs.get('xyz') else {'smiles': inputs['smiles']}
        return self.local_worker('online_api.geometry', {**source, 'root': str(self.args.portable_root),
            'reference_profile': inputs.get('reference_profile', 'openspec')})

    def transpeaknet(self, inputs):
        profile = getattr(self, '_profile_options', {}).get('nmr.hsqc.transpeaknet', {})
        request = {k:inputs[k] for k in ('smiles','solvent','hsqc_peaks') if k in inputs}
        return self.local_worker('online_api.transpeaknet',
                                 {**request, 'source': str(self.args.transpeaknet_source), **profile})

    def solution_shifts(self, task, inputs):
        if not inputs.get('smiles'):
            raise ValueError('Enter a SMILES containing the selected nucleus')
        return self.local_worker('online_api.phosphorus',
                                 {'model_dir': str(self.solution_models[task]), 'nucleus': task.rsplit('.', 1)[1], 'smiles': inputs['smiles'],
                                  'solvent': inputs.get('solvent') or None,
                                  **getattr(self, '_profile_options', {}).get(task, {})}, python=self.args.solution_python)

    def local_worker(self, module, inputs, python=None):
        exe = python or self.args.vibrational_python
        try:
            return self._warm_pool.call(exe, module, inputs)
        except ValueError:
            raise
        except Exception:
            # Several tasks are handler names, not executable Python modules.
            if self._warm_pool.closed:
                raise ValueError('Model service is shutting down') from None
            process = subprocess.run([exe, '-m', self.worker_module],
                input=json.dumps({'module': module, 'inputs': inputs}, allow_nan=False) + '\n',
                capture_output=True, text=True, cwd=ROOT, timeout=600,
                env={**os.environ, 'PYTHONPATH': os.pathsep.join((str(ROOT / 'src'), str(ROOT))),
                     'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'})
            line = next((line for line in reversed(process.stdout.splitlines()) if line.startswith('OMS_WARM_V1:')), None)
            if process.returncode or not line:
                raise ValueError('Model worker exited without a result') from None
            return WarmWorkerPool.decode_result(line)

    async def run(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        self.loop = asyncio.get_running_loop(); self.queue = asyncio.Queue(); self._heavy_sem = asyncio.Semaphore(1)
        parameters = StdioServerParameters(command=sys.executable, args=['-m', 'openmolspec.mcp'],
            env={**os.environ, 'PYTHONPATH': str(ROOT / 'src') + os.pathsep + str(ROOT),
                 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'})
        async with stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=600) as session:
                await session.initialize(); self.ready = True
                print('MindSpec MCP + Warm Worker Pool connected; service ready.', flush=True)
                async def _prewarm_models():
                    if getattr(self.args, 'no_prewarm', False):
                        return
                    for _nuc, _dir in (
                        ('1H', self.peak_root / '1H' if self.peak_root else None),
                        ('13C', self.assignment_root / '13C-assigned' if self.assignment_root else None),
                    ):
                        if _dir and (_dir / 'model.json').is_file():
                            try:
                                await asyncio.to_thread(
                                    self.local_worker,
                                    'online_api.peak_spectrum',
                                    dict(model_dir=str(_dir.resolve()), nucleus=_nuc, smiles='CCO', solvent='CDCl3',
                                         **self._profile_options.get('nmr.forward.'+_nuc, {})),
                                    self.args.solution_python,
                                )
                                print(f'Prewarmed MindSpec {_nuc} warm worker.', flush=True)
                            except Exception as _e:
                                print(f'Prewarm {_nuc} skipped: {_e}', flush=True)
                    if 'vibrational.forward' in self.enabled_tasks:
                        try:
                            await asyncio.to_thread(self.geometry, {'smiles': 'CCO'})
                            print('Prewarmed MindSpec vibrational.forward (Equiformer-v3) warm worker.', flush=True)
                        except Exception as _e:
                            print(f'Prewarm vibrational.forward skipped: {_e}', flush=True)
                    if 'ms.forward.glacier' in self.enabled_tasks:
                        try:
                            await asyncio.to_thread(self.ms_predict, 'ms.forward.glacier', {'smiles': 'CCO', 'adduct': '[M+H]+', 'instrument': 'Orbitrap', 'collision_energy': 30.0})
                            print('Prewarmed MindSpec ms.forward.glacier (GLACIER) warm worker.', flush=True)
                        except Exception as _e:
                            print(f'Prewarm ms.forward.glacier skipped: {_e}', flush=True)
                prewarm = asyncio.create_task(_prewarm_models())
                async def _worker_loop():
                    while True:
                        run_id, payload = await self.queue.get()
                        with self.lock:
                            self.db.execute("UPDATE runs SET status='running' WHERE id=?", (run_id,)); self.db.commit()
                        try:
                            if payload['kind'] == 'agent':
                                result = await self.agent(session, run_id, payload)
                            else:
                                result = await asyncio.wait_for(self.tool(session, run_id, payload), timeout=600.0)
                            self._finish_run(run_id, result)
                        except Exception as error:
                            message = clean(str(error) or type(error).__name__)
                            if self.key:
                                message = message.replace(self.key, '[redacted]')
                            message = message[:1000]
                            self.event(run_id, 'error', {'message': message})
                            with self.lock:
                                self.db.execute("UPDATE runs SET status='failed',error=? WHERE id=?", (message, run_id)); self.db.commit()
                        finally:
                            self.queue.task_done()
                workers = [asyncio.create_task(_worker_loop()) for _ in range(4)]
                try:
                    await asyncio.gather(*workers)
                finally:
                    self.ready = False
                    prewarm.cancel()
                    for worker in workers:
                        worker.cancel()
                    await asyncio.gather(prewarm, *workers, return_exceptions=True)
                    await asyncio.to_thread(self._warm_pool.close)


def handler(service):
    class API(BaseHTTPRequestHandler):
        def reply(self, value, status=200):
            data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status); self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data))); self.send_header('Cache-Control', 'no-store')
            origin = self.headers.get('Origin', '')
            if _is_allowed_origin(origin): self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type,X-OMS-Client,ngrok-skip-browser-warning,Authorization')
            self.end_headers(); self.wfile.write(data)

        def do_OPTIONS(self): self.reply({}, 200)

        def do_GET(self):
            path = self.path.split('?', 1)[0]
            if path in {'/', '/api/status', '/api/health'}: return self.reply(service.status())
            if path == '/api/rsi/status': return self.reply(service.rsi_summary(), 200)
            match = re.fullmatch(r'/api/submissions/([a-fA-F0-9-]{36})', path)
            if match:
                receipt = service.submission_receipt(match[1])
                return self.reply(receipt or {'error': 'Submission not found'}, 200 if receipt else 404)
            match = re.fullmatch(r'/api/v1/ms/([a-f0-9-]{36})', path)
            if match:
                job_id = match[1]
                with service.lock:
                    job = service.db.execute('SELECT payload FROM runs WHERE id=?', (job_id,)).fetchone()
                if not job or json.loads(job[0]).get('task') not in ms_tools.TASKS:
                    return self.reply({'error': 'MS job not found'}, 404)
                data = service.get(job_id)
                if not data:
                    return self.reply({'error': 'MS job expired'}, 404)
                return self.reply({key: data[key] for key in ('id','status','result','error')}, 200)
            match = re.fullmatch(r'/api/runs/([a-f0-9-]{36})', path)
            if match:
                result = service.get(match[1])
                return self.reply(result if result else {'error': 'Run not found'}, 200 if result else 404)
            self.reply({'error': 'Route not found'}, 404)

        def do_POST(self):
            from online_api.spectrum_library import LibraryUnavailable, resolve
            if self.path not in ('/api/v1/ms', '/api/runs', '/api/spectra/resolve', '/api/rsi/discover'): return self.reply({'error': 'Route not found'}, 404)
            req_orig = self.headers.get('Origin', '')
            is_local_direct = (self.client_address[0] == '127.0.0.1' and not self.headers.get('CF-Connecting-IP'))
            if not (_is_allowed_origin(req_orig) or (not req_orig and (is_local_direct or self.path == '/api/v1/ms'))): return self.reply({'error': 'Open this tool from the MindSpec website'}, 403)
            try: length = int(self.headers.get('Content-Length', '0'))
            except ValueError: return self.reply({'error': 'Invalid request length'}, 400)
            if not 0 < length <= 180000: return self.reply({'error': 'Request is too large'}, 413)
            try:
                payload = json.loads(self.rfile.read(length))
                client = self.headers.get('CF-Connecting-IP') or self.client_address[0]
                if self.path == '/api/v1/ms':
                    return self.reply(service.submit(ms_tools.submission(payload), client), 202)
                if self.path == '/api/spectra/resolve':
                    result, status = resolve(service, payload, client)
                    return self.reply(result, status)
                if self.path == '/api/rsi/discover':
                    if not isinstance(payload, dict):
                        raise ValueError('JSON object required')
                    mode = str(payload.get('mode') or 'blind_rdkit').strip().lower()
                    disc_payload = dict(payload)
                    if mode == 'llm_deepseek':
                        base_url = str(disc_payload.get('api_base') or service.args.base_url or 'https://discovery-api.intern-ai.org.cn/v1').strip()
                        parsed_u = urllib.parse.urlparse(base_url)
                        host = (parsed_u.hostname or '').lower()
                        blocked = ('127.', '10.', '192.168.', '169.254.', '0.', '172.16.', '172.17.', '172.18.', '172.19.', '172.2', '172.30.', '172.31.')
                        if parsed_u.scheme not in ('https', 'http') or not host or host in ('localhost', '::1', '0.0.0.0') or host.startswith(blocked) or host.endswith(('.local', '.internal', '.svc')):
                            raise ValueError('Provider api_base cannot target local or private network addresses')
                        # A server credential is bound to the configured gateway. An
                        # explicitly selected external provider needs its own key.
                        eff_key = str(disc_payload.get('api_key') or '').strip()
                        if not eff_key:
                            if base_url.rstrip('/') != service.args.base_url.rstrip('/'):
                                raise ValueError('A custom provider requires its own API key')
                            base_url = service.args.base_url
                            eff_key = service.key or ''
                        if not eff_key:
                            raise ValueError('Please provide your DeepSeek / OpenAI API key')
                        disc_payload['api_key'] = eff_key
                        disc_payload['api_base'] = base_url
                        disc_payload['model'] = str(disc_payload.get('model') or service.args.model or 'deepseek-v4.1-flash-1017').strip()[:128]
                    py_bin = service.args.solution_python or sys.executable
                    nb_path = str(ROOT / 'website/assets/error-notebooks.json')
                    env = dict(os.environ)
                    env['PYTHONPATH'] = str(ROOT / 'src') + (':' + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
                    proc = subprocess.run(
                        [py_bin, '-m', 'openmolspec.spec_rsi_discovery', '--stdin', '--notebooks', nb_path],
                        input=json.dumps(disc_payload, ensure_ascii=False),
                        text=True, capture_output=True, timeout=180, env=env,
                    )
                    if proc.returncode != 0:
                        err_msg = (proc.stderr or proc.stdout or 'Discovery worker failed').strip().splitlines()[-1]
                        return self.reply({'error': err_msg[:300]}, 400)
                    return self.reply(json.loads(proc.stdout), 200)
                result = service.submit(payload, client)
                self.reply(result, 202)
            except LibraryUnavailable as error: self.reply({'error': str(error)}, 503)
            except (ValueError, TypeError) as error: self.reply({'error': str(error)}, 400)

        def log_message(self, format, *args): pass
    return API


def main(service_class=Service):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8721)
    parser.add_argument('--prediction-profile', choices=['baseline', 'precision'], default='baseline')
    parser.add_argument('--no-prewarm', action='store_true', help='Load local models on first use')
    parser.add_argument('--database', type=Path, default=ROOT / '.runtime/online-runs.sqlite')
    parser.add_argument('--spectra-data', type=Path, default=ROOT / '.runtime/manual-data-v1')
    parser.add_argument('--spectra-index', type=Path, default=ROOT / '.runtime/spectra-library.sqlite')
    parser.add_argument('--base-url', default=TOKENPLAN_BASE_URL)
    parser.add_argument('--model', default=TOKENPLAN_MODEL)
    parser.add_argument('--models-root', type=Path, default=ROOT.parents[1] / 'models')
    parser.add_argument('--portable-root', type=Path, default=ROOT.parents[1] / 'openmolspec-studio-portable')
    parser.add_argument('--model-python', default=os.environ.get('OPENMOLSPEC_NMR_PYTHON', sys.executable))
    parser.add_argument('--vibrational-python', default=str(ROOT.parents[1] / 'openmolspec-studio-portable/.venv/bin/python'))
    parser.add_argument('--ms-source', type=Path, default=ROOT.parents[1] / 'mspred/ms-pred-main')
    parser.add_argument('--ms-python', default=os.environ.get('OPENMOLSPEC_MS_PYTHON'), help='Interpreter containing the upstream MS model dependencies')
    parser.add_argument('--ms-weights', type=Path, default=ROOT.parents[1] / 'mspred')
    parser.add_argument('--nmr-generation', type=Path, default=ROOT.parent / 'runs/bebaecf2bca248f1a47eaa01f403002a/best.pt')
    parser.add_argument('--nmr-alignment', type=Path, default=ROOT.parent / 'runs/f90bd7f743574d18a7f72ae72ce95e59/best.pt')
    parser.add_argument('--peak-model-root', type=Path, default=ROOT.parent/'runs/peak-models-selected')
    parser.add_argument('--solution-model-root', type=Path, default=ROOT.parent/'runs/solution-shifts-selected')
    parser.add_argument('--phosphorus-model', type=Path, default=ROOT.parent/'runs/solution-shifts-selected/31P')
    parser.add_argument('--solution-python', default=os.environ.get('OPENMOLSPEC_SOLUTION_PYTHON', sys.executable))
    assigned_models = ROOT.parent / 'runs/forward-tuning'
    has_assigned_models = all((assigned_models / (n + '-assigned') / 'model.json').is_file()
                              for n in ('1H', '13C'))
    parser.add_argument('--assignment-model-root', type=Path, default=assigned_models if has_assigned_models else None,
                        help='Directory containing 1H-assigned and 13C-assigned models')
    parser.add_argument('--solvent-library', type=Path)
    parser.add_argument('--specmol-checkpoint', type=Path, help='Merged checkpoint on the model server')
    parser.add_argument('--spectrallm-checkpoint', type=Path, help='Merged checkpoint on the model server')
    parser.add_argument('--transpeaknet-source', type=Path)
    parser.add_argument('--tools-only', action='store_true', help='Serve model tools without a language-model provider')
    args = parser.parse_args()
    key = _provider_key(args)
    args.database.parent.mkdir(parents=True, exist_ok=True)
    service = service_class(args, key)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler(service))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    asyncio.run(service.run())


if __name__ == '__main__': main()
