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
    'ethanol': 'CCO', '乙醇': 'CCO',
    'methanol': 'CO', '甲醇': 'CO',
    'acetone': 'CC(=O)C', '丙酮': 'CC(=O)C',
    'benzene': 'c1ccccc1', '苯': 'c1ccccc1',
    'toluene': 'Cc1ccccc1', '甲苯': 'Cc1ccccc1',
    'phenol': 'Oc1ccccc1', '苯酚': 'Oc1ccccc1',
    'aniline': 'Nc1ccccc1', '苯胺': 'Nc1ccccc1',
    'aspirin': 'CC(=O)Oc1ccccc1C(=O)O', '阿司匹林': 'CC(=O)Oc1ccccc1C(=O)O',
    'caffeine': 'Cn1cnc2c1c(=O)n(C)c(=O)n2C', '咖啡因': 'Cn1cnc2c1c(=O)n(C)c(=O)n2C',
    'ibuprofen': 'CC(C)Cc1ccc(C(C)C(=O)O)cc1', '布洛芬': 'CC(C)Cc1ccc(C(C)C(=O)O)cc1',
    'paracetamol': 'CC(=O)Nc1ccc(O)cc1', 'acetaminophen': 'CC(=O)Nc1ccc(O)cc1', '对乙酰氨基酚': 'CC(=O)Nc1ccc(O)cc1',
    'quercetin': 'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12', '槲皮素': 'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12',
    'sucrose': 'C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O', '蔗糖': 'C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O',
    'butanenitrile': 'CCCC#N', '丁腈': 'CCCC#N',
    'vanillin': 'COc1cc(C=O)ccc1O', '香草醛': 'COc1cc(C=O)ccc1O',
    'benzoic acid': 'O=C(O)c1ccccc1', '苯甲酸': 'O=C(O)c1ccccc1',
    'ethyl acetate': 'CCOC(C)=O', '乙酸乙酯': 'CCOC(C)=O',
    'fluorobenzene': 'Fc1ccccc1', '氟苯': 'Fc1ccccc1',
    'triethyl phosphate': 'CCOP(=O)(OCC)OCC', '磷酸三乙酯': 'CCOP(=O)(OCC)OCC',
    'phenylboronic acid': 'OB(O)c1ccccc1', '苯硼酸': 'OB(O)c1ccccc1',
    'tetramethylsilane': 'C[Si](C)(C)C', 'tms': 'C[Si](C)(C)C',
}


def _normalize_text(text):
    return (text.replace('\ufeff', '').replace('，', ',').replace('；', ';')
            .replace('：', ':').replace('（', '(').replace('）', ')').strip())


def normalize_smiles(raw):
    text = _normalize_text(str(raw))
    if ':' in text and text.lower().split(':', 1)[0].strip() in ('smiles', 'mol', 'structure', '分子'):
        text = text.split(':', 1)[1].strip()
    key = text.lower()
    if key in COMMON_MOLECULES:
        return COMMON_MOLECULES[key]
    return text.split()[0] if (' ' in text and not text.startswith('[')) else text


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
        lock = self._get_lock(python_exe)
        with lock:
            for attempt in range(2):
                proc = self._procs.get(python_exe)
                if proc is None or proc.poll() is not None:
                    proc = self._spawn(python_exe)
                    self._procs[python_exe] = proc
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
                    self._procs.pop(python_exe, None)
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
SYSTEM = """You are the MindSpec (书生·析微) spectroscopy assistant. Answer in the user's language.
Use the MCP tools to discover capabilities, validate a request, and run models.
All numerical predictions must come from spectra_predict. Do not invent values.
For prediction, always call spectra_validate first and check valid=true.
For NMR supply SMILES and the requested nucleus. For 1H/13C assignment also supply measured ppm peaks.
For MS/MS use ms.forward.glacier or ms.forward.iceberg with smiles, adduct, collision_energy and instrument.
Ask for missing acquisition conditions; do not invent them.
NMR shift tasks are nmr.forward.1H, nmr.forward.13C, nmr.forward.11B, nmr.forward.29Si, nmr.forward.31P and nmr.forward.19F. Use nmr.assignment for atom assignments.
NMR prediction inputs have the form {"smiles":"CCO"}.
Report atom indices and ppm units. No hidden model paths or configuration are needed.
For spectra-to-property/generation use full supplied IR/Raman/H/C arrays, not invented arrays.
If inputs are missing, ask concisely for them. A formula alone is not a structure.
Explain the visible tool results concisely. Do not reveal internal reasoning or credentials.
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
        result['peaks_ppm'] = parse_peaks_list(result['peaks_ppm'])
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
            if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 6000:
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
                if not base_url.startswith(('https://', 'http://')):
                    raise ValueError('Provider base_url must start with https:// or http://')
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
        return {'id': run_id, 'status': row[0], 'created_at': row[1], 'result': json.loads(row[2]) if row[2] else None,
                'error': row[3], 'events': [{'id': i, 'type': kind, 'data': json.loads(data), 'created_at': created} for i, kind, data, created in events]}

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
        if name not in {'spectra_tasks', 'spectra_datasets', 'spectra_validate', 'spectra_predict'}:
            raise ValueError('Unknown MCP tool')
        fields = {'spectra_tasks': set(), 'spectra_datasets': {'name'},
                  'spectra_validate': {'task', 'inputs'}, 'spectra_predict': {'task', 'inputs', 'repeats'}}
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
                'max_tokens': 1600, 'temperature': 0.1, 'stream': False}
        request = urllib.request.Request(base_url.rstrip('/') + '/chat/completions',
            data=json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + api_key,
                'Content-Type': 'application/json', 'User-Agent': 'MindSpec/1.0'})
        with urllib.request.urlopen(request, timeout=120) as response: return json.load(response)

    async def _direct_harness_fallback(self, session, run_id, prompt):
        """Execute MindSpec tools directly from natural-language prompts when no LLM key is set."""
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
        smiles = (embedded or {}).get('smiles')
        if not smiles:
            for name, smi in sorted(COMMON_MOLECULES.items(), key=lambda kv: -len(kv[0])):
                if name in lower:
                    smiles = smi
                    break
        if not smiles:
            for tok in re.findall(r'[A-Za-z0-9@+\-\[\]\(\)\\/=#%]+', text):
                if len(tok) >= 2 and any(c in tok for c in 'CNOPSFIclbr()=#12') and tok.lower() not in ('nmr', 'hsqc', 'ppm', 'cdcl3', 'dmso', 'd2o', 'raman', 'smiles', '1h', '13c', '31p', '19f', '11b', '29si', 'ms/ms'):
                    if any(ch in tok for ch in '()=#[]12') or tok in ('CCO', 'CO', 'CCC', 'CCN', 'COC', 'CC=O', 'CCCC#N'):
                        smiles = tok
                        break
        solvent = (embedded or {}).get('solvent')
        if not solvent:
            for sv in ('CDCl3', 'DMSO-d6', 'CD3OD', 'D2O', 'acetone-d6', 'C6D6', 'pyridine-d5'):
                if sv.lower() in lower:
                    solvent = sv
                    break
        peaks_ppm = (embedded or {}).get('peaks_ppm')
        if peaks_ppm is None and ('指认' in text or 'assign' in lower):
            nums = parse_peaks_list(re.sub(r'[A-Za-z][A-Za-z0-9()=#\[\]]{2,}', ' ', text))
            if isinstance(nums, list) and nums:
                peaks_ppm = nums
        if 'hsqc' in lower and smiles:
            task = 'nmr.hsqc.transpeaknet'
            inputs = {'smiles': smiles, 'solvent': solvent or 'CDCl3'}
            if (embedded or {}).get('hsqc_peaks'):
                inputs['hsqc_peaks'] = embedded['hsqc_peaks']
        elif ('指认' in text or 'assign' in lower) and smiles and peaks_ppm:
            nuc = (embedded or {}).get('nucleus') or ('1H' if ('1h' in lower or '氢' in text) else '13C')
            task = 'nmr.assignment'
            inputs = {'smiles': smiles, 'nucleus': nuc, 'peaks_ppm': peaks_ppm}
            if solvent: inputs['solvent'] = solvent
        elif ('31p' in lower or '磷谱' in text) and smiles:
            task, inputs = 'nmr.forward.31P', {'smiles': smiles, **({'solvent': solvent} if solvent else {})}
        elif ('19f' in lower or '氟谱' in text) and smiles:
            task, inputs = 'nmr.forward.19F', {'smiles': smiles, **({'solvent': solvent} if solvent else {})}
        elif ('11b' in lower or '硼谱' in text) and smiles:
            task, inputs = 'nmr.forward.11B', {'smiles': smiles, **({'solvent': solvent} if solvent else {})}
        elif ('29si' in lower or '硅谱' in text) and smiles:
            task, inputs = 'nmr.forward.29Si', {'smiles': smiles, **({'solvent': solvent} if solvent else {})}
        elif ('13c' in lower or '碳谱' in text) and smiles:
            task, inputs = 'nmr.forward.13C', {'smiles': smiles, **({'solvent': solvent} if solvent else {})}
        elif ('1h' in lower or '氢谱' in text or '积分' in text or 'integral' in lower) and smiles:
            task, inputs = 'nmr.forward.1H', {'smiles': smiles, **({'solvent': solvent} if solvent else {})}
        elif smiles:
            task, inputs = 'nmr.forward.1H', {'smiles': smiles, **({'solvent': solvent} if solvent else {})}
        else:
            msg = ('当前未配置大模型 API Key，已进入 MindSpec 直连工具模式。请包含分子名称/SMILES 与谱学任务（例如：`预测阿司匹林的 1H NMR 氢谱和积分`、`预测 CCO 的 13C NMR` 或 `预测 CCCC#N 的 HSQC`），或在上方「API 设置」填入你的 OpenAI/DeepSeek 兼容 API Key 开启多步智能体推理。'
                   if is_zh else
                   'Running in MindSpec Direct Harness mode (no LLM API key configured). Include a molecule name/SMILES and task (e.g. "Predict 1H NMR of aspirin", "Predict 13C NMR of CCO", or "HSQC for CCCC#N"), or enter your OpenAI/DeepSeek-compatible API key in API Settings for full multi-step reasoning.')
            self.event(run_id, 'answer', {'content': msg})
            return {'answer': msg, 'model': 'MindSpec Direct Harness', 'transport': 'MCP stdio + Warm Worker'}
        result = await self.tool(session, run_id, {'task': task, 'inputs': public_inputs(inputs)})
        val = result.get('result') if isinstance(result, dict) and 'result' in result else result
        lines = []
        if task == 'nmr.forward.1H' and isinstance(val, dict) and val.get('records'):
            rec = val['records'][0]
            lines.append(f"**{smiles} · ¹H NMR 预测结果**（共 {rec.get('total_protons', '?')}H）：" if is_zh else f"**{smiles} · ¹H NMR prediction** (total {rec.get('total_protons', '?')}H):")
            for pk in rec.get('peaks', []):
                lines.append(f"- δ **{pk['shift_ppm']:.3f} ppm** · 积分 **{pk.get('integral_label', '')}** · 裂分 `{pk.get('multiplicity', '')}` · 原子 `{pk['atom_indices']}`")
        elif task == 'nmr.forward.13C' and isinstance(val, dict) and val.get('records'):
            rec = val['records'][0]
            lines.append(f"**{smiles} · ¹³C NMR 预测结果**：" if is_zh else f"**{smiles} · ¹³C NMR prediction**:")
            for pk in rec.get('peaks', []):
                ctype = f" · 类型 `{pk['multiplicity']}`" if pk.get('multiplicity') else ''
                lines.append(f"- δ **{pk['shift_ppm']:.2f} ppm**{ctype} · 原子 `{pk['atom_indices']}`")
        elif task == 'nmr.hsqc.transpeaknet' and isinstance(val, dict):
            preds = val.get('hsqc_predicted', [])
            lines.append(f"**{smiles} · ¹H–¹³C HSQC 预测结果**（溶剂 {val.get('solvent')}，共 {len(preds)} 组交叉峰）：" if is_zh else f"**{smiles} · ¹H–¹³C HSQC** ({val.get('solvent')}, {len(preds)} cross-peaks):")
            for item in preds[:16]:
                lines.append(f"- C{item['carbon_atom_index']}: ¹³C **{item['ppm'][0]:.2f} ppm**, ¹H **{item['ppm'][1]:.3f} ppm**")
        elif task == 'nmr.assignment' and isinstance(val, dict):
            rows = val.get('assignments', [])
            lines.append(f"**{smiles} · 峰位指认结果**（匹配 {len(rows)} 峰）：" if is_zh else f"**{smiles} · Peak Assignment** ({len(rows)} matched):")
            for r in rows[:20]:
                lines.append(f"- 实测 **{r['observed_ppm']:.2f} ppm** → 预测 {r['predicted_ppm']:.2f} ppm (原子 `{r['atom_indices']}`)")
        else:
            lines.append(f"已完成 `{task}` 推理，详见下方可视化结果与工具调用记录。" if is_zh else f"Completed `{task}` — see interactive chart and tool trace below.")
        answer_text = '\n'.join(lines)
        self.event(run_id, 'answer', {'content': answer_text})
        return {'answer': answer_text, 'result': val, 'task': task, 'model': 'MindSpec Direct Harness', 'transport': 'MCP stdio + Warm Worker'}

    async def agent(self, session, run_id, payload):
        provider = self._ephemeral_providers.pop(run_id, None)
        effective_key = (provider or {}).get('api_key') or self.key
        effective_model = (provider or {}).get('model') or self.args.model
        if not effective_key:
            return await self._direct_harness_fallback(session, run_id, payload['prompt'])
        self.event(run_id, 'status', {'stage': 'connecting', 'label': 'Connecting the model API and MCP tools'})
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
        messages = [
            {'role': 'system', 'content': SYSTEM},
            {'role': 'system', 'content': 'Currently available tool tasks: ' + json.dumps(self._cached_catalog, ensure_ascii=False)},
        ]
        for turn in payload.get('history') or []:
            messages.append({'role': turn['role'], 'content': turn['content']})
        messages.append({'role': 'user', 'content': payload['prompt']})
        usage = []
        last_tool_result = None
        for step in range(6):
            self.event(run_id, 'status', {'stage': 'model', 'label': 'The agent is selecting its next action', 'step': step + 1})
            try:
                answer = await asyncio.to_thread(self.completion, messages, definitions, provider)
            except Exception as exc:
                msg = str(exc)
                if effective_key:
                    msg = msg.replace(effective_key, '[redacted]')
                raise ValueError(f'Model API error ({effective_model}): {msg[:400]}')
            usage.append(answer.get('usage', {}))
            message = answer['choices'][0]['message']
            calls = message.get('tool_calls') or []
            public = {'role': 'assistant', 'content': message.get('content') or ''}
            if calls: public['tool_calls'] = calls
            messages.append(public)
            if not calls:
                text = public['content'].strip()
                if not text: raise ValueError('The model did not return an answer')
                self.event(run_id, 'answer', {'content': text})
                out = {'answer': text, 'model': effective_model, 'usage': usage, 'transport': 'MCP stdio + Warm Worker'}
                if last_tool_result is not None:
                    out['result'] = last_tool_result
                return out
            if len(calls) > 4: raise ValueError('Too many tool requests in one step')
            for part in calls:
                name = part['function']['name']
                arguments = json.loads(part['function']['arguments'])
                try:
                    if name == 'spectra_predict' and arguments.get('task') in (LOCAL_TASKS | {'nmr.forward.1H', 'nmr.forward.13C'}):
                        result = await self.tool(session, run_id, {'task': arguments['task'], 'inputs': public_inputs(arguments.get('inputs') or {})})
                        last_tool_result = result
                        result = {'completed': True, 'task': arguments['task'], 'result': result}
                    else:
                        result = await self.call(session, run_id, name, arguments)
                        if name == 'spectra_predict' and isinstance(result, dict):
                            last_tool_result = result.get('result') or result
                except (ValueError, KeyError, TypeError) as error:
                    result = {'error': str(error), 'available_tasks': sorted(TASKS & self.enabled_tasks)}
                    self.event(run_id, 'tool_error', {'name': name, 'error': str(error)})
                encoded = model_tool_message(result)
                messages.append({'role': 'tool', 'tool_call_id': part['id'], 'content': encoded})
        raise ValueError('The agent reached its step limit. Try a smaller question.')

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
                while True:
                    run_id, payload = await self.queue.get()
                    with self.lock:
                        self.db.execute("UPDATE runs SET status='running' WHERE id=?", (run_id,)); self.db.commit()
                    try:
                        result = await (self.agent(session, run_id, payload) if payload['kind'] == 'agent' else self.tool(session, run_id, payload))
                        with self.lock:
                            self.db.execute("UPDATE runs SET status='completed',result=? WHERE id=?", (json.dumps(clean(result), ensure_ascii=False, allow_nan=False), run_id)); self.db.commit()
                    except Exception as error:
                        message = clean(str(error))
                        if self.key:
                            message = message.replace(self.key, '[redacted]')
                        message = message[:1000]
                        self.event(run_id, 'error', {'message': message})
                        with self.lock:
                            self.db.execute("UPDATE runs SET status='failed',error=? WHERE id=?", (message, run_id)); self.db.commit()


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
            if self.path not in ('/api/runs', '/api/spectra/resolve'): return self.reply({'error': 'Route not found'}, 404)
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
