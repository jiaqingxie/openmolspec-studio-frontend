"""Serve the public tool UI with server-held credentials and real MCP calls.

The API is intentionally independent of the GitHub Pages frontend. Agent event
names follow the Luffy202 frontend branch's tool_start/tool_end/status pattern.
No provider key is stored in the source tree, run database or browser response.
"""
import argparse
import asyncio
import copy
import getpass
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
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

ORIGINS = {
    'https://jiaqingxie.github.io',
    'http://127.0.0.1:8769', 'http://localhost:8769',
    'http://127.0.0.1:8721', 'http://localhost:8721',
    'http://127.0.0.1:8765', 'http://localhost:8765',
}

COMMON_MOLECULES = {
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


def _extract_molecule_from_prompt(text, embedded):
    '''Extract (smiles, display_name, unresolved_candidate) without false substring matches.'''
    if embedded and embedded.get('smiles'):
        raw_s = str(embedded['smiles']).strip()
        return normalize_smiles(raw_s), raw_s, None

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
        if tl in ('nmr', 'hsqc', 'ppm', 'cdcl3', 'dmso', 'dmso-d6', 'cd3od', 'd2o', 'c6d6', 'raman', 'smiles', '1h', '13c', '31p', '19f', '11b', '29si', 'ms/ms', 'rsi', 'ir', 'script', 'alert(1)', 'alert'):
            continue
        if 'script' in tl or 'alert(' in tl or 'drop' in tl or 'select' in tl:
            continue
        if len(tok) >= 2 and any(c in tok for c in 'CNOPSFIclbr()=#12'):
            if any(ch in tok for ch in '()=#[]12') or tok in ('CCO', 'CO', 'CCC', 'CCN', 'COC', 'CC=O', 'CCCC#N', 'ClCCl'):
                if re.search(r'[=#()\[\]0-9]', tok) or tok in ('CCO', 'CO', 'CCC', 'CCN', 'COC', 'ClCCl'):
                    # Reject pure numbers or single-letter+digits like 13C / 400MHz / H2O-less tokens
                    if not re.fullmatch(r'[0-9]+(?:[a-zA-Z]{0,4})?', tok):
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
                if prev_ch not in _CHEM_MORPHEMES and next_ch not in _CHEM_MORPHEMES:
                    return smi, name, None
                idx = text.find(name, idx + 1)
        else:
            if re.search(r'(?<![a-z0-9-])' + re.escape(name) + r'(?![a-z0-9-])', lower):
                return smi, name, None

    # 3. Extract candidate unknown Chinese chemical noun span and try PubChem before refusing honestly
    cleaned = re.sub(
        r'(请帮我|帮我|请问|预测|计算|分析|生成|查看|指认|验证|一下|一下下|一个|这个|分子|化合物|的|在|中|里|和|与|及|还有|以及|氢谱|碳谱|磷谱|氟谱|硼谱|硅谱|核磁共振|核磁|化学位移|质子积分|积分|裂分|谱图|光谱|交叉峰|实测|峰位|峰表|谱)',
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


def parse_peaks_list(raw):
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, dict) and 'ppm' in item:
                out.append(float(item['ppm']))
            elif isinstance(item, dict) and 'shift_ppm' in item:
                out.append(float(item['shift_ppm']))
            else:
                out.append(float(item))
        return out
    if isinstance(raw, str):
        text = _normalize_text(raw)
        text = re.sub(r'^.*?(?:δ|delta)\s*', '', text, flags=re.I)
        stripped = re.sub(r'\([^)]*\)', ' ', text)
        nums = [float(x) for x in re.findall(r'-?\d+(?:\.\d+)?', stripped)]
        if nums:
            return nums
    return raw


class WarmWorkerPool:
    """Persistent JSON-line subprocess pool per interpreter to eliminate cold-start latency."""
    def __init__(self, cwd):
        self.cwd = cwd
        self._procs = {}
        self._locks = {}
        self._guard = threading.Lock()

    def _get_lock(self, key):
        with self._guard:
            if key not in self._locks:
                self._locks[key] = threading.Lock()
            return self._locks[key]

    def _spawn(self, python_exe):
        env = {**os.environ, 'PYTHONPATH': str(self.cwd / 'src') + os.pathsep + str(self.cwd),
               'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'}
        return subprocess.Popen(
            [python_exe, '-u', '-m', 'online_api.warm_worker'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, cwd=self.cwd, env=env,
        )

    def call(self, python_exe, module, inputs):
        pool_key = (python_exe, 'geo') if module == 'online_api.geometry' else python_exe
        lock = self._get_lock(pool_key)
        with lock:
            for attempt in range(2):
                proc = self._procs.get(pool_key)
                if proc is None or proc.poll() is not None:
                    proc = self._spawn(python_exe)
                    self._procs[pool_key] = proc
                try:
                    proc.stdin.write(json.dumps({'module': module, 'inputs': inputs}, allow_nan=False) + '\n')
                    proc.stdin.flush()
                    while True:
                        line = proc.stdout.readline()
                        if not line:
                            err = proc.stderr.read() if proc.stderr else ''
                            raise RuntimeError(f'Warm worker exited unexpectedly: {err[-600:]}')
                        if line.startswith('OMS_WARM_V1:'):
                            payload = json.loads(line[12:])
                            if not payload.get('ok'):
                                raise ValueError(payload.get('error', 'Model execution failed'))
                            return clean(payload['result'])
                except ValueError:
                    raise
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    self._procs.pop(pool_key, None)
                    if attempt == 1:
                        raise
MCP_TASKS = {'nmr.forward.1H', 'nmr.forward.13C', 'nmr.assignment',
             'vibrational.gap.ir_raman_hc', 'vibrational.generation.hc', 'vibrational.retrieval.hc',
             'ms.forward.glacier', 'ms.forward.iceberg', 'nmr.generation.hc', 'nmr.retrieval.hc.s2m'}
SOLUTION_TASKS = {f'nmr.forward.{n}' for n in ('31P', '19F', '11B', '29Si')}
MCP_TASKS |= SOLUTION_TASKS
MCP_TASKS |= {'vibrational.gap.ir','vibrational.gap.raman','vibrational.gap.ir_raman',
              'vibrational.retrieval','spectroscopy.reranking','spectroscopy.reranking.hc',
              'nmr.retrieval.h.s2m','nmr.retrieval.c.s2m','ms.annotation.mechfrag',
              'spectroscopy.qa','multispectral.spectrallm.generation','vibrational.retrieval.ir',
              'vibrational.retrieval.raman','nmr.solvent_transfer'}
LOCAL_TASKS = SOLUTION_TASKS | { 'vibrational.forward', 'nmr.hsqc.transpeaknet'}
TASKS = MCP_TASKS | LOCAL_TASKS
SYSTEM = """You are MindSpec (书生·析微), an expert molecular spectroscopy & organic chemistry AI agent connected to live MindSpec MCP spectroscopy tools.

Follow this clear 3-step Harness protocol:
1. Input & Molecule Recognition: Identify the molecule (resolve Chinese/English/IUPAC names to exact canonical SMILES) and/or experimental spectral peaks (¹H, ¹³C, HSQC, MS/MS, IR/Raman, solvent). Never guess a partial substructure (e.g. never treat terephthalic acid as benzene).
2. Task Recognition & Routing:
   - For peak assignment ('峰归属'/'峰位指认'), strictly distinguish two workflows:
     (a) User PROVIDED experimental peak list (`detected_peaks_ppm` non-empty): call ONLY `nmr.assignment` (nucleus='13C' for C peaks, '1H' for H peaks, or both `nmr.assignment(1H)` + `nmr.assignment(13C)` with split H/C peaks for C+H). Do NOT call `nmr.forward.*` redundantly.
     (b) User gave ONLY a molecule/SMILES WITHOUT experimental peaks (`detected_peaks_ppm` empty): FIRST call `nmr.forward.13C` (and/or `nmr.forward.1H`) to predict the peak list, and THEN pass the predicted `shift_ppm` / `prediction_ppm` values as `peaks_ppm` into `nmr.assignment(nucleus=...)` so the workflow runs forward prediction -> peak assignment.
     Never answer peak assignment purely from memory without calling tools!
   - For general chemistry questions (reaction mechanisms, physical properties, explaining chemical shifts, comparing functional groups, spectroscopic principles, or interpreting results): answer thoroughly, accurately, and naturally without forcing unnecessary tool calls.
3. Scientific Output:
   - Never invent numerical ppm shifts when a prediction tool is available; always ground predicted numbers in `spectra_predict` tool outputs.
   - Report ¹H shifts with proton integrals & multiplicity, ¹³C shifts with carbon types (CH3/CH2/CH/Cq), and atom indices when available.
   - Explain results clearly and concisely in the user's language (Chinese or English). Available NMR tasks: nmr.forward.1H, nmr.forward.13C, nmr.forward.11B, nmr.forward.29Si, nmr.forward.31P, nmr.forward.19F, nmr.assignment, nmr.hsqc.transpeaknet, nmr.solvent_transfer, nmr.verify.closed_loop.
"""


def clean(value):
    """Keep scientific outputs while removing local runtime paths."""
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()
                if key not in {'model_settings', 'model_config', 'python', 'root', 'models_root'}}
    if isinstance(value, (list, tuple)): return [clean(item) for item in value]
    if isinstance(value, str):
        return re.sub(r'/(?:mnt|tmp|root|home)/[^\s"\']+', lambda m: '<server>/' + Path(m.group()).name, value)
    return value


def public_inputs(inputs):
    """Normalize unified MindSpec inputs and keep runtime settings under server control."""
    if not isinstance(inputs, dict): raise ValueError('Model inputs must be an object')
    merged = dict(inputs)
    if '1H' in merged and 'peaks_ppm' not in merged and 'nmr_h' not in merged:
        merged['peaks_ppm'] = merged['1H']
    if '13C' in merged and 'peaks_ppm' not in merged and 'nmr_c' not in merged:
        merged['peaks_ppm'] = merged['13C']
    if 'hsqc' in merged and 'hsqc_peaks' not in merged:
        merged['hsqc_peaks'] = merged['hsqc']
    if 'molecule' in merged and 'smiles' not in merged:
        merged['smiles'] = merged['molecule']
    fields = {'smiles', 'nucleus', 'peaks_ppm', 'ir', 'raman', 'nmr_h', 'nmr_c', 'candidates',
              'adduct', 'collision_energy', 'instrument', 'precursor_mz', 'query',
              'source_solvent', 'target_solvent', 'source_ppm', 'solvent', 'hsqc_peaks', 'reference_profile',
              'mz','question','spectrum','method','estimate_missing_nmr','target_1h','target_13c','target_formula','target_protons','formula'}
    result = {key: value for key, value in merged.items() if key in fields}
    if 'smiles' in result and isinstance(result['smiles'], str):
        result['smiles'] = normalize_smiles(result['smiles'])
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
    for key in ('question','spectrum'):
        if key in result and (not isinstance(result[key],str) or not 0 < len(result[key]) <= 16384):
            raise ValueError(key + ' requires text of at most 16384 characters')
    for key in ('peaks_ppm', 'nmr_h', 'nmr_c', 'mz'):
        if key in result and (not isinstance(result[key], list) or len(result[key]) > 256):
            raise ValueError(key + ' supports at most 256 values')
    if 'candidates' in result:
        values = result['candidates']
        if not isinstance(values, list) or not 2 <= len(values) <= 32 or any(
                not isinstance(value, str) or not value or len(value) > 256 for value in values):
            raise ValueError('Supply 2–32 candidate SMILES, each at most 256 characters')
    for key in ('adduct', 'instrument', 'source_solvent', 'target_solvent', 'solvent'):
        if key in result and (not isinstance(result[key], str) or len(result[key]) > 64):
            raise ValueError(key + ' must be a short acquisition condition')
    if 'reference_profile' in result and result['reference_profile'] not in ('openspec', 'qm9s'):
        raise ValueError('Choose the openSpec or QM9S spectral convention')
    if 'source_ppm' in result and not finite_number(result['source_ppm']):
        raise ValueError('Source shift must be finite')
    if 'query' in result:
        result['query'] = nmr_query(result['query'])
    if 'hsqc_peaks' in result:
        peaks = result['hsqc_peaks']
        if not isinstance(peaks, list) or not 1 <= len(peaks) <= 256 or any(
                not isinstance(peak, list) or len(peak) != 2 or not all(finite_number(v) for v in peak)
                for peak in peaks):
            raise ValueError('Supply 1–256 HSQC cross-peaks as [13C ppm, 1H ppm] pairs')
    return result


def finite_number(value):
    return type(value) in (int, float) and -10000 <= value <= 10000 and math.isfinite(value)


def nmr_query(query):
    if not isinstance(query, dict):
        raise ValueError('NMR query must be an object')
    result = {}
    for nucleus in ('h_nmr', 'c_nmr'):
        records = query.get(nucleus, [])
        if not isinstance(records, list) or len(records) > 4:
            raise ValueError(f'{nucleus} accepts up to four NMR records')
        result[nucleus] = []
        for record in records:
            if not isinstance(record, dict):
                raise ValueError('Each NMR record must be an object')
            safe = {k: v for k, v in record.items() if k in ('chemical_shift', 'type', 'frequency', 'solvent')}
            if isinstance(safe.get('chemical_shift'), list):
                safe['chemical_shift'] = ', '.join(str(x) for x in safe['chemical_shift'])
            if not safe.get('chemical_shift') or any(not isinstance(v, str) or len(v) > 3000 for v in safe.values()):
                raise ValueError('Enter finite NMR peak text in chemical_shift')
            result[nucleus].append(safe)
    if 'formula' in query:
        value = query['formula']
        if not isinstance(value, str) or len(value) > 120:
            raise ValueError('Supply a short molecular formula')
        result['formula'] = value
    return result


def model_tool_message(result):
    """Summarize large scientific arrays without truncating a JSON document."""
    if isinstance(result, dict) and result.get('task') == 'nmr.assignment' and result.get('completed'):
        value = result['result']
        sites = value['sites']
        assignments = []
        for hit in value['assignments']:
            row = dict(hit)
            alternatives = row.pop('other_sites_within_tolerance')
            row['alternative_atom_index_groups'] = [sites[i]['atom_indices'] for i in alternatives]
            assignments.append(row)
        shown = {k: value[k] for k in ('atom_index_basis', 'tolerance_ppm', 'unmatched_peak_indices',
                                         'unmatched_sites', 'matched_fraction', 'accuracy_note')}
        shown.update(assignments=assignments, observed_peaks=len(assignments) + len(value['unmatched_peak_indices']))
        message = {'task': result['task'], 'completed': True, 'result': shown}
        encoded = json.dumps(message, ensure_ascii=False)
        if len(encoded) <= 20000: return encoded
        shown['matched_peaks'] = len(assignments)
        shown['assignments'] = [{k: v for k, v in row.items() if k != 'alternative_atom_index_groups'}
                                for row in assignments[:20]]
        shown['unmatched_site_count'] = len(shown.pop('unmatched_sites'))
        shown['preview_note'] = 'First 20 assignments at most; the complete rows and alternatives are in the tool trace.'
        return json.dumps(message, ensure_ascii=False)
    encoded = json.dumps(result, ensure_ascii=False)
    if len(encoded) <= 20000: return encoded
    value = result.get('result') or result
    shown = {key: value[key] for key in ('model', 'smiles', 'unit', 'adduct', 'instrument',
        'collision_energy', 'gap_ev', 'input_modalities', 'records', 'candidates', 'answer', 'matched') if key in value}
    if 'predicted_peaks' in value:
        peaks = value['predicted_peaks']
        shown['predicted_peak_count'] = len(peaks)
        shown['top20_predicted_peaks_by_intensity'] = sorted(peaks, key=lambda p: p[1], reverse=True)[:20]
    for key in ('ir', 'raman', 'wavenumber'):
        if key in value: shown[key + '_points'] = len(value[key])
    summary = {'completed': result.get('completed'), 'task': result.get('task'),
        'prediction_summary': shown, 'full_numerical_output': 'Available in the public tool trace and run download'}
    return json.dumps(summary, ensure_ascii=False)


class Service:
    def __init__(self, args, key):
        self.args, self.key = args, key
        self.db = sqlite3.connect(args.database, check_same_thread=False)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS runs(
          id TEXT PRIMARY KEY,payload TEXT,status TEXT,created REAL,result TEXT,error TEXT);
          CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,
          run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,type TEXT,data TEXT,created REAL);
          CREATE TABLE IF NOT EXISTS budgets(key TEXT PRIMARY KEY,used INTEGER);''')
        self.db.commit(); self.lock = threading.RLock(); self.ready = False
        self.db.execute("UPDATE runs SET status='failed',error='The worker restarted. Submit the request again.' WHERE status IN ('queued','running')")
        self.db.commit()
        self.loop = None; self.queue = None; self.tools = []
        self._warm_pool = WarmWorkerPool(ROOT)
        self._result_cache = OrderedDict()
        self._ephemeral_providers = {}
        self._live_stream = {}
        self._rsi_log_path = args.database.parent / 'rsi-trajectories.jsonl'
        self._cached_catalog = None
        self.enabled_tasks = TASKS.copy()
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
        return {
            'service': 'MindSpec tools',
            'brand': '书生·析微 · MindSpec',
            'version': '1.1',
            'connected': self.ready,
            'model': self.args.model if self.key else 'direct-harness (or BYOK)',
            'default_base_url': self.args.base_url,
            'default_model': self.args.model,
            'agent_available': True,
            'server_llm_configured': bool(self.key),
            'warm_workers': list(self._warm_pool._procs.keys()),
            'cache_entries': len(self._result_cache),
            'transport': 'MCP stdio + Warm Worker Pool',
            'tools': sorted(self.enabled_tasks),
            'rsi': self.rsi_summary(),
        }

    def submit(self, payload, client):
        if not self.ready: raise ValueError('The tool service is connecting. Try again shortly.')
        if not isinstance(payload, dict): raise ValueError('The request must be an object')
        ephemeral_provider = None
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
            payload = {'kind': 'agent', 'prompt': prompt.strip(), 'history': history}
        else:
            task, inputs = payload.get('task'), payload.get('inputs')
            if payload.get('kind') != 'tool' or not isinstance(task, str) or task not in self.enabled_tasks or not isinstance(inputs, dict):
                raise ValueError('Choose a supported tool and supply its inputs')
            payload = {'kind': 'tool', 'task': task, 'inputs': public_inputs(inputs)}
        with self.lock:
            waiting = self.db.execute("SELECT count(*) FROM runs WHERE status IN ('queued','running')").fetchone()[0]
            if waiting >= 12: raise ValueError('The computation queue is full. Please try again shortly.')
            bucket = hashlib.sha256(client.encode()).hexdigest() + ':' + str(int(time.time() // 3600))
            used = self.db.execute('SELECT used FROM budgets WHERE key=?', (bucket,)).fetchone()
            if used and used[0] >= 60: raise ValueError('The hourly demonstration limit has been reached. Please try again later.')
            daily = 'daily:' + str(int(time.time() // 86400))
            budgets = [(daily, 600)] + ([(daily + ':agent', 200)] if payload['kind'] == 'agent' else [])
            for key, limit in budgets:
                count = self.db.execute('SELECT used FROM budgets WHERE key=?', (key,)).fetchone()
                if count and count[0] >= limit: raise ValueError('The daily demonstration limit has been reached. Please try again tomorrow.')
            for key, _ in budgets:
                self.db.execute('INSERT INTO budgets VALUES (?,1) ON CONFLICT(key) DO UPDATE SET used=used+1', (key,))
            self.db.execute('INSERT INTO budgets VALUES (?,1) ON CONFLICT(key) DO UPDATE SET used=used+1', (bucket,))
            run_id = str(uuid.uuid4())
            self.db.execute("INSERT INTO runs VALUES (?,?,'queued',?,NULL,NULL)", (run_id, json.dumps(payload), time.time()))
            self.db.execute('DELETE FROM runs WHERE created<?', (time.time() - 86400,))
            self.db.commit()
        if ephemeral_provider is not None:
            self._ephemeral_providers[run_id] = ephemeral_provider
        asyncio.run_coroutine_threadsafe(self.queue.put((run_id, payload)), self.loop)
        return {'id': run_id, 'status': 'queued'}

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
        live = self._live_stream.get(run_id)
        if live is not None:
            out['live_stream'] = dict(live)
        return out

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
        if task == 'nmr.generation.hc' or task.startswith('nmr.retrieval.'):
            checkpoint = self.args.nmr_generation if task == 'nmr.generation.hc' else self.args.nmr_alignment
            return {'checkpoint': str(checkpoint), 'python': self.args.model_python, 'device': 'cpu'}
        return {'root': str(self.args.models_root if task.startswith('nmr.') else self.args.portable_root),
                'python': self.args.model_python if task.startswith('nmr.') else self.args.vibrational_python,
                'device': 'cpu'}

    @staticmethod
    def unpack(result):
        if result.structured_content is not None: return result.structured_content
        return json.loads(next(block.text for block in result.content if block.type == 'text'))

    async def call(self, session, run_id, name, arguments):
        if name not in {'spectra_tasks', 'spectra_datasets', 'spectra_validate', 'spectra_predict', 'spectra_verify_closed_loop'}:
            raise ValueError('Unknown MCP tool')
        fields = {'spectra_tasks': set(), 'spectra_datasets': {'name'},
                  'spectra_validate': {'task', 'inputs'}, 'spectra_predict': {'task', 'inputs', 'repeats'},
                  'spectra_verify_closed_loop': {'smiles', 'target_1h', 'target_13c', 'target_formula', 'target_protons', 'solvent'}}
        arguments = {key: value for key, value in arguments.items() if key in fields[name]}
        task = arguments.get('task')
        visible = {k: v for k, v in arguments.items() if k != 'model_settings'}
        token = str(uuid.uuid4())
        self.event(run_id, 'tool_start', {'id': token, 'name': name, 'args': visible})
        start = time.monotonic()
        if name in {'spectra_validate', 'spectra_predict'}:
            arguments['inputs'] = public_inputs(arguments.get('inputs'))
            arguments['model_settings'] = self.settings(task)
            if name == 'spectra_predict': arguments['repeats'] = 1
        result = self.unpack(await session.call_tool(name, arguments))
        if name in {'spectra_tasks', 'spectra_datasets'} and isinstance(result, dict) and isinstance(result.get('result'), list):
            result = result['result']
        if name == 'spectra_tasks': result = [row for row in result if row['task'] in MCP_TASKS and row['task'] in self.enabled_tasks]
        if name == 'spectra_predict' and not result.get('completed'):
            raise ValueError(result.get('calls', [{}])[-1].get('error', 'Model execution failed'))
        result = clean(result)
        self.event(run_id, 'tool_end', {'id': token, 'name': name, 'result': result, 'elapsed_seconds': time.monotonic() - start})
        return result

    def completion(self, messages, tools, provider=None):
        api_key = (provider or {}).get('api_key') or self.key
        base_url = (provider or {}).get('base_url') or self.args.base_url
        model = (provider or {}).get('model') or self.args.model
        body = {'model': model, 'messages': messages, 'tools': tools,
                'max_tokens': 2400, 'temperature': 0.2, 'stream': False}
        request = urllib.request.Request(base_url.rstrip('/') + '/chat/completions',
            data=json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + api_key,
                'Content-Type': 'application/json', 'User-Agent': 'MindSpec/1.0'})
        with urllib.request.urlopen(request, timeout=120) as response: return json.load(response)

    def completion_stream(self, run_id, messages, tools, provider=None, step=1):
        '''Stream DeepSeek / OpenAI SSE tokens (reasoning_content + content + tool_calls) live into self._live_stream[run_id].'''
        api_key = (provider or {}).get('api_key') or self.key
        base_url = (provider or {}).get('base_url') or self.args.base_url
        model = (provider or {}).get('model') or self.args.model
        body = {'model': model, 'messages': messages, 'tools': tools,
                'max_tokens': 2400, 'temperature': 0.2, 'stream': True}
        request = urllib.request.Request(
            base_url.rstrip('/') + '/chat/completions',
            data=json.dumps(body).encode(),
            headers={
                'Authorization': 'Bearer ' + api_key,
                'Content-Type': 'application/json',
                'Accept': 'text/event-stream',
                'User-Agent': 'MindSpec/1.0',
            },
        )
        reasoning_parts = []
        content_parts = []
        tool_calls_map = {}
        usage = {}
        self._live_stream[run_id] = {'step': step, 'model': model, 'reasoning': '', 'content': '', 'streaming': True}
        with urllib.request.urlopen(request, timeout=150) as response:
            ctype = (response.headers.get('Content-Type') or '').lower()
            if 'application/json' in ctype and 'event-stream' not in ctype:
                data = json.load(response)
                msg = (data.get('choices') or [{}])[0].get('message') or {}
                self._live_stream[run_id] = {
                    'step': step, 'model': model,
                    'reasoning': msg.get('reasoning_content') or '',
                    'content': msg.get('content') or '',
                    'streaming': False,
                }
                return data
            for raw_line in response:
                line = raw_line.decode('utf-8', 'replace').strip()
                if not line or line.startswith(':'):
                    continue
                if line.startswith('data:'):
                    payload_str = line[5:].strip()
                    if payload_str == '[DONE]':
                        break
                    try:
                        chunk = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk.get('usage'), dict):
                        usage = chunk['usage']
                    choices = chunk.get('choices') or []
                    if not choices:
                        continue
                    delta = choices[0].get('delta') or {}
                    rc = delta.get('reasoning_content') or delta.get('reasoning') or ''
                    if rc:
                        reasoning_parts.append(rc)
                    ct = delta.get('content') or ''
                    if ct:
                        content_parts.append(ct)
                    for tc in (delta.get('tool_calls') or []):
                        idx = int(tc.get('index', 0))
                        slot = tool_calls_map.setdefault(idx, {
                            'id': tc.get('id') or f'call_{step}_{idx}',
                            'type': 'function',
                            'function': {'name': '', 'arguments': ''},
                        })
                        if tc.get('id'):
                            slot['id'] = tc['id']
                        fn = tc.get('function') or {}
                        if fn.get('name'):
                            slot['function']['name'] += fn['name']
                        if fn.get('arguments'):
                            slot['function']['arguments'] += fn['arguments']
                    self._live_stream[run_id] = {
                        'step': step,
                        'model': model,
                        'reasoning': ''.join(reasoning_parts),
                        'content': ''.join(content_parts),
                        'streaming': True,
                    }
        final_reasoning = ''.join(reasoning_parts)
        final_content = ''.join(content_parts)
        final_calls = [tool_calls_map[k] for k in sorted(tool_calls_map)]
        self._live_stream[run_id] = {
            'step': step, 'model': model,
            'reasoning': final_reasoning,
            'content': final_content,
            'streaming': False,
        }
        msg_out = {'role': 'assistant', 'content': final_content}
        if final_reasoning:
            msg_out['reasoning_content'] = final_reasoning
        if final_calls:
            msg_out['tool_calls'] = final_calls
        return {'choices': [{'message': msg_out}], 'usage': usage}

    def _analyze_harness_input(self, run_id, prompt, has_llm=False):
        '''Explicit 2-Step Harness pre-analysis: Step 1 Input/Molecule/Spectrum Recognition -> Step 2 Task Planning.'''
        text = _normalize_text(prompt)
        lower = text.lower()
        is_zh = any('\u4e00' <= ch <= '\u9fff' for ch in text)
        embedded = None
        m_json = re.search(r'\{[\s\S]*\}', text)
        if m_json:
            try:
                embedded = json.loads(m_json.group(0))
            except Exception:
                embedded = None

        smiles, mol_label, unresolved = _extract_molecule_from_prompt(text, embedded)
        solvent = (embedded or {}).get('solvent')
        if not solvent:
            for sv in ('CDCl3', 'DMSO-d6', 'CD3OD', 'D2O', 'acetone-d6', 'C6D6', 'pyridine-d5'):
                if sv.lower() in lower:
                    solvent = sv
                    break

        peaks_ppm = (embedded or {}).get('peaks_ppm')
        if peaks_ppm is None and ('指认' in text or '归属' in text or 'assign' in lower or '验证' in text or 'verify' in lower or 'ppm' in lower):
            cleaned_for_peaks = re.sub(r'(?i)\b(?:1h|13c|31p|19f|11b|29si|15n|2d|1d)\b', ' ', text)
            cleaned_for_peaks = re.sub(r'[A-Za-z][A-Za-z0-9()=#\[\]@+\-]{2,}', ' ', cleaned_for_peaks)
            nums = parse_peaks_list(cleaned_for_peaks)
            if isinstance(nums, list) and len(nums) >= 2:
                peaks_ppm = nums

        # Emit Stage 1: Input & Molecule / Spectrum Recognition
        planned = []
        # Structure elucidation ('解谱') via NMR retrieval when candidates + peaks are supplied
        wants_elucidate = any(k in lower for k in ('解谱', '反推', '检索结构', '鉴定结构', '候选排序', 'elucidat', 'retriev', 'identify structure'))
        if wants_elucidate and isinstance(embedded, dict) and embedded.get('candidates'):
            cands = embedded['candidates']
            q_obj = embedded.get('query') or {}
            if not q_obj:
                if embedded.get('1H') or embedded.get('nmr_h'):
                    q_obj['h_nmr'] = [{'chemical_shift': ', '.join(str(x) for x in parse_peaks_list(embedded.get('1H') or embedded.get('nmr_h')))}]
                if embedded.get('13C') or embedded.get('nmr_c'):
                    q_obj['c_nmr'] = [{'chemical_shift': ', '.join(str(x) for x in parse_peaks_list(embedded.get('13C') or embedded.get('nmr_c')))}]
            if q_obj.get('h_nmr') and q_obj.get('c_nmr'):
                planned.append(('nmr.retrieval.hc.s2m', {'query': q_obj, 'candidates': cands}))
            elif q_obj.get('h_nmr'):
                planned.append(('nmr.retrieval.h.s2m', {'query': q_obj, 'candidates': cands}))
            elif q_obj.get('c_nmr'):
                planned.append(('nmr.retrieval.c.s2m', {'query': q_obj, 'candidates': cands}))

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

        self.event(run_id, 'harness_stage', {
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
        })

        # Stage 2: Task Recognition & Planning (preserve any retrieval tasks already planned above)
        base_in = {'smiles': smiles, **({'solvent': solvent} if solvent else {})} if smiles else {}

        wants_hsqc = 'hsqc' in lower
        asks_assign_kw = ('指认' in text or '归属' in text or 'assign' in lower)
        wants_assign = asks_assign_kw and bool(peaks_ppm)
        wants_verify = ('rsi' in lower or '闭环' in text or '验证' in text or 'verify' in lower) and bool(peaks_ppm)
        wants_1h = bool(re.search(r'(?:1h|¹h|氢谱|氢峰|质子谱|(?<![a-z0-9])h\s*(?:谱|峰)|积分|integral)', lower))
        wants_13c = bool(re.search(r'(?:13c|¹³c|碳谱|碳峰|(?<![a-z0-9])c\s*(?:谱|峰))', lower))
        wants_31p = bool(re.search(r'(?:31p|³¹p|磷谱|磷峰|(?<![a-z0-9])p\s*(?:谱|峰))', lower))
        wants_19f = bool(re.search(r'(?:19f|¹⁹f|氟谱|氟峰|(?<![a-z0-9])f\s*(?:谱|峰))', lower))
        wants_11b = bool(re.search(r'(?:11b|¹¹b|硼谱)', lower))
        wants_29si = bool(re.search(r'(?:29si|²⁹si|硅谱)', lower))
        wants_any_spec = any([wants_hsqc, asks_assign_kw, wants_verify, wants_1h, wants_13c, wants_31p, wants_19f, wants_11b, wants_29si, 'nmr' in lower, '核磁' in text, '峰位' in text, '谱峰' in text, '预测' in text, 'predict' in lower])

        if smiles:
            if wants_verify:
                planned.append(('nmr.verify.closed_loop', {**base_in, 'target_1h': peaks_ppm}))
            if wants_hsqc:
                h_in = {'smiles': smiles, 'solvent': solvent or 'CDCl3'}
                if (embedded or {}).get('hsqc_peaks'):
                    h_in['hsqc_peaks'] = embedded['hsqc_peaks']
                planned.append(('nmr.hsqc.transpeaknet', h_in))
            if wants_assign:
                # Case B: User supplied experimental peaks -> direct nmr.assignment ONLY (no redundant forward)
                if wants_1h and wants_13c:
                    h_pks = [p for p in peaks_ppm if p <= 16.0]
                    c_pks = [p for p in peaks_ppm if p > 16.0]
                    planned.append(('nmr.assignment', {**base_in, 'nucleus': '1H', 'peaks_ppm': h_pks or peaks_ppm}))
                    planned.append(('nmr.assignment', {**base_in, 'nucleus': '13C', 'peaks_ppm': c_pks or peaks_ppm}))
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
            if wants_31p:
                planned.append(('nmr.forward.31P', dict(base_in)))
            if wants_19f:
                planned.append(('nmr.forward.19F', dict(base_in)))
            if wants_11b:
                planned.append(('nmr.forward.11B', dict(base_in)))
            if wants_29si:
                planned.append(('nmr.forward.29Si', dict(base_in)))
            if not planned and wants_any_spec:
                planned.append(('nmr.forward.1H', dict(base_in)))
                planned.append(('nmr.forward.13C', dict(base_in)))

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
            plan_summary = f"规划 {len(task_names)} 项 MCP 工具 ({', '.join(task_names)}) + DeepSeek 解读" if is_zh else f"Planned {len(task_names)} MCP tool(s) ({', '.join(task_names)}) + LLM synthesis"
        elif task_names:
            mode = 'spectroscopy_tools'
            plan_summary = f"规划执行 {', '.join(task_names)}" if is_zh else f"Planned tools: {', '.join(task_names)}"
        elif has_llm:
            mode = 'general_qa'
            plan_summary = "通用化学推理 / 由 DeepSeek 动态决定是否调用 MCP 工具" if is_zh else "General chemistry reasoning (LLM decides tool calls dynamically)"
        else:
            mode = 'needs_llm_or_smiles'
            plan_summary = "需补充 SMILES 或配置 DeepSeek API 开启通用化学问答" if is_zh else "Needs SMILES or LLM API key for general chemistry Q&A"

        self.event(run_id, 'harness_stage', {
            'step': 2,
            'key': 'task_planning',
            'title': '任务识别与规划' if is_zh else 'Task Recognition & Planning',
            'status': 'done',
            'mode': mode,
            'tasks': task_names,
            'summary': plan_summary,
        })

        chain_assign = bool(asks_assign_kw and not peaks_ppm)
        return {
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
            'chain_assign': chain_assign,
        }

    async def _direct_harness_fallback(self, session, run_id, prompt):
        '''Execute planned multi-task MindSpec tools directly with transparent 2-step Harness stage events.'''
        info = self._analyze_harness_input(run_id, prompt, has_llm=False)
        is_zh = info['is_zh']
        smiles, mol_label, unresolved = info['smiles'], info['mol_label'], info['unresolved']
        unique_plan = info['plan']

        if unresolved and not smiles:
            msg = (
                f"暂未能将「**{unresolved}**」直接解析为标准 SMILES（为避免化学误判，系统不会将其截断为子结构）。\n"
                f"- 请直接粘贴该分子的 **SMILES**（或英文 IUPAC 名称）；\n"
                f"- 或点击右上角 **「⚙ API 设置」** 填入你的 DeepSeek / OpenAI 兼容 API Key，启用大模型自动解析分子名并支持通用化学问答。"
                if is_zh else
                f"Could not unambiguously resolve **{unresolved}** to a SMILES. Supply its SMILES or configure an LLM key in API Settings."
            )
            self.event(run_id, 'answer', {'content': msg})
            return {'answer': msg, 'model': 'MindSpec Direct Harness', 'transport': 'MCP stdio + Warm Worker'}

        if not unique_plan:
            msg = (
                '当前未配置 DeepSeek API Key，处于 **MindSpec 谱学工具直连模式**。\n'
                '- 谱学预测可直接输入分子名/SMILES 与谱种，例如：`预测苯甲酸的 C 谱和 H 谱`、`预测对苯二甲酸的 13C`、`预测布洛芬的 1H 氢谱和积分`；\n'
                '- 如需进行 **通用化学问答、机理解释、复杂名称自动解析与完整实时思考流**，请点击右上角 **「⚙ API 设置」** 填入你的 DeepSeek / hapiopen.cc API Key。'
                if is_zh else
                'Running in MindSpec Direct Tool mode (no LLM key configured). Ask for a molecule spectrum (e.g. "Predict 1H and 13C NMR of benzoic acid"), or enter your DeepSeek/OpenAI API key in API Settings for general chemistry Q&A and real-time streaming reasoning.'
            )
            self.event(run_id, 'answer', {'content': msg})
            return {'answer': msg, 'model': 'MindSpec Direct Harness', 'transport': 'MCP stdio + Warm Worker'}

        header_mol = f"{mol_label} (`{smiles}`)" if (mol_label and mol_label != smiles) else f"`{smiles}`"
        all_lines = []
        all_results = []
        for task, t_inputs in unique_plan:
            try:
                result = await self.tool(session, run_id, {'task': task, 'inputs': public_inputs(t_inputs)})
            except Exception as err:
                err_msg = str(err)
                all_lines.append(
                    f"**{header_mol} · `{task}` 未能生成信号**：{err_msg}"
                    if is_zh else
                    f"**{header_mol} · `{task}` unavailable**: {err_msg}"
                )
                all_lines.append("")
                continue
            val = result.get('result') if isinstance(result, dict) and 'result' in result else result
            all_results.append(val)
            if task == 'nmr.forward.1H' and isinstance(val, dict) and val.get('records'):
                rec = val['records'][0]
                all_lines.append(
                    f"**{header_mol} · ¹H NMR 氢谱**（共 {rec.get('total_protons', '?')}H）："
                    if is_zh else
                    f"**{header_mol} · ¹H NMR** (total {rec.get('total_protons', '?')}H):"
                )
                for pk in rec.get('peaks', []):
                    all_lines.append(
                        f"- δ **{pk['shift_ppm']:.3f} ppm** · 积分 **{pk.get('integral_label', '')}** · 裂分 `{pk.get('multiplicity', '')}` · 原子 `{pk['atom_indices']}`"
                    )
            elif task == 'nmr.forward.13C' and isinstance(val, dict) and val.get('records'):
                rec = val['records'][0]
                all_lines.append(f"**{header_mol} · ¹³C NMR 碳谱**：" if is_zh else f"**{header_mol} · ¹³C NMR**:")
                for pk in rec.get('peaks', []):
                    ctype = f" · 类型 `{pk['multiplicity']}`" if pk.get('multiplicity') else ''
                    all_lines.append(f"- δ **{pk['shift_ppm']:.2f} ppm**{ctype} · 原子 `{pk['atom_indices']}`")
            elif task == 'nmr.verify.closed_loop' and isinstance(val, dict):
                all_lines.append(f"**{header_mol} · RSI 物理闭环验证**：Reward **{val.get('reward', 0):.3f}** (`{'PASS' if val.get('passed') else 'REFINE'}`)")
                for d in (val.get('diagnostics') or []):
                    all_lines.append(f"- {d}")
            elif task.startswith('nmr.forward.') and isinstance(val, dict) and val.get('records'):
                nuc = task.rsplit('.', 1)[1]
                rec = val['records'][0]
                all_lines.append(f"**{header_mol} · {nuc} NMR**：")
                for pk in rec.get('peaks', rec.get('sites', [])):
                    all_lines.append(f"- δ **{pk['shift_ppm']:.2f} ppm** · 原子 `{pk.get('atom_indices', pk.get('atom_index'))}`")
            elif task == 'nmr.hsqc.transpeaknet' and isinstance(val, dict):
                preds = val.get('hsqc_predicted', [])
                all_lines.append(
                    f"**{header_mol} · ¹H–¹³C HSQC**（溶剂 {val.get('solvent')}，共 {len(preds)} 组交叉峰）："
                    if is_zh else
                    f"**{header_mol} · ¹H–¹³C HSQC** ({val.get('solvent')}, {len(preds)} cross-peaks):"
                )
                for item in preds[:16]:
                    all_lines.append(f"- C{item['carbon_atom_index']}: ¹³C **{item['ppm'][0]:.2f} ppm**, ¹H **{item['ppm'][1]:.3f} ppm**")
            elif task.startswith('nmr.retrieval.') and isinstance(val, dict):
                ranked = val.get('rankings') or val.get('candidates') or (val.get('records') or [{}])[0].get('rankings') or []
                all_lines.append(
                    f"**NMR 检索解谱（`{task}`）结果**（共对 {len(ranked)} 个候选分子按谱图匹配度排序）："
                    if is_zh else
                    f"**NMR Structure Retrieval (`{task}`)** (ranked {len(ranked)} candidates):"
                )
                for idx_r, cand in enumerate(ranked[:5], 1):
                    c_smi = cand.get('smiles', cand) if isinstance(cand, dict) else str(cand)
                    c_sc = cand.get('score', cand.get('similarity')) if isinstance(cand, dict) else None
                    sc_txt = f" · 匹配分 **{float(c_sc):.4f}**" if c_sc is not None else ""
                    all_lines.append(f"- 第 {idx_r} 名：`{c_smi}`{sc_txt}")
            elif task == 'nmr.assignment' and isinstance(val, dict):
                rows = val.get('assignments', [])
                all_lines.append(f"**{header_mol} · 峰位指认**（匹配 {len(rows)} 峰）：" if is_zh else f"**{header_mol} · Peak Assignment** ({len(rows)} matched):")
                for r in rows[:20]:
                    all_lines.append(f"- 实测 **{r['observed_ppm']:.2f} ppm** → 预测 {r['predicted_ppm']:.2f} ppm (原子 `{r['atom_indices']}`)")
            else:
                all_lines.append(f"已完成 `{task}` 推理，详见下方谱图与工具调用轨迹。")
            # Case A auto-chain in direct mode: forward predicted peaks -> nmr.assignment
            if info.get('chain_assign') and task in ('nmr.forward.1H', 'nmr.forward.13C') and isinstance(val, dict):
                nuc_c = '1H' if task.endswith('.1H') else '13C'
                recs_c = val.get('records') or []
                pred_pks = [float(pk['shift_ppm']) for pk in (recs_c[0].get('peaks') or []) if isinstance(pk, dict) and 'shift_ppm' in pk] if recs_c else []
                if not pred_pks and isinstance(val.get('prediction_ppm'), list):
                    pred_pks = [float(x) for x in val['prediction_ppm']]
                if pred_pks:
                    try:
                        a_in = {'smiles': smiles, 'nucleus': nuc_c, 'peaks_ppm': pred_pks, **({'solvent': solvent} if solvent else {})}
                        a_res = await self.tool(session, run_id, {'task': 'nmr.assignment', 'inputs': public_inputs(a_in)})
                        a_val = a_res.get('result') if isinstance(a_res, dict) and 'result' in a_res else a_res
                        all_results.append(a_val)
                        a_rows = a_val.get('assignments', []) if isinstance(a_val, dict) else []
                        all_lines.append(
                            f"**{header_mol} · {nuc_c} 预测峰位自动归属**（由 `{task}` 串联 `nmr.assignment`，匹配 {len(a_rows)} 峰）："
                            if is_zh else
                            f"**{header_mol} · {nuc_c} Auto-Assignment** (chained `{task}` → `nmr.assignment`, {len(a_rows)} matched):"
                        )
                        for r in a_rows[:20]:
                            all_lines.append(f"- 预测峰 **{r['observed_ppm']:.2f} ppm** → 位点预测 {r['predicted_ppm']:.2f} ppm (原子 `{r['atom_indices']}`)")
                    except Exception:
                        pass
            all_lines.append("")

        answer_text = '\n'.join(all_lines).strip()
        self.event(run_id, 'answer', {'content': answer_text})
        return {
            'answer': answer_text,
            'result': all_results[0] if all_results else None,
            'results': all_results,
            'tasks': [t for t, _ in unique_plan],
            'task': unique_plan[0][0] if unique_plan else None,
            'model': 'MindSpec Direct Harness',
            'transport': 'MCP stdio + Warm Worker',
        }

    async def agent(self, session, run_id, payload):
        provider = self._ephemeral_providers.pop(run_id, None)
        effective_key = (provider or {}).get('api_key') or self.key
        effective_model = (provider or {}).get('model') or self.args.model
        if not effective_key:
            return await self._direct_harness_fallback(session, run_id, payload['prompt'])

        # Explicit 2-step Pre-Harness stage events visible live in UI!
        info = self._analyze_harness_input(run_id, payload['prompt'], has_llm=True)

        self.event(run_id, 'status', {'stage': 'connecting', 'label': 'Connecting DeepSeek API and MCP tools'})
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

        pre_hint = {
            'recognized_molecule': info['mol_label'],
            'recognized_smiles': info['smiles'],
            'recognized_solvent': info['solvent'],
            'detected_peaks_ppm': info['peaks_ppm'],
            'suggested_tasks': [t for t, _ in info['plan']],
            'suggested_calls': [{'task': t, 'inputs': inp} for t, inp in info['plan']],
            'assignment_workflow': (
                'predict_then_assign' if info.get('chain_assign')
                else ('direct_assignment_only' if (info.get('asks_assign') and info['peaks_ppm']) else 'standard')
            ),
            'chain_assignment_after_forward': bool(info.get('chain_assign')),
            'mode': info['mode'],
        }
        messages = [
            {'role': 'system', 'content': SYSTEM},
            {'role': 'system', 'content': 'Pre-Harness analysis: follow assignment_workflow strictly — if direct_assignment_only, call ONLY nmr.assignment (do NOT call nmr.forward.*); if predict_then_assign, call nmr.forward.* FIRST then pass predicted peaks into nmr.assignment: ' + json.dumps(pre_hint, ensure_ascii=False)},
            {'role': 'system', 'content': 'Currently available MCP tasks: ' + json.dumps(self._cached_catalog, ensure_ascii=False)},
        ]
        for turn in payload.get('history') or []:
            messages.append({'role': turn['role'], 'content': turn['content']})
        messages.append({'role': 'user', 'content': payload['prompt']})

        usage = []
        all_tool_results = []
        all_reasoning = []
        try:
            for step in range(6):
                self.event(run_id, 'status', {'stage': 'model', 'label': f'{effective_model} is thinking & streaming…', 'step': step + 1})
                try:
                    answer = await asyncio.to_thread(self.completion_stream, run_id, messages, definitions, provider, step + 1)
                except Exception as exc:
                    msg = str(exc)
                    if effective_key:
                        msg = msg.replace(effective_key, '[redacted]')
                    raise ValueError(f'Model API error ({effective_model}): {msg[:400]}')
                usage.append(answer.get('usage', {}))
                message = answer['choices'][0]['message']
                rc = (message.get('reasoning_content') or '').strip()
                if rc:
                    all_reasoning.append(rc)
                calls = message.get('tool_calls') or []
                public = {'role': 'assistant', 'content': message.get('content') or ''}
                if calls: public['tool_calls'] = calls
                messages.append(public)
                if not calls:
                    text = public['content'].strip()
                    if not text: raise ValueError('The model did not return an answer')
                    self.event(run_id, 'answer', {'content': text})
                    out = {
                        'answer': text,
                        'reasoning': '\n\n'.join(all_reasoning),
                        'model': effective_model,
                        'usage': usage,
                        'transport': 'MCP stdio + Warm Worker + SSE Stream',
                    }
                    if all_tool_results:
                        out['result'] = all_tool_results[0]
                        out['results'] = all_tool_results
                    return out
                if len(calls) > 6: raise ValueError('Too many tool requests in one step')
                for part in calls:
                    name = part['function']['name']
                    arguments = json.loads(part['function']['arguments'] or '{}')
                    try:
                        if name == 'spectra_verify_closed_loop':
                            res = await self.tool(session, run_id, {'task': 'nmr.verify.closed_loop', 'inputs': public_inputs(arguments)})
                            all_tool_results.append(res)
                            result = {'completed': True, 'task': 'nmr.verify.closed_loop', 'result': res}
                        elif name == 'spectra_predict' and arguments.get('task') in (LOCAL_TASKS | {'nmr.forward.1H', 'nmr.forward.13C', 'nmr.verify.closed_loop'}):
                            res = await self.tool(session, run_id, {'task': arguments['task'], 'inputs': public_inputs(arguments.get('inputs') or {})})
                            all_tool_results.append(res)
                            result = {'completed': True, 'task': arguments['task'], 'result': res}
                        else:
                            result = await self.call(session, run_id, name, arguments)
                            if name == 'spectra_predict' and isinstance(result, dict):
                                val = result.get('result') or result
                                all_tool_results.append(val)
                    except (ValueError, KeyError, TypeError) as error:
                        result = {'error': str(error), 'available_tasks': sorted(TASKS & self.enabled_tasks)}
                        self.event(run_id, 'tool_error', {'name': name, 'error': str(error)})
                    encoded = model_tool_message(result)
                    messages.append({'role': 'tool', 'tool_call_id': part['id'], 'content': encoded})
            raise ValueError('The agent reached its step limit. Try a smaller question.')
        finally:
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

    async def tool(self, session, run_id, payload):
        task, inputs = payload['task'], payload['inputs']
        cache_key = hashlib.sha256(json.dumps({'task': task, 'inputs': inputs}, sort_keys=True, allow_nan=False).encode()).hexdigest()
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
            token = str(uuid.uuid4())
            self.event(run_id, 'tool_start', {'id': token, 'name': task, 'args': inputs})
            start = time.monotonic()
            if peak_dir:
                if not inputs.get('smiles'):
                    raise ValueError('Enter a molecular SMILES')
                req = dict(model_dir=str(peak_dir), nucleus=task.rsplit('.', 1)[1], smiles=inputs['smiles'], solvent=inputs.get('solvent'))
                result = await asyncio.to_thread(self.local_worker, 'online_api.peak_spectrum', req, self.args.solution_python)
            elif task in SOLUTION_TASKS:
                result = await asyncio.to_thread(self.solution_shifts, task, inputs)
            else:
                adapter = {'vibrational.forward': self.geometry,
                           'nmr.hsqc.transpeaknet': self.transpeaknet}[task]
                result = await asyncio.to_thread(adapter, inputs)
            self._cache_put(cache_key, result)
            self.event(run_id, 'tool_end', {'id': token, 'name': task, 'result': result, 'elapsed_seconds': time.monotonic() - start})
            return result
        valid = await self.call(session, run_id, 'spectra_validate', {'task': task, 'inputs': inputs})
        if not valid.get('valid'): raise ValueError(valid.get('error', 'Invalid model input'))
        result = await self.call(session, run_id, 'spectra_predict', {'task': task, 'inputs': inputs})
        self._cache_put(cache_key, result)
        return result

    def geometry(self, inputs):
        return self.local_worker('online_api.geometry', {'smiles': inputs['smiles'], 'root': str(self.args.portable_root),
            'reference_profile': inputs.get('reference_profile', 'openspec')})

    def transpeaknet(self, inputs):
        return self.local_worker('online_api.transpeaknet',
                                 {**inputs, 'source': str(self.args.transpeaknet_source)})

    def solution_shifts(self, task, inputs):
        if not inputs.get('smiles'):
            raise ValueError('Enter a SMILES containing the selected nucleus')
        return self.local_worker('online_api.phosphorus',
                                 {'model_dir': str(self.solution_models[task]), 'nucleus': task.rsplit('.', 1)[1], 'smiles': inputs['smiles'],
                                  'solvent': inputs.get('solvent') or None}, python=self.args.solution_python)

    def local_worker(self, module, inputs, python=None):
        exe = python or self.args.vibrational_python
        try:
            return self._warm_pool.call(exe, module, inputs)
        except ValueError:
            raise
        except Exception:
            process = subprocess.run([exe, '-m', module],
                input=json.dumps(inputs),
                capture_output=True, text=True, cwd=ROOT, timeout=600,
                env={**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'})
            if process.returncode: raise ValueError('Model execution failed: ' + process.stderr[-1000:])
            line = next(line[14:] for line in reversed(process.stdout.splitlines()) if line.startswith('OMS_RESULT_V1:'))
            return clean(json.loads(line))

    async def run(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        self.loop = asyncio.get_running_loop(); self.queue = asyncio.Queue()
        parameters = StdioServerParameters(command=sys.executable, args=['-m', 'openmolspec.mcp'],
            env={**os.environ, 'PYTHONPATH': str(ROOT / 'src') + os.pathsep + str(ROOT),
                 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'})
        async with stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=600) as session:
                await session.initialize(); self.ready = True
                print('MindSpec MCP + Warm Worker Pool connected; service ready.', flush=True)
                async def _prewarm_models():
                    for _nuc, _dir in (
                        ('1H', self.peak_root / '1H' if self.peak_root else None),
                        ('13C', self.assignment_root / '13C-assigned' if self.assignment_root else None),
                    ):
                        if _dir and (_dir / 'model.json').is_file():
                            try:
                                await asyncio.to_thread(
                                    self.local_worker,
                                    'online_api.peak_spectrum',
                                    dict(model_dir=str(_dir.resolve()), nucleus=_nuc, smiles='CCO', solvent='CDCl3'),
                                    self.args.solution_python,
                                )
                                print(f'Prewarmed MindSpec {_nuc} warm worker.', flush=True)
                            except Exception as _e:
                                print(f'Prewarm {_nuc} skipped: {_e}', flush=True)
                asyncio.create_task(_prewarm_models())
                async def _worker_loop():
                    while True:
                        run_id, payload = await self.queue.get()
                        with self.lock:
                            self.db.execute("UPDATE runs SET status='running' WHERE id=?", (run_id,)); self.db.commit()
                        try:
                            coro = self.agent(session, run_id, payload) if payload['kind'] == 'agent' else self.tool(session, run_id, payload)
                            result = await asyncio.wait_for(coro, timeout=180.0)
                            with self.lock:
                                self.db.execute("UPDATE runs SET status='completed',result=? WHERE id=?", (json.dumps(clean(result), ensure_ascii=False, allow_nan=False), run_id)); self.db.commit()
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
                await asyncio.gather(*[asyncio.create_task(_worker_loop()) for _ in range(4)])


def handler(service):
    class API(BaseHTTPRequestHandler):
        def reply(self, value, status=200):
            data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status); self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data))); self.send_header('Cache-Control', 'no-store')
            origin = self.headers.get('Origin', '')
            if origin in ORIGINS: self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type,X-OMS-Client')
            self.end_headers(); self.wfile.write(data)

        def do_OPTIONS(self): self.reply({}, 200)

        def do_GET(self):
            path = self.path.split('?', 1)[0]
            if path in {'/', '/api/status', '/api/health'}: return self.reply(service.status())
            if path == '/api/rsi/status': return self.reply(service.rsi_summary(), 200)
            match = re.fullmatch(r'/api/runs/([a-f0-9-]{36})', path)
            if match:
                result = service.get(match[1])
                return self.reply(result if result else {'error': 'Run not found'}, 200 if result else 404)
            self.reply({'error': 'Route not found'}, 404)

        def do_POST(self):
            from online_api.spectrum_library import LibraryUnavailable, resolve
            if self.path not in ('/api/runs', '/api/spectra/resolve', '/api/rsi/discover'): return self.reply({'error': 'Route not found'}, 404)
            if self.headers.get('Origin') not in ORIGINS: return self.reply({'error': 'Open this tool from the MindSpec website'}, 403)
            try: length = int(self.headers.get('Content-Length', '0'))
            except ValueError: return self.reply({'error': 'Invalid request length'}, 400)
            if not 0 < length <= 180000: return self.reply({'error': 'Request is too large'}, 413)
            try:
                payload = json.loads(self.rfile.read(length))
                client = self.headers.get('CF-Connecting-IP') or self.client_address[0]
                if self.path == '/api/spectra/resolve':
                    result, status = resolve(service, payload, client)
                    return self.reply(result, status)
                if self.path == '/api/rsi/discover':
                    if not isinstance(payload, dict):
                        raise ValueError('JSON object required')
                    mode = str(payload.get('mode') or 'blind_rdkit').strip().lower()
                    disc_payload = dict(payload)
                    if mode == 'llm_deepseek':
                        base_url = str(disc_payload.get('api_base') or service.args.base_url or 'https://api.deepseek.com/v1').strip()
                        parsed_u = urllib.parse.urlparse(base_url)
                        host = (parsed_u.hostname or '').lower()
                        blocked = ('127.', '10.', '192.168.', '169.254.', '0.', '172.16.', '172.17.', '172.18.', '172.19.', '172.2', '172.30.', '172.31.')
                        if parsed_u.scheme not in ('https', 'http') or not host or host in ('localhost', '::1', '0.0.0.0') or host.startswith(blocked) or host.endswith(('.local', '.internal', '.svc')):
                            raise ValueError('Provider api_base cannot target local or private network addresses')
                        eff_key = str(disc_payload.get('api_key') or '').strip() or (service.key or '')
                        if not eff_key:
                            raise ValueError('Please provide your DeepSeek / OpenAI API key')
                        disc_payload['api_key'] = eff_key
                        disc_payload['api_base'] = base_url
                        disc_payload['model'] = str(disc_payload.get('model') or service.args.model or 'deepseek-chat').strip()[:128]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8721)
    parser.add_argument('--database', type=Path, default=ROOT / '.runtime/online-runs.sqlite')
    parser.add_argument('--spectra-data', type=Path, default=ROOT / '.runtime/manual-data-v1')
    parser.add_argument('--spectra-index', type=Path, default=ROOT / '.runtime/spectra-library.sqlite')
    parser.add_argument('--base-url', default='https://hapiopen.cc/v1')
    parser.add_argument('--model', default='deepseek-v4.1-flash')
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
    key = None if args.tools_only else (os.environ.get('OPENAI_API_KEY') or getpass.getpass('Provider API key (hidden): '))
    args.database.parent.mkdir(parents=True, exist_ok=True)
    service = Service(args, key)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler(service))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    asyncio.run(service.run())


if __name__ == '__main__': main()
