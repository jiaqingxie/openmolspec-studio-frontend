import asyncio
import itertools
import json
import sqlite3
from threading import Lock
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from online_api import serve
from scripts.harness_triples import (
    ETHANOL_TASKS, INTENTS, ZH_INTENTS, prediction_phrases as _prediction_phrases, triples,
)


@pytest.fixture
def service(monkeypatch):
    instance = object.__new__(serve.Service)
    instance.enabled_tasks = set(INTENTS)
    instance.event = lambda *args: None
    monkeypatch.setattr(serve, '_resolve_name_pubchem', lambda name: None)
    return instance


def example_inputs(task, smiles='CCO'):
    fields = {'smiles': smiles}
    if task == 'nmr.assignment':
        fields.update(nucleus='13C', peaks_ppm=[10., 55.])
    if task.startswith(('nmr.generation.', 'nmr.retrieval.')) and not task.endswith('m2s'):
        fields = {'query': {'formula': 'C2H6O'}}
        mode = task.split('.')[2]
        for channel in mode:
            fields['query'][channel + '_nmr'] = [{'chemical_shift': '1.2' if channel == 'h' else '12'}]
        if 'retrieval' in task:
            fields['candidates'] = ['CCO', 'COC']
    return fields


@pytest.mark.parametrize('task', INTENTS)
@pytest.mark.parametrize('intents', [INTENTS, ZH_INTENTS], ids=['en', 'zh'])
def test_single_intents(service, task, intents):
    assert intents.keys() == INTENTS.keys()
    info = service._analyze_harness_input('test', intents[task] + ' ' + json.dumps(example_inputs(task)), True)
    assert info['requested_task_names'] == [task]
    assert [name for name, inputs in info['plan']] == [task]


@pytest.mark.parametrize('first,second', list(itertools.permutations(ETHANOL_TASKS, 2)))
def test_two_actions_in_order(service, first, second):
    prompt = INTENTS[first] + ' and ' + INTENTS[second] + ' for ethanol.'
    info = service._analyze_harness_input('test', prompt, True)
    assert info['requested_task_names'] == [first, second]
    assert [(task, fields.get('smiles')) for task, fields in info['plan']] == [(first, 'CCO'), (second, 'CCO')]


def test_dipole_then_uvvis_retrieval(service):
    prompt = '先计算乙醇的偶极矩，再按 UV-Vis 峰检索候选分子。{"smiles":"CCO","peaks_nm":[260,280],"candidates":["CCO","CCN"]}'
    info = service._analyze_harness_input('test', prompt, True)
    assert info['plan'] == [('vibrational.dipole', {'smiles': 'CCO'}),
                            ('uvvis.retrieval', {'peaks_nm': [260, 280], 'candidates': ['CCO','CCN']})]


@pytest.mark.parametrize('prompt', [
    'Predict and assign the 13C NMR peaks of aspirin (CC(=O)Oc1ccccc1C(=O)O)',
    '预测并归属阿司匹林的碳谱',
])
def test_coordinated_verbs_share_the_requested_nucleus(service, prompt):
    info = service._analyze_harness_input('test', prompt, True)
    assert info['steps'] == [
        ('nmr.forward.13C', {'smiles':'CC(=O)Oc1ccccc1C(=O)O'}),
        ('nmr.assignment', {'smiles':'CC(=O)Oc1ccccc1C(=O)O', 'nucleus':'13C'}),
    ]


@pytest.mark.parametrize('name,nucleus', [('proton','1H'),('carbon','13C'),('carbon-13','13C')])
def test_english_nucleus_name_selects_only_one_model(service, name, nucleus):
    steps = service._analyze_harness_input('test', f'Predict and assign the {name} NMR of ethanol')['steps']
    assert steps == [('nmr.forward.'+nucleus, {'smiles':'CCO'}),
                     ('nmr.assignment', {'smiles':'CCO','nucleus':nucleus})]


@pytest.mark.parametrize('prompt', [
    '二维核磁中 HSQC 和 HMBC 的核心区别是什么？各自用于解决什么结构问题？',
    '在电喷雾质谱（ESI-MS/MS）中，碰撞能量（CE）升高会对碎片谱图产生什么影响？',
    '红外光谱和拉曼光谱有什么区别？',
])
def test_theory_questions_do_not_request_predictions(service, prompt):
    info = service._analyze_harness_input('test', prompt, True)
    assert info['no_tools_requested'] and info['steps'] == []


@pytest.mark.parametrize('prompt, expected', [
    ('将苯甲酸 (O=C(O)c1ccccc1) 在 CDCl3 中的 13C 位移 172.6 ppm 跨溶剂转移到 DMSO-d6',
     {'smiles':'O=C(O)c1ccccc1', 'nucleus':'13C', 'source_solvent':'CDCl3',
      'target_solvent':'DMSO-d6', 'source_ppm':172.6}),
    ('Transfer the 1H shift of CCO at −0.2 ppm from DMSO-d6 to CDCl3',
     {'smiles':'CCO', 'nucleus':'1H', 'source_solvent':'DMSO-d6',
      'target_solvent':'CDCl3', 'source_ppm':-.2}),
])
def test_transfer_has_source_target_and_signed_shift(service, prompt, expected):
    info = service._analyze_harness_input('test', prompt)
    assert info['steps'] == [('nmr.solvent_transfer', expected)]


def test_plain_candidate_structures_are_not_analytes_or_peak_values(service):
    prompt = ('根据 1H 谱 (7.49, 8.12 ppm) 和 13C 谱 (128.5, 172.6 ppm) '
              '从候选分子 O=C(O)c1ccccc1, O=C(O)c1ccccc1O, Cc1ccccc1C(=O)O 中检索最匹配的结构')
    info = service._analyze_harness_input('test', prompt)
    assert info['smiles'] is None and not info['clarification']
    assert info['steps'] == [('nmr.retrieval.hc.s2m', {
        'candidates':['O=C(O)c1ccccc1','O=C(O)c1ccccc1O','Cc1ccccc1C(=O)O'],
        'query':{'h_nmr':[7.49,8.12],'c_nmr':[128.5,172.6]}})]
    assert not serve._CANDIDATE_LIST.search('rank candidate structures, then predict 13C')


def test_rank_retains_plain_candidates_and_measured_shifts(service):
    info = service._analyze_harness_input('test', 'Rank candidates CCO and COC using 13C shifts 18, 58 ppm')
    task, fields = info['steps'][0]
    assert task == 'nmr.retrieval.c.s2m'
    assert fields['candidates'] == ['CCO', 'COC']
    assert fields['query']['c_nmr'] == [18., 58.]


@pytest.mark.parametrize('reply', [
    '¹H: 1.18, 3.65 ppm; ¹³C: 18.4, 58.3 ppm',
    '{"nmr_h":[1.18,3.65],"nmr_c":[18.4,58.3]}',
])
def test_labelled_reply_resumes_both_peak_assignments(chat_service, reply):
    out = chat_pair(chat_service, '乙醇 (CCO) 的 C谱和H谱 峰归属：1.18, 3.65, 18.4, 58.3',
                    reply, [{'assignments':[]}, {'assignments':[]}])
    assert out['tasks'] == ['nmr.assignment','nmr.assignment']
    assert chat_service.tool.await_count == 2
    fields = [call.args[2]['inputs'] for call in chat_service.tool.await_args_list]
    assert all(f['smiles'] == 'CCO' for f in fields)
    assert {f['nucleus']: f['peaks_ppm'] for f in fields} == {'1H':[1.18,3.65], '13C':[18.4,58.3]}


def test_two_replies_keep_the_first_labelled_peak_list(chat_service):
    chat_service.tool = AsyncMock(side_effect=[{'assignments':[]}, {'assignments':[]}])
    payload = {'prompt':'乙醇的氢谱和碳谱归属：1.2, 3.6, 18, 58'}
    for key, reply in [('question','1H: 1.2, 3.6 ppm'), ('more','13C: 18, 58 ppm')]:
        result = asyncio.run(chat_service.agent(None,key,payload))
        assert result['clarification_kind'] == 'assignment_labels'
        chat_service.tool.assert_not_awaited()
        chat_service.db.execute('insert into runs(id,payload) values (?,?)', (key,json.dumps(payload)))
        chat_service._finish_run(key,result)
        payload = {'previous_run_id':key,'prompt':reply}
    result = asyncio.run(chat_service.agent(None,'final',payload))
    assert [row['inputs']['peaks_ppm'] for row in result['task_outcomes']] == [[1.2,3.6],[18.,58.]]


def test_methyl_salicylate_and_explicit_water_resolve_offline(service):
    for prompt, smiles in [('预测水杨酸甲酯的 13C 碳谱','COC(=O)c1ccccc1O'), ('预测水 (O) 的 13C 碳谱','O')]:
        info = service._analyze_harness_input('test', prompt)
        assert info['steps'] == [('nmr.forward.13C', {'smiles':smiles})]


@pytest.mark.parametrize('first', INTENTS)
@pytest.mark.parametrize('intents,connector', [(INTENTS, ', then '), (ZH_INTENTS, '，然后')], ids=['en', 'zh'])
def test_all_ordered_pairs_with_separate_inputs(service, first, intents, connector):
    left = intents[first] + ' ' + json.dumps(example_inputs(first))
    first_plan = service._analyze_harness_input('test', left)['steps']
    for second, phrase in intents.items():
        right = phrase + ' ' + json.dumps(example_inputs(second, 'CCC'))
        second_plan = service._analyze_harness_input('test', right)['steps']
        combined = service._analyze_harness_input('test', left + connector + right)
        assert combined['steps'] == first_plan + second_plan, (first, second)


def test_measured_peaks_and_predicted_peaks_in_separate_clauses(service):
    prompt = ('predict 1H NMR of benzene, then assign 13C peaks of ethanol, '
              'then assign measured 13C peaks {"smiles":"CCN","nucleus":"13C","peaks_ppm":[20,40]}')
    steps = service._analyze_harness_input('test', prompt)['steps']
    assert [(task, fields['smiles']) for task, fields in steps] == [
        ('nmr.forward.1H', 'c1ccccc1'), ('nmr.forward.13C', 'CCO'),
        ('nmr.assignment', 'CCO'), ('nmr.assignment', 'CCN')]
    assert 'peaks_ppm' not in steps[2][1] and steps[3][1]['peaks_ppm'] == [20, 40]


def test_failure_preserves_other_results_and_database_status(service):
    service.tool = AsyncMock(side_effect=[{'dipole': 1.0}, ValueError('model timed out'), {'retention': 2.0}])
    prompt = 'predict dipole moment, then predict polarizability, then predict HPLC retention time of ethanol'
    result = asyncio.run(service._direct_harness_fallback(None, 'run', prompt))
    assert result['tasks'] == ['vibrational.dipole', 'chromatography.hplc_rt']
    assert result['results'] == [{'dipole': 1.0}, {'retention': 2.0}]
    assert [r['status'] for r in result['task_outcomes']] == ['completed', 'failed', 'completed']
    service.db = sqlite3.connect(':memory:')
    service.lock, service.key = Lock(), None
    with service.db:
        service.db.execute('create table runs (id, status, result, error)')
        service.db.execute("insert into runs(id) values ('run')")
    service._finish_run('run', result)
    status, saved, error = service.db.execute('select status,result,error from runs').fetchone()
    assert status == 'failed' and 'model timed out' in error and json.loads(saved) == result
    service.db.close()


def test_failed_forward_does_not_assign_other_molecule_peaks(service):
    service.tool = AsyncMock(side_effect=[{'records': [{'prediction_ppm': [10]}]}, ValueError('forward failed')])
    result = asyncio.run(service._direct_harness_fallback(None, 'test', 'predict 13C NMR of benzene, then assign 13C peaks of ethanol'))
    assert service.tool.await_count == 2 and len(result['results']) == 1
    assert [(row['task'], row['status']) for row in result['task_outcomes']] == [
        ('nmr.forward.13C', 'completed'), ('nmr.forward.13C', 'failed'), ('nmr.assignment', 'failed')]


@pytest.mark.parametrize('bad', [None, {}, {'result':{}}, {'result':{'error':'bad peaks'}},
                                  {'dipole':float('nan')}, {'dipole':float('inf')}])
def test_bad_prediction_does_not_corrupt_saved_results(chat_service, bad):
    chat_service.tool = AsyncMock(side_effect=[{'first':1}, bad, {'last':2}])
    result = asyncio.run(chat_service.agent(None, 'test', {'prompt':
        '先预测乙醇的紫外可见吸收光谱，再计算偶极矩，然后计算极化率'}))
    chat_service.db.execute("insert into runs(id) values ('test')")
    chat_service._finish_run('test', result)
    status, stored = chat_service.db.execute('select status,result from runs').fetchone()
    assert status == 'failed'
    assert json.loads(stored)['results'] == [{'first':1}, {'last':2}]
    assert [row['status'] for row in result['task_outcomes']] == ['completed','failed','completed']


def test_missing_display_fields_do_not_erase_other_steps(chat_service):
    spectrum = {'records':[{'peaks':[{'shift_ppm':1.25}]}]}
    chat_service.tool = AsyncMock(side_effect=[spectrum, {'dipole':1.2}])
    result = asyncio.run(chat_service.agent(None, 'test', {'prompt':'先预测乙醇的氢谱，然后计算偶极矩'}))
    assert result['results'] == [spectrum, {'dipole':1.2}]
    assert '原始结果' in result['answer'] and 'vibrational.dipole' in result['answer']


@pytest.mark.parametrize('second_ok', [True, False])
def test_llm_cannot_claim_missing_steps_finished(service, second_ok):
    service._ephemeral_providers, service._live_stream, service._cached_catalog = {}, {}, []
    service.key, service.args = 'test', SimpleNamespace(model='mock')
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    call = {'id': 'call1', 'function': {'name':'spectra_predict', 'arguments': json.dumps(
        {'task': 'vibrational.dipole', 'inputs': {'smiles':'CCO'}})}}
    first = {'dipole_moment_debye': 1.0}
    second = {'dipole_moment_debye': 0.0}
    service.tool = AsyncMock(side_effect=[first, second if second_ok else ValueError('worker unavailable')])
    answers = [{'tool_calls': [call]}, {'content': 'All done.'}, {'content': 'All done.'}]
    service.completion_stream = Mock(side_effect=[{'choices':[{'message': row}]} for row in answers])
    prompt = 'predict dipole moment of ethanol then predict dipole moment of benzene {"smiles":"c1ccccc1"}'
    result = asyncio.run(service.agent(session, 'run', {'prompt': prompt}))
    assert result['results'] == ([first, second] if second_ok else [first])
    assert [row['status'] for row in result['task_outcomes']] == ['completed', 'completed' if second_ok else 'failed']
    assert [call.args[2]['inputs']['smiles'] for call in service.tool.await_args_list] == ['CCO', 'c1ccccc1']
    assert len(result['usage']) == 3 and 'stopped' in result['provider_error']
    if not second_ok:
        assert 'worker unavailable' in result['answer']
    assert 'All done' not in result['answer']


def test_provider_failure_before_first_tool_executes_only_the_planned_steps(chat_service):
    chat_service.key = 'test'
    chat_service.completion_stream = Mock(side_effect=RuntimeError('HTTP 400'))
    chat_service.tool = AsyncMock(side_effect=[{'dipole':1.2}, {'polarizability':5.2}])
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    out = asyncio.run(chat_service.agent(session, 'run', {'prompt':'计算乙醇的偶极矩，然后计算苯的极化率'}))
    assert out['tasks'] == ['vibrational.dipole','vibrational.polarizability']
    assert [row['inputs']['smiles'] for row in out['task_outcomes']] == ['CCO','c1ccccc1']
    assert out['provider_error'] == 'HTTP 400'


def _provider_call(task, inputs=None, call_id='prediction'):
    arguments = json.dumps({'task':task, 'inputs':inputs or {}})
    call = {'id':call_id, 'function':{'name':'spectra_predict', 'arguments':arguments}}
    return {'choices':[{'message':{'tool_calls':[call]}}]}


@pytest.mark.parametrize('interruption', ['rate_limit','premature_answer'])
def test_provider_interruption_after_first_step_for_every_ordered_pair(chat_service, interruption):
    """Exercise the planner and dispatcher with a simulated rate limit or early final answer."""
    chat_service.key = 'test'
    async def list_tools():
        return SimpleNamespace(tools=[])
    session = SimpleNamespace(list_tools=list_tools)
    seen = []

    def inputs(name, smiles):
        candidates = [smiles,'COC']
        if name == 'nmr.hsqc.retrieval':
            return {'candidates':candidates,'peaks':[[1.2,12.0]]}
        if name.startswith('nmr.inversion.'):
            return {'components':[{'value':1.,'weight':1.}]}
        if name == 'ms.eims.retrieval':
            return {'candidates':candidates,'peaks':[[31,1.]]}
        if name.startswith('multispectral.'):
            return {'measured_mz':47.05,'h_shifts':[1.2,3.6],'c_shifts':[18.,58.]}
        if name == 'vibrational.exp_ir.retrieval':
            return {'candidates':candidates,'peaks_cm1':[1450,1500]}
        if name == 'uvvis.retrieval':
            return {'candidates':candidates,'peaks_nm':[250,260]}
        if name == 'signal.denoise_peakpick':
            return {'signal':[0.,1.,0.], 'ppm_range':[0,12]}
        return example_inputs(name, smiles)

    async def predict(session, run_id, payload):
        seen.append(payload)
        return {'step': len(seen)}

    chat_service.tool = predict
    async def check():
        def respond(run_id, messages, *args, **kwargs):
            if seen and interruption == 'premature_answer':
                return {'choices':[{'message':{'content':'All done.'}}]}
            if seen:
                raise RuntimeError('HTTP 429')
            return _provider_call(first)
        chat_service.completion_stream = respond
        for first, second in itertools.product(ZH_INTENTS, repeat=2):
            seen.clear()
            request = [(first, inputs(first, 'CCO')), (second, inputs(second, 'CCC'))]
            prompt = '，然后'.join(ZH_INTENTS[name] + ' ' + json.dumps(fields) for name, fields in request)
            result = await chat_service.agent(session, 'run', {'prompt': prompt})
            expected_error = 'HTTP 429' if interruption == 'rate_limit' else 'The model stopped before running all requested tools'
            assert result.get('provider_error') == expected_error, (first, second, result.get('answer'))
            assert result['tasks'] == [first, second] and result['results'] == [{'step':1}, {'step':2}]
            assert [row['task'] for row in seen] == [first, second]
            for (name, supplied), actual in zip(request, seen):
                for key, value in serve.public_inputs(supplied, name).items():
                    assert actual['inputs'].get(key) == value, (first, second, key)

    asyncio.run(check())


def test_early_answer_does_not_guess_an_unresolved_molecule(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.dipole', {'smiles':'CCO'}),
        {'choices':[{'message':{'content':'All done.'}}]}])
    chat_service.tool = AsyncMock(return_value={'dipole':1.2})
    result = asyncio.run(chat_service.agent(session, 'test', {'prompt':
        'predict dipole moment of ethanol then predict dipole moment of unknowncompound'}))
    assert [row['status'] for row in result['task_outcomes']] == ['completed','failed']
    assert 'All done' not in result['answer']
    assert chat_service.tool.await_count == 1


@pytest.mark.parametrize('failure', [
    RuntimeError('HTTP 429'),
    {'choices':[]},
    {'error':{'message':'provider unavailable'}},
    {'choices':[{'message':{'content':'partial'}, 'finish_reason':'length'}]},
    {'choices':[{'message':{'tool_calls':[{}]}}]},
])
def test_interrupted_provider_keeps_source_for_pending_retrieval(chat_service, failure):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[_provider_call('uvvis.forward'), failure])
    source = {'tddft_main_bands':[{'energy_ev':4.7}]}
    chat_service.tool = AsyncMock(side_effect=[source, {'dipole':1.1}, {'top_k':[]}])
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':
        '先预测乙醇 UV-Vis，再计算苯的偶极矩，最后用前面的紫外谱检索 {"candidates":["CCO","COC"]}'}))
    assert result['tasks'] == ['uvvis.forward', 'vibrational.dipole', 'uvvis.retrieval']
    assert result['results'] == [source, {'dipole':1.1}, {'top_k':[]}]
    assert chat_service.tool.await_count == 3
    assert result['task_outcomes'][-1]['inputs'] == {'candidates':['CCO','COC'], 'peaks_ev':[4.7]}
    assert result['provider_error'] and 'partial' not in result['answer']


def test_provider_fallback_does_not_repeat_a_completed_molecule(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.dipole'), RuntimeError('HTTP 503')])
    chat_service.tool = AsyncMock(side_effect=[{'dipole':1.2}, {'dipole':0.0}])
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':'计算乙醇和苯的偶极矩'}))
    assert [call.args[2]['inputs']['smiles'] for call in chat_service.tool.await_args_list] == ['CCO','c1ccccc1']
    assert result['results'] == [{'dipole':1.2}, {'dipole':0.0}]


@pytest.mark.parametrize('mode', ['failed', 'recovered', 'invalid_call'])
def test_provider_loss_isolates_errors_by_planned_step(chat_service, mode):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    task = 'vibrational.dipole'
    answers = [_provider_call(task, {'smiles': 'CC' if mode == 'invalid_call' else 'CCO'})]
    values = [] if mode == 'invalid_call' else [ValueError('worker unavailable')]
    if mode == 'recovered':
        answers.append(_provider_call(task, {'smiles':'CCO'}, 'retry'))
    if mode != 'failed':
        values.append({'dipole':1.2})
    chat_service.completion_stream = Mock(side_effect=[*answers, RuntimeError('HTTP 503')])
    chat_service.tool = AsyncMock(side_effect=[*values, {'dipole':0.0}])
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':'计算乙醇和苯的偶极矩'}))
    first, second = result['task_outcomes']
    assert first['inputs']['smiles'] == 'CCO' and second['inputs']['smiles'] == 'c1ccccc1'
    assert second['status'] == 'completed'
    assert result['results'][-1] == {'dipole':0.0} and result['provider_error'] == 'HTTP 503'
    assert chat_service.tool.await_count == len(values) + 1
    if mode == 'failed':
        assert first['status'] == 'failed' and first['error'] == 'worker unavailable'
        assert result['tasks'] == [task]
    else:
        assert first['status'] == 'completed' and result['tasks'] == [task, task]


def test_provider_failure_does_not_supply_peaks_from_a_failed_source(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[_provider_call('uvvis.forward'), RuntimeError('HTTP 429')])
    chat_service.tool = AsyncMock(side_effect=[ValueError('worker failed'), {'dipole':0.0}])
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':
        '先预测乙醇 UV-Vis，再计算苯的偶极矩，最后用前面的紫外谱检索 {"candidates":["CCO","COC"]}'}))
    assert result['tasks'] == ['vibrational.dipole']
    assert [row['status'] for row in result['task_outcomes']] == ['failed','completed','failed']
    assert chat_service.tool.await_count == 2


@pytest.mark.parametrize('mode', ['summary', 'retry_empty', 'duplicate'])
def test_failed_final_text_preserves_saved_prediction(chat_service, mode):
    chat_service.key = 'test'
    chat_service._ephemeral_providers['run'] = {'api_key':'mock-private-key'}
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    responses = [_provider_call('vibrational.dipole')]
    if mode == 'retry_empty':
        responses.append({'choices':[{'message':{'content':''}}]})
    if mode == 'duplicate':
        responses.append(_provider_call('vibrational.dipole', call_id='again'))
    responses.append(RuntimeError('provider rejected mock-private-key'))
    chat_service.completion_stream = Mock(side_effect=responses)
    chat_service.tool = AsyncMock(return_value={'dipole':1.1})
    chat_service.db.execute("insert into runs(id) values ('run')")
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':'计算乙醇的偶极矩'}))
    chat_service._finish_run('run', result)
    status, error, saved = chat_service.db.execute('select status,error,result from runs').fetchone()
    assert status == 'failed' and 'LLM' in error
    assert 'mock-private-key' not in error + saved
    assert json.loads(saved)['results'] == [{'dipole':1.1}]
    assert chat_service.tool.await_count == 1 and not chat_service._live_stream


@pytest.mark.parametrize('llm', [False, True])
def test_run_timeout_saves_completed_results_and_marks_missing_steps(chat_service, llm):
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    if llm:
        chat_service.key = 'test'
        chat_service.completion_stream = Mock(side_effect=[
            _provider_call('vibrational.dipole'), _provider_call('vibrational.polarizability')])

    async def tool(session, run_id, payload):
        if payload['task'] == 'vibrational.dipole':
            return {'dipole':1.1}
        await asyncio.Event().wait()

    chat_service.tool = tool
    chat_service.db.execute("insert into runs(id) values ('run')")
    prompt = '先计算乙醇的偶极矩，然后计算极化率，最后预测紫外光谱'
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':prompt}, timeout=.2))
    chat_service._finish_run('run', result)
    status, error, stored = chat_service.db.execute('select status,error,result from runs').fetchone()
    assert status == 'failed' and '超时' in error
    assert json.loads(stored)['results'] == [{'dipole':1.1}]
    assert [(row['task'], row['status']) for row in result['task_outcomes']] == [
        ('vibrational.dipole','completed'), ('vibrational.polarizability','failed'), ('uvvis.forward','failed')]
    assert chat_service._previous_steps('run')[0] == ('vibrational.dipole', {'smiles':'CCO'}, {'dipole':1.1})


def test_repeated_catalog_request_reuses_list_result(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    call = {'id':'c1','function':{'name':'spectra_tasks','arguments':'{}'}}
    chat_service.completion_stream = Mock(side_effect=[{'choices':[{'message':msg}]} for msg in (
        {'tool_calls':[call]}, {'tool_calls':[{'id':'c2','function':{
            'name':'spectra_tasks','arguments':'{"unused":"again"}'}}]}, {'content':'可以预测氢谱。'})])
    chat_service.call = AsyncMock(return_value=[{'task':'nmr.forward.1H'}])
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':'你支持哪些谱学任务？'}))
    assert chat_service.call.await_count == 1
    assert result['answer'] == '可以预测氢谱。'


def test_open_ended_timeout_identifies_the_actual_tool(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(return_value=_provider_call('vibrational.dipole', {'smiles':'CCO'}))
    async def hang(*args):
        await asyncio.Event().wait()
    chat_service.tool = hang
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':'全面分析乙醇的性质'}, timeout=.2))
    assert result['task_outcomes'][0]['task'] == 'vibrational.dipole'
    assert 'vibrational.dipole' in result['answer']


@pytest.mark.parametrize('prompt', [
    '请解释偶极矩，然后计算乙醇的极化率',
    '先解释偶极矩是什么意思，然后计算乙醇的极化率',
    'Explain dipole moments, then predict polarizability of ethanol',
])
def test_explanation_does_not_suppress_a_later_calculation(chat_service, prompt):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.polarizability'), {'choices':[{'message':{'content':'Done'}}]}])
    chat_service.tool = AsyncMock(return_value={'polarizability':5.2})
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':prompt}))
    assert result['tasks'] == ['vibrational.polarizability']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'smiles':'CCO'}


@pytest.mark.parametrize('prompt', ['不要调用工具，然后预测乙醇的偶极矩',
                                    'Explain dipole moments, then describe ethanol. Do not call any tools.'])
def test_global_no_tools_is_respected_across_clauses(service, prompt):
    info = service._analyze_harness_input('run', prompt, True)
    assert info['no_tools_requested'] and not info['steps']


def test_comprehensive_request_cannot_drop_explicit_predictions(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.dipole'), RuntimeError('HTTP 429')])
    chat_service.tool = AsyncMock(side_effect=[{'dipole':1.2},{'polarizability':5.2}])
    prompt = '全面分析乙醇的偶极矩和极化率'
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':prompt}))
    assert result['tasks'] == ['vibrational.dipole','vibrational.polarizability']
    assert [call.args[2]['inputs']['smiles'] for call in chat_service.tool.await_args_list] == ['CCO','CCO']


def test_unavailable_requested_task_does_not_allow_a_substitute(chat_service):
    chat_service.key = 'test'
    chat_service.enabled_tasks.remove('vibrational.polarizability')
    chat_service.tool = AsyncMock()
    result = asyncio.run(chat_service.agent(None, 'run', {'prompt':'计算乙醇的极化率'}))
    assert result['tasks'] == [] and result['task_outcomes'][0]['status'] == 'failed'
    chat_service.tool.assert_not_awaited()


def test_failed_dynamic_prediction_cannot_be_reported_as_successful(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.dipole', {'smiles':'CCO'}), {'choices':[{'message':{'content':'All done'}}]}])
    chat_service.tool = AsyncMock(side_effect=ValueError('worker unavailable'))
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':'全面分析乙醇的性质'}))
    assert not result['tasks'] and 'All done' not in result['answer']
    assert result['task_outcomes'][0]['error'] == 'worker unavailable'


def test_out_of_order_calls_cannot_restart_failed_step_retries(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    first, last = 'vibrational.dipole', 'vibrational.polarizability'
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call(first), _provider_call(last), _provider_call(first)])
    chat_service.tool = AsyncMock(side_effect=[
        ValueError('bad output'), ValueError('bad output'), {'polarizability':5.2}])
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':'先计算乙醇的偶极矩，然后计算乙醇的极化率'}))
    assert chat_service.completion_stream.call_count == 3
    assert [c.args[2]['task'] for c in chat_service.tool.await_args_list] == [first, first, last]
    assert [x['status'] for x in result['task_outcomes']] == ['failed','completed']
    assert result['task_outcomes'][0]['error'] == 'bad output'
    assert result['tasks'] == [last]
    assert len(result['served_models']) == len(result['usage']) == 3


def test_repeated_call_does_not_skip_other_tasks(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(return_value=_provider_call('vibrational.dipole'))
    chat_service.tool = AsyncMock(side_effect=[{'dipole':1.2},{'polarizability':5.2}])
    prompt = '计算乙醇的偶极矩和极化率'
    result = asyncio.run(chat_service.agent(session, 'run', {'prompt':prompt}))
    assert result['tasks'] == ['vibrational.dipole','vibrational.polarizability']
    assert chat_service.tool.await_count == 2 and chat_service.completion_stream.call_count == 3


@pytest.mark.parametrize('first,second,prediction,expected', [
    ('uvvis.forward', 'uvvis.retrieval', {'tddft_main_bands': [{'energy_ev': 4.8}]}, {'peaks_ev': [4.8]}),
    ('ms.eims.forward', 'ms.eims.retrieval', {'peaks': [[31, 1.0]]}, {'peaks': [[31, 1.0]]}),
    ('vibrational.exp_ir.forward', 'vibrational.exp_ir.retrieval', {'peaks_cm1': [1450]}, {'peaks_cm1': [1450]}),
    ('nmr.hsqc.transpeaknet', 'nmr.hsqc.retrieval', {'hsqc_predicted': [{'carbon_atom_index': 0, 'ppm': [12.0, 1.2]}]},
     {'peaks': [{'c': 12.0, 'h': 1.2}]}),
])
def test_forward_then_retrieval_uses_generated_peaks(service, first, second, prediction, expected):
    service.tool = AsyncMock(side_effect=[prediction, {'top_k': [{'smiles':'CCO'}]}])
    prompt = INTENTS[first] + ' of ethanol then ' + INTENTS[second]
    result = asyncio.run(service._direct_harness_fallback(None, 'run', prompt))
    assert service.tool.await_args_list[1].args[2] == {'task': second, 'inputs': expected}
    assert result['tasks'] == [first, second]


def test_uvvis_retrieval_preserves_measured_input(service):
    service.tool = AsyncMock(side_effect=[{'tddft_main_bands': [{'energy_ev': 4.8}]}, {'top_k': [{'smiles':'CCO'}]}])
    prompt = 'predict UV-Vis of ethanol then search by UV-Vis peaks {"peaks_nm":[282]}'
    asyncio.run(service._direct_harness_fallback(None, 'run', prompt))
    assert service.tool.await_args_list[1].args[2]['inputs'] == {'peaks_nm': [282]}


@pytest.mark.parametrize('prompt,task,fields', [
    ('用紫外实测峰 280 nm 和 320 nm 检索', 'uvvis.retrieval', {'peaks_nm':[280,320]}),
    ('用紫外实测峰280和320nm检索', 'uvvis.retrieval', {'peaks_nm':[280,320]}),
    ('用实测峰 2.8e2 nm 检索', 'uvvis.retrieval', {'peaks_nm':[280]}),
    ('Search using measured peaks at 3.4 and 4.2 eV', 'uvvis.retrieval', {'peaks_ev':[3.4,4.2]}),
    ('按实测红外峰 1715、1605 cm⁻¹ 检索', 'vibrational.exp_ir.retrieval', {'peaks_cm1':[1715,1605]}),
    ('按紫外峰 290 nm 检索 {"peaks_ev":[4.8]}', 'uvvis.retrieval', {'peaks_ev':[4.8]}),
])
def test_measured_peaks_with_units(service, prompt, task, fields):
    assert service._analyze_harness_input('run', prompt)['steps'] == [(task, fields)]


@pytest.mark.parametrize('request_text', ['用实测峰检索', '用实测峰 280–320 nm 检索',
                                         '按实测峰 280 nm 和 1600 cm-1 检索', '用紫外实测峰 1600 cm-1 检索',
                                         '按实测红外峰 280 nm 检索', '按实测峰 4e999 nm 检索'])
def test_ambiguous_measured_spectrum_requires_peak_list(chat_service, request_text):
    chat_service.tool = AsyncMock()
    out = asyncio.run(chat_service.agent(None, 'run', {'prompt':'预测乙醇 UV-Vis，然后' + request_text}))
    assert out['transport'] == 'Input clarification' and not out['tasks']
    chat_service.tool.assert_not_awaited()


@pytest.mark.parametrize('reply', ['280、320 nm','{"peaks_nm":[280,320]}'])
def test_measured_peak_reply_resumes_original_steps(chat_service, reply):
    ask = '预测乙醇 UV-Vis，再用实测峰检索 {"candidates":["CCO","CCN"]}，然后计算苯的偶极矩'
    out = chat_pair(chat_service, ask, reply, [
        {'tddft_main_bands':[{'energy_ev':4.8}]}, {'top_k':[]}, {'dipole':0.0}])
    assert out['tasks'] == ['uvvis.forward','uvvis.retrieval','vibrational.dipole']
    assert out['task_outcomes'][1]['inputs'] == {'peaks_nm':[280,320],'candidates':['CCO','CCN']}
    assert out['task_outcomes'][2]['inputs'] == {'smiles':'c1ccccc1'}


def test_two_measured_peak_clarifications_remain_separate(chat_service):
    ask = ('按实测紫外峰检索 {"candidates":["CCO","CCN"]}，然后按实测红外峰检索 {"candidates":["CCC","COC"]}')
    out = chat_pair(chat_service, ask, '280 nm', [])
    assert out['clarification_kind'] == 'measured_peaks' and out['measured_clause'] == 1
    chat_service.db.execute('insert into runs(id,payload) values (?,?)',('second',json.dumps({'prompt':'280 nm'})))
    chat_service._finish_run('second',out)
    chat_service.tool = AsyncMock(side_effect=[{'top_k':[]},{'top_k':[]}])
    out = asyncio.run(chat_service.agent(None,'third',{'prompt':'1715 cm⁻¹','previous_run_id':'second'}))
    assert out['tasks'] == ['uvvis.retrieval','vibrational.exp_ir.retrieval']
    assert [r['inputs'] for r in out['task_outcomes']] == [
        {'peaks_nm':[280],'candidates':['CCO','CCN']}, {'peaks_cm1':[1715],'candidates':['CCC','COC']}]


@pytest.mark.parametrize('llm', [False, True], ids=['direct','llm'])
def test_measured_uv_peaks_override_prediction_and_model_supplied_spectrum(chat_service, llm):
    session = None
    if llm:
        chat_service.key = 'test'
        session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
        calls = [('uvvis.forward',{}),('uvvis.retrieval',{'peaks_nm':[100],'peaks_ev':[4.8],'spectrum':[1]*32})]
        messages = [{'tool_calls':[{'id':str(i),'function':{'name':'spectra_predict',
                    'arguments':json.dumps({'task':t,'inputs':f})}}]} for i,(t,f) in enumerate(calls)]
        chat_service.completion_stream = Mock(side_effect=[
            {'choices':[{'message':m}]} for m in [*messages, {'content':'完成'}]])
    chat_service.tool = AsyncMock(side_effect=[
        {'tddft_main_bands':[{'energy_ev':4.8}]}, {'top_k':[{'smiles':'CCO'}]}])
    out = asyncio.run(chat_service.agent(session, 'run', {'prompt':
        '先预测乙醇的 UV-Vis，再用实测峰 280、320 nm 检索候选分子 {"candidates":["CCO","COC"]}'}))
    assert out['tasks'] == ['uvvis.forward','uvvis.retrieval']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'peaks_nm':[280,320], 'candidates':['CCO','COC']}


def test_hsqc_peak_formats_produce_identical_model_scores():
    pytest.importorskip('torch')
    pytest.importorskip('rdkit')
    from online_api import v7_tasks
    if not (v7_tasks.CPU_CKPT_DIR / 'mindspec_retrieve_2d_hsqc.pt').is_file():
        pytest.skip('HSQC retrieval weights are unavailable')
    candidates = ['CCO','CCN','COC']
    def ranked(key, peaks):
        fields = serve.public_inputs({key:peaks,'candidates':candidates})
        return v7_tasks._task_hsqc_retrieval(fields)['top_k']
    expected = ranked('peaks', [{'h':1.2,'c':12.0}, {'h':3.5,'c':58.0}])
    assert ranked('peaks', [[1.2,12.0],[3.5,58.0]]) == expected
    assert ranked('hsqc_peaks', [[12.0,1.2],[58.0,3.5]]) == expected
    assert ranked('hsqc_peaks', [{'c':12.0,'h':1.2},{'c':58.0,'h':3.5}]) == expected


def test_unavailable_task_does_not_disappear_or_run_a_substitute(service):
    service.enabled_tasks.remove('vibrational.gap.ir')
    service.tool = AsyncMock(return_value={'dipole': 1.1})
    result = asyncio.run(service._direct_harness_fallback(None, 'run',
        'predict dipole moment of ethanol then predict the HOMO-LUMO gap from IR'))
    assert result['tasks'] == ['vibrational.dipole'] and service.tool.await_count == 1
    assert result['task_outcomes'][1]['task'] == 'vibrational.gap.ir'
    assert result['task_outcomes'][1]['status'] == 'failed'


def test_explicit_smiles_and_reference_inputs(service):
    result = service._analyze_harness_input('run','predict dipole moment of CCCCC then predict 1H NMR of CCCl')
    assert [inp['smiles'] for _, inp in result['plan']] == ['CCCCC','CCCl']
    info = service._analyze_harness_input('run','Why does 13C NMR in benzene show only one signal?', True)
    assert info['mode'] == 'general_qa' and not info['steps']


def test_unknown_second_molecule_never_uses_first_molecule(service):
    info = service._analyze_harness_input('run', 'predict dipole moment of ethanol then predict dipole moment of unknowncompound')
    assert info['plan'] == [('vibrational.dipole', {'smiles':'CCO'}), ('vibrational.dipole', {})]


@pytest.fixture
def chat_service(service):
    service.key, service.args = None, SimpleNamespace(model='local')
    service._ephemeral_providers, service._live_stream, service._cached_catalog = {}, {}, []
    service.db, service.lock = sqlite3.connect(':memory:'), Lock()
    service.db.execute('create table runs (id, payload, status, result, error)')
    yield service
    service.db.close()


def chat_pair(service, prompt, followup, values):
    service.tool = AsyncMock(side_effect=values)
    result = asyncio.run(service.agent(None, 'first', {'prompt': prompt}))
    service.db.execute('insert into runs(id,payload) values (?,?)', ('first',json.dumps({'kind':'agent','prompt':prompt})))
    service._finish_run('first',result)
    return asyncio.run(service.agent(None, 'second', {'prompt': followup,'previous_run_id':'first'}))


def test_repeat_for_another_molecule(chat_service):
    out = chat_pair(chat_service,'计算苯的偶极矩','换成乙醇再算一次',
                    [{'dipole': 0.0}, {'dipole': 1.2}])
    assert out['tasks'] == ['vibrational.dipole']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'smiles':'CCO'}


def test_followup_retrieval_uses_recorded_peaks(chat_service):
    out = chat_pair(chat_service,'predict UV-Vis of benzene','用刚才的峰检索 {"candidates":["CCO","CCN"]}',
                    [{'tddft_main_bands':[{'energy_ev':4.81}]},{'top_k':[{'smiles':'CCO'}]}])
    assert out['tasks'] == ['uvvis.retrieval']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'peaks_ev':[4.81],'candidates':['CCO','CCN']}


@pytest.mark.parametrize('mode', ['short','extra','mislabeled','hole'])
def test_followup_never_relabels_an_unmatched_result(chat_service, mode):
    task = 'uvvis.forward'
    outcomes = [dict(task=task, inputs={'smiles':s}, status='completed') for s in ('CCO','c1ccccc1')]
    names = [task, task]
    value = {'tddft_main_bands':[{'energy_ev':4.81}]}
    values = [value]
    if mode == 'extra':
        values = [value, value, value]
    elif mode == 'mislabeled':
        names[0] = 'vibrational.forward'
        values = [value, value]
    elif mode == 'hole':
        values = [None, value]
    saved = dict(tasks=names,task_outcomes=outcomes,results=values)
    chat_service.db.execute("insert into runs(id,payload,status,result) values ('first','{}','completed',?)",
                            (json.dumps(saved),))
    chat_service.tool = AsyncMock(return_value={'top_k':[]})
    def fetch(which):
        return asyncio.run(chat_service.agent(None, 'next', {
            'prompt':'用第' + which + '张谱检索 {"candidates":["CCO","CCN"]}', 'previous_run_id':'first'}))
    assert fetch('一')['transport'] == 'Input clarification'
    chat_service.tool.assert_not_awaited()
    if mode in ('hole','mislabeled'):
        assert fetch('二')['tasks'] == ['uvvis.retrieval']
        assert chat_service.tool.await_args.args[2]['inputs']['peaks_ev'] == [4.81]
    else:
        assert fetch('二')['transport'] == 'Input clarification'
        chat_service.tool.assert_not_awaited()


@pytest.mark.parametrize('prompt,bad', [
    ('预测乙醇的 HSQC', {'hsqc_predicted':[{'ppm':None}]}),
    ('预测乙醇的 HSQC', {'hsqc_predicted':[{'ppm':[12.0,1.2]}, {'ppm':[12.0]}]}),
    ('预测乙醇的 UV-Vis', {'tddft_main_bands':[None]}),
    ('预测乙醇的 UV-Vis', {'tddft_main_bands':[]}),
    ('预测乙醇的碳谱', {'records':[None]}),
    ('预测乙醇的碳谱', {'records':[{'peaks':[{'shift_ppm':15}, None]}]}),
])
def test_followup_rejects_malformed_or_empty_prediction(chat_service, prompt, bad):
    out = chat_pair(chat_service, prompt, '用刚才的峰检索 {"candidates":["CCO","CCN"]}', [bad])
    assert out['transport'] == 'Input clarification'
    assert chat_service.tool.await_count == 1


@pytest.mark.parametrize('llm', [False, True], ids=['direct','llm'])
def test_joint_nmr_uses_both_predictors_across_intervening_step(chat_service, llm):
    tasks = ['nmr.forward.1H','vibrational.dipole','nmr.forward.13C','nmr.retrieval.hc.s2m']
    steps = [{'records':[{'prediction_ppm':[1.2,3.6]}]}, {'dipole':1.1},
             {'records':[{'prediction_ppm':[18,58]}]}, {'ranked':[{'smiles':'CCO'}]}]
    chat_service.tool = AsyncMock(side_effect=steps)
    session = None
    if llm:
        chat_service.key = 'test'
        session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
        messages = [{'tool_calls':[{'id':str(i),'function':{'name':'spectra_predict',
                     'arguments':json.dumps({'task':t,'inputs':{'query':{'proton':[9.9]}} if i==3 else {}})}}]}
                    for i,t in enumerate(tasks)]
        chat_service.completion_stream = Mock(side_effect=[
            {'choices':[{'message':m}]} for m in [*messages, {'content':'完成'}]])
    prompt = ('预测乙醇的氢谱，再计算苯的偶极矩，然后预测乙醇的碳谱，'
              '最后用这两张谱联合检索 {"candidates":["CCO","COC"]}')
    out = asyncio.run(chat_service.agent(session,'run',{'prompt':prompt}))
    assert out['tasks'] == tasks
    assert chat_service.tool.await_args.args[2]['inputs'] == {
        'query':{'h_nmr':[{'chemical_shift':'1.2, 3.6'}], 'c_nmr':[{'chemical_shift':'18, 58'}]},
        'candidates':['CCO','COC']}


def test_joint_nmr_preserves_measured_carbon_records(chat_service):
    prompt = ('先预测乙醇的氢谱和碳谱，然后用氢谱和碳谱联合检索 '
              '{"query":{"13C":[{"chemical_shift":"19, 60","solvent":"CDCl3"}]}, "candidates":["CCC","CCO"]}')
    chat_service.tool = AsyncMock(side_effect=[{'records':[{'prediction_ppm':[1.2]}]},
                                               ValueError('carbon worker failed'), {'ranked':[]}])
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert [r['status'] for r in out['task_outcomes']] == ['completed','failed','completed']
    query = chat_service.tool.await_args.args[2]['inputs']['query']
    assert query == {'h_nmr':[{'chemical_shift':'1.2'}], 'c_nmr':[{'chemical_shift':'19, 60','solvent':'CDCl3'}]}


def test_joint_nmr_failed_source_skips_downstream_call(chat_service):
    prompt = ('predict 1H and 13C NMR of ethanol then retrieve structures from both spectra '
              '{"candidates":["CCO","COC"]}')
    chat_service.tool = AsyncMock(side_effect=[ValueError('worker failed'), {'records':[{'prediction_ppm':[18,58]}]}])
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert [r['status'] for r in out['task_outcomes']] == ['failed','completed','failed']
    assert chat_service.tool.await_count == 2 and 'step 1' in out['task_outcomes'][-1]['error']


def test_joint_nmr_uses_previous_run_for_generation(chat_service):
    out = chat_pair(chat_service, 'predict 1H and 13C NMR of ethanol',
        'Generate structures from both spectra {"formula":"C2H6O"}',
        [{'records':[{'prediction_ppm':[3.6]}]}, {'records':[{'prediction_ppm':[58]}]}, {'candidates':['CCO']}])
    assert out['tasks'] == ['nmr.generation.hc']
    assert chat_service.tool.await_args.args[2]['inputs']['query'] == {
        'h_nmr':[{'chemical_shift':'3.6'}], 'c_nmr':[{'chemical_shift':'58'}], 'formula':'C2H6O'}


def test_joint_nmr_combines_a_saved_run_and_a_current_prediction(chat_service):
    out = chat_pair(chat_service, '先预测乙醇的氢谱', '再算乙醇的碳谱，然后用两张谱联合检索 {"candidates":["CCO","COC"]}',
                    [{'records':[{'prediction_ppm':[1.2]}]}, {'records':[{'prediction_ppm':[58]}]}, {'ranked':[]}])
    assert out['tasks'] == ['nmr.forward.13C','nmr.retrieval.hc.s2m']
    assert chat_service.tool.await_args.args[2]['inputs']['query'] == {
        'h_nmr':[{'chemical_shift':'1.2'}], 'c_nmr':[{'chemical_shift':'58'}]}


def test_pasted_nmr_ppm_replaces_only_the_measured_channel(chat_service):
    out = chat_pair(chat_service,'预测乙醇的氢谱和碳谱',
                    '用前面的氢谱和实测碳谱 19、60 ppm 联合检索 {"candidates":["CCO","COC"]}',
                    [{'records':[{'prediction_ppm':[1.2]}]}, {'records':[{'prediction_ppm':[58]}]}, {'ranked':[]}])
    assert out['tasks'] == ['nmr.retrieval.hc.s2m']
    assert chat_service.tool.await_args.args[2]['inputs']['query'] == {
        'h_nmr':[{'chemical_shift':'1.2'}], 'c_nmr':[{'chemical_shift':'19.0, 60.0'}]}


def test_joint_nmr_followup_without_reference_word_uses_prior_spectrum(chat_service):
    out = chat_pair(chat_service,'预测乙醇的碳谱',
                    '用氢谱和碳谱联合检索 {"query":{"h_nmr":[1.2]},"candidates":["CCO","COC"]}',
                    [{'records':[{'prediction_ppm':[58]}]}, {'ranked':[]}])
    assert out['tasks'] == ['nmr.retrieval.hc.s2m']
    assert chat_service.tool.await_args.args[2]['inputs']['query'] == {
        'h_nmr':[{'chemical_shift':'1.2'}], 'c_nmr':[{'chemical_shift':'58'}]}


def test_joint_nmr_multiple_complete_pairs_resumes_named_molecule(chat_service):
    prompt = ('分别预测苯和乙醇的氢谱，然后分别预测苯和乙醇的碳谱，'
              '最后用氢谱和碳谱联合检索 {"candidates":["CCO","COC"]}')
    out = chat_pair(chat_service,prompt,'苯的那组',[
        {'records':[{'prediction_ppm':[7.2]}]}, {'records':[{'prediction_ppm':[1.2]}]},
        {'records':[{'prediction_ppm':[128]}]}, {'records':[{'prediction_ppm':[58]}]}, {'ranked':[]}])
    assert out['tasks'] == ['nmr.forward.1H','nmr.forward.1H','nmr.forward.13C','nmr.forward.13C','nmr.retrieval.hc.s2m']
    assert chat_service.tool.await_args.args[2]['inputs']['query'] == {
        'h_nmr':[{'chemical_shift':'7.2'}], 'c_nmr':[{'chemical_shift':'128'}]}


def test_joint_nmr_missing_carbon_resumes_with_measured_peaks(chat_service):
    ask = '先预测苯的氢谱，再根据前面的氢谱和碳谱联合检索 {"candidates":["CCO","CCC"]}'
    out = chat_pair(chat_service, ask, '13C: 128 ppm',
                    [{'records':[{'prediction_ppm':[7.2]}]}, {'ranked':[]}])
    assert out['tasks'] == ['nmr.forward.1H','nmr.retrieval.hc.s2m']
    assert chat_service.tool.await_args.args[2]['inputs']['query'] == {
        'h_nmr':[{'chemical_shift':'7.2'}], 'c_nmr':[{'chemical_shift':'128.0'}]}


def test_joint_nmr_does_not_pair_different_molecules(chat_service):
    chat_service.tool = AsyncMock()
    prompt = '先预测苯的氢谱，再预测乙醇的碳谱，最后用这两张谱联合检索 {"candidates":["CCO","COC"]}'
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert out['transport'] == 'Input clarification' and '同一分子' in out['answer']
    chat_service.tool.assert_not_awaited()


@pytest.mark.parametrize('operation,reply,task', [
    ('联合检索', '["CCO","COC"]', 'nmr.retrieval.hc.s2m'),
    ('生成结构', 'C2H6O', 'nmr.generation.hc')])
def test_joint_nmr_requests_missing_required_inputs(chat_service, operation, reply, task):
    out = chat_pair(chat_service, '预测乙醇的氢谱和碳谱，然后用这两张谱' + operation, reply,
                    [{'records':[{'prediction_ppm':[1.2]}]}, {'records':[{'prediction_ppm':[58]}]}, {'candidates':['CCO']}])
    assert out['tasks'] == ['nmr.forward.1H','nmr.forward.13C',task]
    fields = chat_service.tool.await_args.args[2]['inputs']
    assert fields['query']['h_nmr'] == [{'chemical_shift':'1.2'}] and fields['query']['c_nmr'] == [{'chemical_shift':'58'}]
    if operation == '联合检索':
        assert fields['candidates'] == ['CCO','COC']
    else:
        assert fields['query']['formula'] == 'C2H6O'


def test_joint_nmr_standalone_preserves_supplied_query_across_candidate_reply(chat_service):
    out = chat_pair(chat_service, '用氢谱和碳谱联合检索 {"query":{"proton":[1.1],"carbon":[17]}}',
                    '["CCO","COC"]', [{'ranked':[]}])
    assert out['tasks'] == ['nmr.retrieval.hc.s2m']
    assert chat_service.tool.await_args.args[2]['inputs'] == {
        'candidates':['CCO','COC'],
        'query':{'h_nmr':[{'chemical_shift':'1.1'}],'c_nmr':[{'chemical_shift':'17'}]}}


@pytest.mark.parametrize('prompt,expected', [
    ('只预测乙醇的氢谱，不要算碳谱', [('nmr.forward.1H','CCO')]),
    ('只预测乙醇的氢谱，碳谱不要算', [('nmr.forward.1H','CCO')]),
    ('先跳过苯的氢谱，只计算乙醇的偶极矩', [('vibrational.dipole','CCO')]),
    ('Skip 13C, HSQC and COSY; calculate the dipole moment of ethanol', [('vibrational.dipole','CCO')]),
    ('不要预测苯的红外谱，只计算它的偶极矩', [('vibrational.dipole','c1ccccc1')]),
    ('Predict dipole of benzene but skip polarizability of ethanol', [('vibrational.dipole','c1ccccc1')]),
    ('先算苯的氢谱，然后跳过乙醇的碳谱，然后算极化率',
     [('nmr.forward.1H','c1ccccc1'),('vibrational.polarizability','c1ccccc1')]),
    ('不要跳过乙醇的氢谱', [('nmr.forward.1H','CCO')]),
    ('只算乙醇的氢谱，不算苯的氢谱', [('nmr.forward.1H','CCO')]),
])
def test_exclusions_apply_to_the_requested_task_and_molecule(chat_service,prompt,expected):
    chat_service.tool = AsyncMock(return_value={'model':'test'})
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert [(r['task'],r['inputs']['smiles']) for r in out['task_outcomes']] == expected
    assert chat_service.tool.await_count == len(expected)


@pytest.mark.parametrize('prompt', ['不要算苯的碳谱','给乙醇的氢谱做归属，不要预测氢谱',
                                  '先计算乙醇的偶极矩，如果大于2千克，再算极化率',
                                  '如果乙醇有羟基，就预测它的氢谱'])
def test_excluded_or_unresolved_conditions_make_no_model_calls(chat_service,prompt):
    chat_service.key = 'configured'
    chat_service.completion_stream = Mock(side_effect=AssertionError('unexpected model request'))
    chat_service.tool = AsyncMock()
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert out['tasks'] == [] and out['answer']
    chat_service.tool.assert_not_awaited()


def test_general_question_about_a_condition_does_not_schedule_a_prediction(service):
    info = service._analyze_harness_input('run','请问如果没有实测谱要怎么估算偶极矩？', True)
    assert info['no_tools_requested'] and not info['steps'] and not info['clarification']


@pytest.mark.parametrize('key',[None,'configured'],ids=['direct','llm-configured'])
@pytest.mark.parametrize('prompt,value,execute', [
    ('先算乙醇的偶极矩，如果大于 2 D，再计算极化率', 2, False),
    ('先算乙醇的偶极矩，如果大于2 D，再计算极化率，不要计算红外谱', 3, True),
    ('如果乙醇的偶极矩大于等于 2 D，就算极化率', 2, True),
    ('先算乙醇的偶极矩，如果不超过 2 D，再算极化率', 3, False),
    ('如果乙醇的偶极矩不小于 2 D，就算极化率', 2, True),
    ('Predict dipole moment of ethanol, then calculate polarizability only if the dipole exceeds 2 Debye', 3, True),
    ('Calculate the dipole of ethanol. If it is below 2 D, then predict polarizability', 3, False),
])
def test_condition_gates_real_tool_calls(chat_service,key,prompt,value,execute):
    chat_service.key = key
    chat_service.tool = AsyncMock(side_effect=[{'dipole_moment_debye':value},{'isotropic_polarizability_a3':5}])
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert out['tasks'] == (['vibrational.dipole','vibrational.polarizability'] if execute else ['vibrational.dipole'])
    assert out['task_outcomes'][1]['status'] == ('completed' if execute else 'skipped')
    assert chat_service.tool.await_count == len(out['tasks'])


@pytest.mark.parametrize('result',[ValueError('worker failed'),{'dipole_moment_debye':None}])
def test_missing_condition_value_cannot_trigger_following_call(chat_service,result):
    chat_service.tool = AsyncMock(side_effect=[result])
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':'先算乙醇的偶极矩，如果超过 2 D，再算极化率'}))
    assert chat_service.tool.await_count == 1 and out['task_outcomes'][1]['status'] == 'failed'


def test_auto_hydration_respects_request_scoped_exclusion(chat_service):
    # A downstream task may call a model not present in the visible plan.
    async def hydrate(session, run_id, task, inputs, **kwargs):
        await chat_service.tool(session,run_id,{'task':'vibrational.forward','inputs':inputs})
        raise AssertionError('The excluded spectrum should never be calculated')
    chat_service._hydrate_spectral_inputs = hydrate
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':
        '根据乙醇的红外谱估算能隙，不要预测理论红外谱'}))
    assert out['tasks'] == []
    assert out['task_outcomes'][0]['task'] == 'vibrational.gap.ir'
    assert 'request excludes vibrational.forward' in out['task_outcomes'][0]['error']
    assert not serve._DECLINED_MODELS.get()


@pytest.mark.parametrize('before,after', [(3,1),(1,3)])
def test_repeating_for_another_molecule_reevaluates_condition(chat_service,before,after):
    results = [{'dipole_moment_debye':before}]
    if before>2:
        results.append({'isotropic_polarizability_a3':5})
    results.append({'dipole_moment_debye':after})
    if after>2:
        results.append({'isotropic_polarizability_a3':7})
    out = chat_pair(chat_service, '先算乙醇的偶极矩，如果大于 2 D，再算极化率', '换成苯再算一次', results)
    assert out['task_outcomes'][1]['status'] == ('completed' if after>2 else 'skipped')
    assert all(r['inputs']['smiles']=='c1ccccc1' for r in out['task_outcomes'])


def test_followup_assigns_previous_carbon_peaks_without_reprediction(chat_service):
    out = chat_pair(chat_service,'predict 13C NMR of ethanol in CDCl3','Assign those peaks',
                    [{'records':[{'prediction_ppm':[17.2,52.3]}]},
                     {'assignments':[{'observed_ppm':17.2,'predicted_ppm':17.4,'atom_indices':[0]}]}])
    assert out['tasks'] == ['nmr.assignment']
    assert 'Input peak **17.20 ppm**' in out['answer']
    assert chat_service.tool.await_args.args[2]['inputs'] == {
        'smiles':'CCO','nucleus':'13C','solvent':'CDCl3','peaks_ppm':[17.2,52.3]}


def test_ambiguous_spectrum_requests_clarification(chat_service):
    out = chat_pair(chat_service,'predict UV-Vis of ethanol then predict experimental IR of ethanol',
                    '用刚才的峰检索', [{'tddft_main_bands':[{'energy_ev':4.8}]},{'peaks_cm1':[1500]}])
    assert out['transport'] == 'Input clarification' and chat_service.tool.await_count == 2
    assert 'UV' in out['answer'] and 'IR' in out['answer']


def test_molecular_reference_keeps_latest_explicit_task(chat_service):
    out = chat_pair(chat_service,'predict dipole moment of ethanol','Now calculate its polarizability',
                    [{'dipole':1.3}, {'polarizability':5.2}])
    assert out['tasks'] == ['vibrational.polarizability']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'smiles':'CCO'}


def test_two_followup_actions_remain_in_order(chat_service):
    out = chat_pair(chat_service, 'predict UV-Vis of benzene',
                    '用刚才的峰检索 {"candidates":["CCO","CCN"]}，然后预测乙醇的极化率',
                    [{'tddft_main_bands':[{'energy_ev':4.81}]}, {'top_k':[{'smiles':'CCO'}]}, {'polarizability':5.2}])
    assert out['tasks'] == ['uvvis.retrieval', 'vibrational.polarizability']
    assert [r['inputs'] for r in out['task_outcomes']] == [
        {'peaks_ev':[4.81],'candidates':['CCO','CCN']}, {'smiles':'CCO'}]


def test_in_message_spectral_reference_uses_current_forward(chat_service):
    chat_service.tool = AsyncMock(side_effect=[{'tddft_main_bands':[{'energy_ev':4.8}]}, {'top_k':[{'smiles':'CCO'}]}])
    out = asyncio.run(chat_service.agent(None,'test',{'prompt':'预测乙醇 UV-Vis，然后用刚才的峰检索 {"candidates":["CCO","COC"]}'}))
    assert out['tasks'] == ['uvvis.forward','uvvis.retrieval']
    assert out['task_outcomes'][1]['inputs']['peaks_ev'] == [4.8]


@pytest.mark.parametrize('llm', [False, True], ids=['direct', 'llm'])
def test_retrieval_uses_earlier_spectrum_across_intervening_task(chat_service, llm):
    tasks = ['uvvis.forward', 'vibrational.dipole', 'uvvis.retrieval']
    session = None
    if llm:
        chat_service.key = 'test'
        session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
        messages = [{'tool_calls': [{'id': str(i), 'function': {'name': 'spectra_predict',
                     'arguments': json.dumps({'task': task, 'inputs': {}})}}]} for i, task in enumerate(tasks)]
        chat_service.completion_stream = Mock(side_effect=[
            {'choices': [{'message': msg}]} for msg in [*messages, {'content': '完成'}]])
    chat_service.tool = AsyncMock(side_effect=[
        {'tddft_main_bands': [{'energy_ev': 4.81}]}, {'dipole': 0.0}, {'top_k': [{'smiles': 'CCO'}]}])
    prompt = '先预测乙醇 UV-Vis，再计算苯的偶极矩，最后用前面的紫外谱检索 {"candidates":["CCO","COC"]}'
    out = asyncio.run(chat_service.agent(session, 'run', {'prompt': prompt}))
    assert out['tasks'] == tasks
    assert [row['inputs'] for row in out['task_outcomes']] == [
        {'smiles':'CCO'}, {'smiles':'c1ccccc1'}, {'candidates':['CCO','COC'], 'peaks_ev':[4.81]}]


def test_failed_referenced_spectrum_does_not_use_later_success(chat_service):
    chat_service.tool = AsyncMock(side_effect=[ValueError('worker failed'), {'records':[{'prediction_ppm':[1.2]}]}])
    prompt = '先算苯的碳谱，然后算乙醇的氢谱，再用前面的碳谱检索'
    out = asyncio.run(chat_service.agent(None, 'run', {'prompt': prompt}))
    assert [(r['task'], r['status']) for r in out['task_outcomes']] == [
        ('nmr.forward.13C','failed'), ('nmr.forward.1H','completed'), ('nmr.retrieval.c.s2m','failed')]
    assert chat_service.tool.await_count == 2


def test_assigning_just_predicted_proton_peaks(chat_service):
    chat_service.tool = AsyncMock(side_effect=[{'records':[{'prediction_ppm':[1.2]}]}, {'assignments':[]}])
    out = asyncio.run(chat_service.agent(None, 'run', {'prompt':'算完乙醇的氢谱后给峰做归属'}))
    assert out['tasks'] == ['nmr.forward.1H','nmr.assignment']
    assert out['task_outcomes'][1]['inputs'] == {'smiles':'CCO','nucleus':'1H','peaks_ppm':[1.2]}


@pytest.mark.parametrize('llm', [False, True])
def test_two_named_assignments_reuse_both_forward_spectra(chat_service, llm):
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    tasks = ['nmr.forward.1H','nmr.forward.13C','nmr.assignment','nmr.assignment']
    if llm:
        chat_service.key = 'test'
        chat_service.completion_stream = Mock(side_effect=[
            *[_provider_call(task) for task in tasks], {'choices':[{'message':{'content':'Done'}}]}])
    chat_service.tool = AsyncMock(side_effect=[{'records':[{'prediction_ppm':[1.2]}]},
                                              {'records':[{'prediction_ppm':[18.1]}]},
                                              {'assignments':[]}, {'assignments':[]}])
    prompt = '先预测乙醇的氢谱和碳谱，然后做氢谱和碳谱归属'
    result = asyncio.run(chat_service.agent(session,'run',{'prompt':prompt}))
    assert result['tasks'] == tasks and chat_service.tool.await_count == 4
    assert [(row['inputs']['nucleus'], row['inputs']['peaks_ppm']) for row in result['task_outcomes'][2:]] == [
        ('1H',[1.2]),('13C',[18.1])]


@pytest.mark.parametrize('next_step', ['做苯的氢谱归属', '做乙醇在DMSO-d6中的氢谱归属', '重新预测氢谱并做氢谱归属'])
def test_fresh_assignment_has_its_own_prediction(service, next_step):
    info = service._analyze_harness_input('run','先预测乙醇在CDCl3中的氢谱，然后' + next_step)
    assert [t for t, _ in info['steps']] == ['nmr.forward.1H','nmr.forward.1H','nmr.assignment']


@pytest.mark.parametrize('choice,energy', [('苯的那张',5.7),('第二张',4.8)])
def test_choose_molecule_within_one_request(chat_service, choice, energy):
    ask = '分别预测苯和乙醇的 UV-Vis，再按这张谱检索 {"candidates":["CCO","CCC"]}'
    chat_service.tool = AsyncMock(side_effect=[
        {'tddft_main_bands':[{'energy_ev':5.7}]}, {'tddft_main_bands':[{'energy_ev':4.8}]}, {'top_k':[]}])
    out = asyncio.run(chat_service.agent(None,'ask',{'prompt':ask}))
    assert out['clarification_kind'] == 'spectrum_choice' and chat_service.tool.await_count == 0
    chat_service.db.execute('insert into runs(id,payload) values (?,?)',('ask',json.dumps({'prompt':ask})))
    chat_service._finish_run('ask', out)
    out = asyncio.run(chat_service.agent(None,'answer',{'previous_run_id':'ask','prompt':choice}))
    assert out['tasks'] == ['uvvis.forward','uvvis.forward','uvvis.retrieval']
    assert out['task_outcomes'][2]['inputs'] == {'peaks_ev':[energy],'candidates':['CCO','CCC']}


def test_named_spectrum_precedes_most_recent_molecule(chat_service):
    chat_service.tool = AsyncMock(side_effect=[
        {'tddft_main_bands':[{'energy_ev':5.7}]}, {'tddft_main_bands':[{'energy_ev':4.8}]}, {'top_k':[]}])
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':
        '分别预测苯和乙醇的 UV-Vis，然后按苯的紫外谱检索 {"candidates":["CCO","CCC"]}'}))
    assert out['task_outcomes'][2]['inputs'] == {'peaks_ev':[5.7],'candidates':['CCO','CCC']}


@pytest.mark.parametrize('reference,index', [('按第一张谱检索',0),('用第二步的结果检索',1),('根据第3张谱检索',None)])
def test_numbered_spectrum_reference(service, reference, index):
    info = service._analyze_harness_input('run', '分别预测苯和乙醇的 UV-Vis，' + reference)
    if index is None:
        assert info['clarification']
    else:
        assert info['source_steps'] == {2:index}
        assert [task for task, _ in info['steps']] == ['uvvis.forward','uvvis.forward','uvvis.retrieval']


@pytest.mark.parametrize('prompt,source,result,target,inputs', [
    ('先预测乙醇的理论红外和拉曼，再计算苯的偶极矩，最后用前面的拉曼谱检索',
     'vibrational.forward', {'ir':[0.1]*1024, 'raman':[0.3]*1024},
     'vibrational.retrieval.raman', {'raman':[0.3]*1024}),
    ('先预测乙醇的实验红外，再计算苯的偶极矩，最后用前面的红外谱检索',
     'vibrational.exp_ir.forward', {'peaks_cm1':[1200,1500]},
     'vibrational.exp_ir.retrieval', {'peaks_cm1':[1200,1500]}),
])
def test_retrieval_uses_compatible_vibrational_representation(chat_service, prompt, source, result, target, inputs):
    chat_service.tool = AsyncMock(side_effect=[result, {'dipole':0.0}, {'top_k':[]}])
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert out['tasks'] == [source,'vibrational.dipole',target]
    assert out['task_outcomes'][2]['inputs'] == inputs


def test_retry_failed_step_retains_task_and_allows_new_molecule(chat_service):
    out = chat_pair(chat_service, 'predict dipole moment of benzene', 'repeat for ethanol',
                    [ValueError('worker unavailable'), {'dipole':1.2}])
    assert out['tasks'] == ['vibrational.dipole']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'smiles':'CCO'}


def test_prior_assignment_does_not_supply_unrelated_measured_peaks(chat_service):
    out = chat_pair(chat_service, 'Assign ethanol 13C peaks {"peaks_ppm":[17,53]}', 'do the same for benzene',
                    [{'assignments':[]}])
    assert out['transport'] == 'Input clarification'
    assert chat_service.tool.await_count == 1


def test_explicit_solvent_override_replaces_previous_condition(chat_service):
    out = chat_pair(chat_service, 'predict 13C NMR of benzene in CDCl3', 'Repeat in DMSO-d6',
                    [{'records':[{'prediction_ppm':[120]}]}, {'records':[{'prediction_ppm':[119]}]}])
    assert out['task_outcomes'][0]['inputs'] == {'smiles':'c1ccccc1','solvent':'DMSO-d6'}


def test_unknown_replacement_does_not_execute_previous_molecule(chat_service):
    out = chat_pair(chat_service, 'predict dipole moment of benzene', 'do the same for unknowncompound',
                    [{'dipole':0.0}])
    assert out['tasks'] == [] and chat_service.tool.await_count == 1


def test_llm_uses_followup_molecule_and_grounded_peak_values(chat_service):
    result = {'tasks':['uvvis.forward'],'results':[{'tddft_main_bands':[{'energy_ev':4.91}]}],
              'task_outcomes':[{'status':'completed','task':'uvvis.forward','inputs':{'smiles':'CCO'}}]}
    chat_service.db.execute('insert into runs(id,status,result) values (?,?,?)',('prior','completed',json.dumps(result)))
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    call = {'id':'uv','function':{'name':'spectra_predict','arguments':'{"task":"uvvis.retrieval","inputs":{}}'}}
    chat_service.completion_stream = Mock(side_effect=[
        {'choices':[{'message':{'tool_calls':[call]}}]}, {'choices':[{'message':{'content':'Ranked the candidates.'}}]}])
    chat_service.tool = AsyncMock(return_value={'top_k':[{'smiles':'CCO'}]})
    out = asyncio.run(chat_service.agent(session,'run',{'previous_run_id':'prior',
        'prompt':'Search using those peaks {"candidates":["CCO","COC"]}'}))
    assert out['tasks'] == ['uvvis.retrieval']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'peaks_ev':[4.91],'candidates':['CCO','COC']}


def test_answering_spectrum_choice_resumes_original_retrieval(chat_service):
    ask = '用刚才的峰检索 {"candidates":["CCO","CCC"]}'
    out = chat_pair(chat_service,'predict UV-Vis of ethanol then predict experimental IR of ethanol',
                    ask, [{'tddft_main_bands':[{'energy_ev':4.81}]},{'peaks_cm1':[1500]}])
    assert out['clarification_kind'] == 'spectrum_choice'
    chat_service.db.execute('insert into runs(id,payload) values (?,?)',
                            ('second',json.dumps({'kind':'agent','prompt':ask,'previous_run_id':'first'})))
    chat_service._finish_run('second',out)
    chat_service.tool = AsyncMock(return_value={'top_k':[{'smiles':'CCO'}]})
    out = asyncio.run(chat_service.agent(None,'third',{'prompt':'UV-Vis 那张','previous_run_id':'second'}))
    assert out['tasks'] == ['uvvis.retrieval']
    assert out['task_outcomes'][0]['inputs'] == {'peaks_ev':[4.81],'candidates':['CCO','CCC']}


@pytest.mark.parametrize('prompt,subjects', [
    ('预测乙醇和苯的偶极矩', ['CCO','c1ccccc1']),
    ('Predict dipole moments for benzene and ethanol', ['c1ccccc1','CCO']),
    ('计算乙醇、苯和甲苯的偶极矩', ['CCO','c1ccccc1','Cc1ccccc1']),
])
def test_coordinated_molecular_subjects(service,prompt,subjects):
    plan = service._analyze_harness_input('run',prompt)['steps']
    assert plan == [('vibrational.dipole', {'smiles':smiles}) for smiles in subjects]


@pytest.mark.parametrize('intents', [INTENTS, ZH_INTENTS], ids=['en','zh'])
def test_natural_language_triples(service, intents):
    for prompt, (a, b, c) in triples(intents):
        info = service._analyze_harness_input('run', prompt, True)
        assert not info['clarification'], prompt
        assert [(t,f.get('smiles')) for t,f in info['steps']] == [
            (a,'CCO'),(b,'c1ccccc1'),(c,'CC(=O)C')], prompt


@pytest.mark.parametrize('intents', [INTENTS, ZH_INTENTS], ids=['en','zh'])
def test_natural_language_coordinated_predictions(service, intents):
    """No embedded inputs. Check both scoped and shared tools against their requested names."""
    phrases = _prediction_phrases(intents)
    for a,b in itertools.product(ETHANOL_TASKS, repeat=2):
        x,y = phrases[a], phrases[b]
        if intents is INTENTS:
            separate = f'Predict {x} of ethanol and {y} of benzene'
            shared = f'Predict {x} and {y} of ethanol and benzene'
        else:
            separate = f'预测乙醇的{x}和苯的{y}'
            shared = f'预测乙醇和苯的{x}和{y}'
        info = service._analyze_harness_input('run', separate, True)
        assert not info['clarification'], separate
        assert [(t,f['smiles']) for t,f in info['steps']] == [(a,'CCO'),(b,'c1ccccc1')], separate
        info = service._analyze_harness_input('run', shared, True)
        assert not info['clarification'], shared
        expected = set(itertools.product({a,b}, ['CCO','c1ccccc1']))
        assert {(t,f['smiles']) for t,f in info['steps']} == expected, shared
        assert len(info['steps']) == len(expected), shared


@pytest.mark.parametrize('prompt,expected', [
    ('预测乙醇、苯的氢谱，苯甲酸、甲醇的碳谱',
     [('1H','CCO'),('1H','c1ccccc1'),('13C','O=C(O)c1ccccc1'),('13C','CO')]),
    ('请对苯和乙醇预测碳谱', [('13C','c1ccccc1'),('13C','CCO')]),
    ('预测乙醇、苯和丙酮的碳谱', [('13C','CCO'),('13C','c1ccccc1'),('13C','CC(=O)C')]),
    ('Predict 1H of ethanol, benzene and acetone', [('1H','CCO'),('1H','c1ccccc1'),('1H','CC(=O)C')]),
    ('先算苯和乙醇的氢谱，再算它们的碳谱',
     [('1H','c1ccccc1'),('1H','CCO'),('13C','c1ccccc1'),('13C','CCO')]),
    ('先预测乙醇的氢谱，再做苯的', [('1H','CCO'),('1H','c1ccccc1')]),
    ('Predict 1H NMR of ethanol then do the same for benzene', [('1H','CCO'),('1H','c1ccccc1')]),
    ('预测 CCO 的氢谱和 CCN 的碳谱', [('1H','CCO'),('13C','CCN')]),
    ('预测乙醇的氢谱和碳谱，以及苯的氢谱', [('1H','CCO'),('13C','CCO'),('1H','c1ccccc1')]),
    ('预测乙醇和苯的碳谱和氢谱，一一对应。', [('13C','CCO'),('1H','c1ccccc1')]),
    ('Predict 13C and 1H NMR of ethanol and benzene respectively', [('13C','CCO'),('1H','c1ccccc1')]),
    ('预测水和乙醇的氢谱', [('1H','O'),('1H','CCO')]),
    ('预测乙醇和甲烷的氢谱', [('1H','CCO'),('1H','C')]),
    ('预测乙醇的氢谱，苯的碳谱，分别给出积分', [('1H','CCO'),('13C','c1ccccc1')]),
])
def test_coordinated_lists_keep_their_own_molecules(service, prompt, expected):
    info = service._analyze_harness_input('run',prompt,True)
    assert not info['clarification']
    assert info['steps'] == [('nmr.forward.'+nucleus, {'smiles':smiles}) for nucleus,smiles in expected]


@pytest.mark.parametrize('prompt,expected', [
    ('预测乙醇在 CDCl3 中的氢谱和苯在 DMSO-d6 中的碳谱',
     [('1H','CCO','CDCl3'),('13C','c1ccccc1','DMSO-d6')]),
    ('Predict 1H of ethanol in CDCl3 and benzene in DMSO-d6',
     [('1H','CCO','CDCl3'),('1H','c1ccccc1','DMSO-d6')]),
    ('预测乙醇在 CDCl3 和 DMSO-d6 中的氢谱',
     [('1H','CCO','CDCl3'),('1H','CCO','DMSO-d6')]),
    ('预测乙醇在 CDCl3 中的氢谱和在 DMSO-d6 中的碳谱',
     [('1H','CCO','CDCl3'),('13C','CCO','DMSO-d6')]),
    ('Predict 1H of ethanol and acetone in CDCl3 and DMSO-d6 respectively',
     [('1H','CCO','CDCl3'),('1H','CC(=O)C','DMSO-d6')]),
    ('预测乙醇的1H和苯的13C，溶剂都是DMSO-d6',
     [('1H','CCO','DMSO-d6'),('13C','c1ccccc1','DMSO-d6')]),
    ('Predict 1H NMR of ethanol and 13C NMR of benzene, both in CDCl3',
     [('1H','CCO','CDCl3'),('13C','c1ccccc1','CDCl3')]),
])
def test_subject_solvent_scope(service, prompt, expected):
    info = service._analyze_harness_input('run', prompt, True)
    assert not info['clarification']
    assert info['steps'] == [('nmr.forward.'+nucleus, dict(smiles=smiles, solvent=solvent))
                             for nucleus,smiles,solvent in expected]


@pytest.mark.parametrize('prompt', [
    '计算乙醇和未知化合物的偶极矩', '预测乙醇的氢谱和UnknownCompound的碳谱',
    '给乙醇和苯的氢谱归属 1.1, 2.2 ppm',
    '预测苯、乙醇、丙酮的氢谱，碳谱一一对应',
    'Predict 1H NMR of ethanol and unrecognizedalkane',
])
def test_unresolved_list_member_never_borrows_known_molecule_or_peaks(chat_service, prompt):
    chat_service.key = 'test'
    chat_service.tool = AsyncMock()
    result = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert result['transport'] == 'Input clarification'
    chat_service.tool.assert_not_awaited()


@pytest.mark.parametrize('mode', ['direct','provider','interrupted','failed_first','failed_second'])
def test_assign_each_uses_the_right_prediction_and_never_retries_a_failed_source(chat_service, mode):
    prompt = '先预测乙醇的氢谱和苯的碳谱，然后分别做峰归属。'
    tasks = ['nmr.forward.1H','nmr.forward.13C','nmr.assignment','nmr.assignment']
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    if mode in ('provider','interrupted'):
        chat_service.key = 'test'
        messages = [_provider_call(t,call_id=str(i)) for i,t in enumerate(tasks)]
        if mode == 'interrupted':
            messages = [*messages[:2], RuntimeError('HTTP 429')]
        chat_service.completion_stream = Mock(side_effect=[*messages,{'choices':[{'message':{'content':'Done'}}]}])
    values = [{'records':[{'prediction_ppm':[1.237,3.512]}]}, {'records':[{'prediction_ppm':[128.13]}]}]
    if mode.startswith('failed_'):
        values[0 if mode == 'failed_first' else 1] = RuntimeError('worker unavailable')
    chat_service.tool = AsyncMock(side_effect=[*values,{'assignments':[]},{'assignments':[]}])
    result = asyncio.run(chat_service.agent(session,'run',{'prompt':prompt}))
    assert [row['task'] for row in result['task_outcomes']] == tasks
    expected = [('CCO','1H',[1.237,3.512]),('c1ccccc1','13C',[128.13])]
    if mode == 'failed_first':
        expected = expected[1:]
    elif mode == 'failed_second':
        expected = expected[:1]
    assert chat_service.tool.await_count == 2 + len(expected)
    assert [call.args[2]['inputs'] for call in chat_service.tool.await_args_list[2:]] == [
        dict(smiles=s,nucleus=n,peaks_ppm=p) for s,n,p in expected]
    assert [r['status'] for r in result['task_outcomes'][:2]] == [r['status'] for r in result['task_outcomes'][2:]]


def test_assign_each_can_use_saved_predictions_across_turns(chat_service):
    out = chat_pair(chat_service, '预测乙醇的氢谱和苯的碳谱','用刚才的峰分别做归属',[
        {'records':[{'prediction_ppm':[1.18123]}]}, {'records':[{'prediction_ppm':[128.03123]}]},
        {'assignments':[]}, {'assignments':[]}])
    assert [r['inputs'] for r in out['task_outcomes']] == [
        {'smiles':'CCO','nucleus':'1H','peaks_ppm':[1.18123]},
        {'smiles':'c1ccccc1','nucleus':'13C','peaks_ppm':[128.03123]}]


def test_plural_subjects_keep_order_after_reload_and_repeated_nuclei(chat_service):
    result = chat_pair(chat_service, '预测苯和乙醇的氢谱和碳谱','再算它们的偶极矩',
                       [{'records':[{'prediction_ppm':[n]}]} for n in range(4)] + [{'dipole':0},{'dipole':1}])
    assert [(o['task'],o['inputs']['smiles']) for o in result['task_outcomes']] == [
        ('vibrational.dipole','c1ccccc1'), ('vibrational.dipole','CCO')]


def test_plural_reference_across_distinct_clauses(service):
    info = service._analyze_harness_input('run','先算乙醇的偶极矩，然后算苯的偶极矩，最后计算它们的极化率')
    assert info['steps'] == [(t, {'smiles':s}) for t in ('vibrational.dipole','vibrational.polarizability')
                             for s in ('CCO','c1ccccc1')]


def test_repeat_a_shared_list_for_one_new_molecule(service):
    info = service._analyze_harness_input('run','分别预测乙醇、苯的红外和紫外光谱，再用甲醇重复一遍')
    assert info['steps'] == [(t, {'smiles':s}) for s in ('CCO','c1ccccc1','CO')
                             for t in ('vibrational.forward','uvvis.forward')]


@pytest.mark.parametrize('prompt', [
    '预测乙醇的氢谱和苯的碳谱并分别做归属',
    '预测乙醇的氢谱、苯的碳谱，分别给出峰归属',
    'Predict 1H NMR of ethanol and 13C NMR of benzene then assign both spectra',
])
def test_scoped_assignments_bind_each_source(service, prompt):
    info = service._analyze_harness_input('run',prompt,True)
    assert not info['clarification']
    assert info['source_steps'] == {2:0,3:1}
    assert [t for t,_ in info['steps']] == ['nmr.forward.1H','nmr.forward.13C','nmr.assignment','nmr.assignment']


@pytest.mark.parametrize('retry', ['ok','malformed','persistent'])
def test_summary_uses_executed_inputs_and_cannot_dispatch_more_tools(chat_service, retry):
    chat_service.key = 'test'
    tool = SimpleNamespace(input_schema={'properties':{}}, name='spectra_predict', description='predict')
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[tool])))
    calls = [_provider_call('nmr.forward.1H'), _provider_call('nmr.forward.13C','', 'second')]
    repeated = _provider_call('nmr.forward.1H','{"smiles":"CCO"}','bad')
    if retry != 'ok':
        calls.append(repeated)
    calls.append(repeated if retry == 'persistent' else {'choices':[{'message':{'content':'计算完毕'}}]})
    chat_service.completion_stream = Mock(side_effect=calls)
    chat_service.tool = AsyncMock(side_effect=[{'records':[{'prediction_ppm':[1.18123]}]},
                                              {'records':[{'prediction_ppm':[128.03123]}]}])
    chat_service.event = Mock()
    result = asyncio.run(chat_service.agent(session,'run',{'prompt':
        '预测乙醇在 CDCl3 中的氢谱和苯在 DMSO-d6 中的碳谱'}))
    assert chat_service.tool.await_count == 2
    assert len(result['results']) == 2 and len(result['usage']) == (3 if retry == 'ok' else 4)
    assert not any(c.args[1]=='tool_error' for c in chat_service.event.call_args_list)
    summary = chat_service.completion_stream.call_args_list[2]
    assert summary.args[2] == []
    assert [m['role'] for m in summary.args[1]] == ['system','user']
    assert 'suggested_calls' not in str(summary.args[1])
    rows = json.loads(summary.args[1][-1]['content'])['completed_results']
    assert [r['inputs'] for r in rows] == [
        {'smiles':'CCO','solvent':'CDCl3'}, {'smiles':'c1ccccc1','solvent':'DMSO-d6'}]
    assert [r['result'] for r in rows] == result['results']
    if retry == 'persistent':
        assert result['task_outcomes'][-1]['task'] == 'LLM'
        assert result['task_outcomes'][-1]['status'] == 'failed'
    else:
        assert result['answer'] == '计算完毕'


def test_specific_property_question_requires_prediction(service):
    plan = service._analyze_harness_input('run','What is the dipole moment of ethanol?', True)['steps']
    assert plan == [('vibrational.dipole',{'smiles':'CCO'})]
    assert not service._analyze_harness_input('run','What is the purpose of UV-Vis for ethanol?',True)['steps']


def test_selecting_compound_resolves_same_modality_ambiguity(chat_service):
    ask = '用刚才的峰检索 {"candidates":["CCO","CCC"]}'
    out = chat_pair(chat_service,'predict UV-Vis of ethanol and benzene',ask,[
        {'tddft_main_bands':[{'energy_ev':4.8}]}, {'tddft_main_bands':[{'energy_ev':5.7}]}])
    assert out['clarification_kind'] == 'spectrum_choice'
    chat_service.db.execute('insert into runs(id,payload) values (?,?)',
                            ('second',json.dumps({'prompt':ask,'previous_run_id':'first'})))
    chat_service._finish_run('second',out)
    chat_service.tool = AsyncMock(return_value={'top_k':[{'smiles':'CCC'}]})
    out = asyncio.run(chat_service.agent(None,'third',{'prompt':'苯的那张','previous_run_id':'second'}))
    assert out['tasks'] == ['uvvis.retrieval']
    assert out['task_outcomes'][0]['inputs']['peaks_ev'] == [5.7]


@pytest.mark.parametrize('explicit_json', [False, True])
def test_accidental_tool_json_is_replaced_without_repeat_calls(chat_service, explicit_json):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    raw = '{"task":"vibrational.dipole","records":[]}'
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.dipole'),
        _provider_call('vibrational.polarizability', call_id='second'),
        {'choices':[{'message':{'content':raw}}]},
    ])
    values = [{'dipole_moment_debye':1.608}, {'isotropic_polarizability_a3':7.862}]
    chat_service.tool = AsyncMock(side_effect=values)
    prompt = '先计算乙醇的偶极矩，然后计算乙醇的极化率。'
    if explicit_json:
        prompt += '请以JSON格式输出。'
    out = asyncio.run(chat_service.agent(session, 'run', {'prompt':prompt}))
    assert out['tasks'] == ['vibrational.dipole', 'vibrational.polarizability']
    assert out['results'] == values
    assert chat_service.tool.await_count == 2 and chat_service.completion_stream.call_count == 3
    if explicit_json:
        assert out['answer'] == raw
    else:
        assert '1.608 D' in out['answer'] and '7.862 Å³' in out['answer'] and raw not in out['answer']


def test_summary_for_three_nmr_tools_is_based_on_saved_peaks():
    outcomes = [{'task':name, 'status':'completed', 'inputs':{'smiles':'CCO'}}
                for name in ['nmr.forward.1H', 'nmr.forward.13C', 'nmr.hsqc.transpeaknet']]
    results = [
        {'records':[{'total_protons':6, 'peaks':[{'shift_ppm':1.21, 'atom_indices':[0],
                                                 'integral_label':'3H', 'multiplicity':'t'}]}]},
        {'records':[{'peaks':[{'shift_ppm':18.35, 'atom_indices':[0]}]}]},
        {'hsqc_predicted':[{'carbon_atom_index':0, 'ppm':[18.42,1.22]}], 'solvent':'CDCl3'},
    ]
    assert serve._echoed_tool_output('```json\n{"task": "nmr.forward.1H"}\n```', '预测三谱')
    assert not serve._echoed_tool_output('预测结果如下。', '预测三谱')
    text = serve._summarize_completed_steps(outcomes, results, True)
    for token in ['1.210 ppm', '18.35 ppm', 'HSQC', '18.42 ppm', '1.220 ppm']:
        assert token in text


@pytest.mark.parametrize('followup, task, smiles', [
    ('再算碳谱', 'nmr.forward.13C', 'CCO'),
    ('那碳谱呢？', 'nmr.forward.13C', 'CCO'),
    ('那换成苯呢？', 'nmr.forward.1H', 'c1ccccc1'),
    ('苯呢？', 'nmr.forward.1H', 'c1ccccc1'),
    ('Same for benzene', 'nmr.forward.1H', 'c1ccccc1'),
])
@pytest.mark.parametrize('with_run_id', [False, True])
def test_short_question_preserves_subject_or_task(chat_service, followup, task, smiles, with_run_id):
    prompt = '预测乙醇的氢谱'
    spectrum = {'records':[{'prediction_ppm':[1.2, 3.6]}]}
    if with_run_id:
        out = chat_pair(chat_service, prompt, followup, [spectrum, spectrum])
    else:
        chat_service.tool = AsyncMock(return_value=spectrum)
        out = asyncio.run(chat_service.agent(None, 'second', {
            'prompt': followup, 'history': [{'role': 'user', 'content': prompt},
                                          {'role': 'assistant', 'content': '苯是另一种分子。'}]}))
    assert out['tasks'] == [task]
    assert chat_service.tool.await_args.args[2]['inputs']['smiles'] == smiles


@pytest.mark.parametrize('first, second', [
    ('预测乙醇和苯的氢谱', '再算它的碳谱'),
    ('预测乙醇的氢谱', '再算未知新物质ABC-999的碳谱'),
    ('预测乙醇的氢谱', '用刚才的峰归属'),
    ('氢谱检索候选 CCO', '再算它的碳谱'),
])
def test_text_history_does_not_guess_peaks_or_ambiguous_subject(chat_service, first, second):
    chat_service.tool = AsyncMock(return_value={})
    out = asyncio.run(chat_service.agent(None, 'second', {
        'prompt': second, 'history': [{'role':'user', 'content': first},
                                     {'role':'assistant', 'content':'CCO predicted peaks 1.2, 3.6 ppm'}]}))
    chat_service.tool.assert_not_awaited()
    assert out['answer'].strip()


def test_history_only_split_peak_clarification(chat_service):
    chat_service.tool = AsyncMock(return_value={'assignments': []})
    history = []
    for prompt in ['乙醇的氢谱和碳谱归属：1.2, 3.6, 18, 58', '¹H: 1.2, 3.6 ppm']:
        out = asyncio.run(chat_service.agent(None, 'first', {'prompt': prompt, 'history': history}))
        assert out.get('clarification_kind') == 'assignment_labels'
        chat_service.tool.assert_not_awaited()
        history.extend([{'role':'user', 'content':prompt}, {'role':'assistant', 'content':out['answer']}])
    out = asyncio.run(chat_service.agent(None, 'last', {'prompt':'¹³C: 18, 58 ppm', 'history':history}))
    assert out['tasks'] == ['nmr.assignment', 'nmr.assignment']
    inputs = [call.args[2]['inputs'] for call in chat_service.tool.await_args_list]
    assert {row['nucleus']: row['peaks_ppm'] for row in inputs} == {'1H':[1.2,3.6], '13C':[18,58]}


def test_llm_previous_assignment_preserves_precision_and_provenance(chat_service):
    exact = [18.491234, 59.023456]
    previous = {
        'tasks':['nmr.forward.13C'], 'results':[{'records':[{'prediction_ppm':exact}]}],
        'task_outcomes':[{'status':'completed','task':'nmr.forward.13C','inputs':{'smiles':'CCO'}}],
    }
    chat_service.db.execute('insert into runs(id,status,result) values (?,?,?)',('prior','completed',json.dumps(previous)))
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    call = {'id':'nmr','function':{'name':'spectra_predict','arguments':json.dumps({
        'task':'nmr.assignment', 'inputs':{'smiles':'CCO','nucleus':'13C','peaks_ppm':[18.49,59.02]}})}}
    chat_service.completion_stream = Mock(side_effect=[
        {'choices':[{'message':{'tool_calls':[call]}}]}, {'choices':[{'message':{'content':'归属上一轮预测峰。'}}]}])
    chat_service.tool = AsyncMock(return_value={'assignments':[]})
    out = asyncio.run(chat_service.agent(session,'run',{'previous_run_id':'prior', 'prompt':'用刚才的峰归属'}))
    first = chat_service.completion_stream.call_args_list[0].args[1][1]['content']
    hint = json.loads(first[first.index('{"recognized_molecule"'):])
    assert hint['assignment_workflow'] == 'direct_assignment_only'
    assert hint['detected_peaks_ppm'] == exact
    assert hint['suggested_calls'][0]['peak_source'] == 'previous_prediction'
    assert not out.get('provider_error') and out['tasks'] == ['nmr.assignment']
    assert chat_service.tool.await_count == 1
    assert chat_service.tool.await_args.args[2]['inputs']['peaks_ppm'] == exact


def upload_data(**values):
    return {key:{'domain':'experimental', 'values':data} for key, data in values.items()}


_UPLOAD_H = [-0.125678, 1.18247, 3.64891]
_UPLOAD_C = [18.49123, 58.02468]
_UPLOAD_HC = upload_data(nmr_h=_UPLOAD_H, nmr_c=_UPLOAD_C)
_UPLOAD_IR = [0.] * 512 + [1.] + [0.] * 511
_UPLOAD_RAMAN = [0.] * 321 + [1.] + [0.] * 702


@pytest.mark.parametrize('prompt', [
    '请对乙醇的氢谱和碳谱分别进行峰归属',
    '请对乙醇的氢谱归属，然后做碳谱归属',
    'Assign these spectra for ethanol',
    '帮我给乙醇实测峰做归属，不要预测',
])
def test_upload_binds_both_assignments_without_forward(service, prompt):
    info = service._analyze_harness_input('test',prompt,True,spectra=_UPLOAD_HC)
    assert not info['clarification']
    assert info['steps'] == [
        ('nmr.assignment', {'smiles':'CCO', 'nucleus':'1H', 'peaks_ppm':_UPLOAD_H}),
        ('nmr.assignment', {'smiles':'CCO', 'nucleus':'13C', 'peaks_ppm':_UPLOAD_C})]


def test_upload_preserves_scope_in_mixed_request(service):
    info = service._analyze_harness_input('test','先预测苯的偶极矩，再给乙醇的氢谱做归属',True,spectra=_UPLOAD_HC)
    assert info['steps'] == [
        ('vibrational.dipole', {'smiles':'c1ccccc1'}),
        ('nmr.assignment', {'smiles':'CCO', 'nucleus':'1H', 'peaks_ppm':_UPLOAD_H})]
    assert serve._extract_molecule_from_prompt('请对苯二甲酸的氢谱做归属', None, resolve_names=False)[0] != 'c1ccccc1'


@pytest.mark.parametrize('prompt,reverse', [
    ('请对乙醇的氢谱、苯的碳谱，分别做峰归属。请简述结果。',False),
    ('对乙醇的实测氢谱和苯的实测碳谱分别做归属，不要预测',False),
    ('给 CCO 的 1H 和 c1ccccc1 的 13C 做归属',False),
    ('用氢谱给乙醇做归属，用碳谱给苯做归属',False),
    ('给苯的碳谱和乙醇的氢谱分别做归属',True),
    ('请对苯的碳谱和乙醇的氢谱分别做归属',True),
    ('请用附件对苯的碳谱和乙醇的氢谱分别做归属',True),
    ('Assign the 1H of ethanol, then the 13C of benzene.',False),
    ('Assign the 1H NMR of ethanol and the 13C NMR of benzene',False),
    ('Assign the uploaded 13C NMR of benzene and 1H NMR of ethanol, respectively.',True),
])
def test_upload_separate_named_assignments(service, prompt, reverse):
    info = service._analyze_harness_input('test',prompt,True,spectra=_UPLOAD_HC)
    expected = [
        ('nmr.assignment', {'smiles':'CCO','nucleus':'1H','peaks_ppm':_UPLOAD_H}),
        ('nmr.assignment', {'smiles':'c1ccccc1','nucleus':'13C','peaks_ppm':_UPLOAD_C})]
    assert not info['clarification'] and info['ordered'] and not info['chain_assign']
    assert info['steps'] == (expected[::-1] if reverse else expected)


def test_upload_ordered_molecule_pairs(service):
    names = [('乙醇','ethanol'),('苯','benzene'),('甲苯','toluene'),('丙酮','acetone'),
             ('苯甲酸','benzoic acid'),('对苯二甲酸','terephthalic acid'),('阿司匹林','aspirin')]
    for left,right in itertools.permutations(names,2):
        for labels in [('氢谱','1H',_UPLOAD_H),('碳谱','13C',_UPLOAD_C)]:
            other = ('碳谱','13C',_UPLOAD_C) if labels[1] == '1H' else ('氢谱','1H',_UPLOAD_H)
            for prompt in (f'请对{left[0]}的{labels[0]}、{right[0]}的{other[0]}，分别做峰归属。',
                           f'Assign the {labels[1]} NMR of {left[1]} and the {other[1]} NMR of {right[1]}.'):
                info = service._analyze_harness_input(None,prompt,True,spectra=_UPLOAD_HC)
                assert not info['clarification'],prompt
                assert info['steps'] == [
                    ('nmr.assignment',{'smiles':serve.COMMON_MOLECULES[name[0]],'nucleus':nuc,'peaks_ppm':values})
                    for name,(_,nuc,values) in [(left,labels),(right,other)]],prompt


def test_upload_reuses_one_list_only_when_explicitly_shared(service):
    info = service._analyze_harness_input(None,'用同一张氢谱分别给乙醇和苯做归属',True,spectra=_UPLOAD_HC)
    assert not info['clarification']
    assert info['steps'] == [
        ('nmr.assignment',{'smiles':smiles,'nucleus':'1H','peaks_ppm':_UPLOAD_H})
        for smiles in ('CCO','c1ccccc1')]


def test_upload_after_predictions_uses_each_nucleus_subject(service):
    prompt = '先预测乙醇的氢谱和苯的碳谱，然后用上传的谱分别归属'
    info = service._analyze_harness_input(None,prompt,True,spectra=_UPLOAD_HC)
    assert not info['clarification'] and not info['source_steps']
    assert info['steps'] == [
        ('nmr.forward.1H',{'smiles':'CCO'}), ('nmr.forward.13C',{'smiles':'c1ccccc1'}),
        ('nmr.assignment',{'smiles':'CCO','nucleus':'1H','peaks_ppm':_UPLOAD_H}),
        ('nmr.assignment',{'smiles':'c1ccccc1','nucleus':'13C','peaks_ppm':_UPLOAD_C})]


@pytest.mark.parametrize('prompt,solvents', [
    ('给乙醇的氢谱和苯的碳谱分别归属，均用 CDCl3', ['CDCl3','CDCl3']),
    ('给乙醇在 D2O 中的氢谱和苯在 CDCl3 中的碳谱分别做归属', ['D2O','CDCl3']),
])
def test_upload_assignment_solvents(service, prompt, solvents):
    info = service._analyze_harness_input('test',prompt,True,spectra=_UPLOAD_HC)
    assert not info['clarification']
    assert [f['solvent'] for _,f in info['steps']] == solvents


@pytest.mark.parametrize('prompt,first', [
    ('预测乙醇的氢谱和给苯的碳谱做归属',True),
    ('给苯的碳谱做归属并预测乙醇的氢谱',False),
    ('Assign the 13C of benzene and predict the 1H of ethanol',False),
])
def test_upload_forward_and_assignment_with_distinct_molecules(service,prompt,first):
    info = service._analyze_harness_input('test',prompt,True,spectra=_UPLOAD_HC)
    steps = [('nmr.forward.1H',{'smiles':'CCO'}),
             ('nmr.assignment',{'smiles':'c1ccccc1','nucleus':'13C','peaks_ppm':_UPLOAD_C})]
    assert not info['clarification']
    assert info['steps'] == (steps if first else steps[::-1])


@pytest.mark.parametrize('prompt', [
    '先预测乙醇的氢谱，然后用预测结果做归属',
    '先预测乙醇氢谱，再用预测的氢谱给乙醇归属',
    'Predict the 1H NMR of ethanol, then assign the predicted peaks',
])
def test_upload_does_not_override_requested_prediction(service, prompt):
    info = service._analyze_harness_input('test',prompt,True,spectra=_UPLOAD_HC)
    assert not info['clarification'] and info['source_steps'] == {1:0}
    assert info['steps'] == [('nmr.forward.1H',{'smiles':'CCO'}),
                             ('nmr.assignment',{'smiles':'CCO','nucleus':'1H'})]


@pytest.mark.parametrize('prompt', [
    '根据乙醇的氢谱和苯的碳谱做联合检索，候选 CCO 和 COC',
    '给乙醇的氢谱和苯的碳谱归属，然后用两张谱联合检索候选 CCO 和 COC',
    '先给乙醇的氢谱做归属，再给苯的氢谱做归属',
    'Assign 1H of ethanol and then assign 1H of benzene',
    '给乙醇的实测氢谱和未知分子的实测碳谱做归属',
    '给乙醇的氢谱归属，再给未知分子的碳谱做归属',
    '给乙醇的氢谱归属，然后给XYZABC的碳谱归属',
    '给乙醇的氢谱和XYZABC的实测碳谱做归属',
    '先预测乙醇的氢谱和苯的氢谱，然后用上传的氢谱分别做归属',
    '给乙醇和苯的氢谱和碳谱分别做归属',
])
def test_conflicting_upload_subjects_stop_before_execution(chat_service, prompt):
    chat_service.key = 'test'
    chat_service.tool = AsyncMock()
    out = asyncio.run(chat_service.agent(None,'test',{'prompt':prompt,'spectra':_UPLOAD_HC}))
    assert out['transport'] == 'Input clarification' and not out['tasks']
    chat_service.tool.assert_not_awaited()


@pytest.mark.parametrize('has_llm', [True, False])
def test_workbench_butyronitrile_hsqc_only(service, has_llm):
    prompt = '请预测丁腈 (CCCC#N) 在 CDCl3 中的 ¹H–¹³C 2D HSQC 交叉峰与碳原子编号。'
    info = service._analyze_harness_input('test', prompt, has_llm)
    assert info['requested_task_names'] == ['nmr.hsqc.transpeaknet']
    assert info['steps'] == [('nmr.hsqc.transpeaknet', {'smiles': 'CCCC#N', 'solvent': 'CDCl3'})]


@pytest.mark.parametrize('prompt, expected', [
    ('预测乙醇的¹H–¹³C 2D HMBC', [('nmr.hmbc.forward', 'CCO')]),
    ('Predict 13C/1H 2D HMBC of ethanol', [('nmr.hmbc.forward', 'CCO')]),
    ('预测乙醇的 ¹³C—¹H 二维HSQC', [('nmr.hsqc.transpeaknet', 'CCO')]),
    ('预测乙醇的 1H-13C HSQC 和苯的碳谱', [('nmr.hsqc.transpeaknet', 'CCO'), ('nmr.forward.13C', 'c1ccccc1')]),
    ('预测乙醇的¹H–¹³C 2D HMBC 和氢谱', [('nmr.hmbc.forward', 'CCO'), ('nmr.forward.1H', 'CCO')]),
    ('Predict 1H-13C HSQC and 13C NMR of ethanol', [('nmr.hsqc.transpeaknet', 'CCO'), ('nmr.forward.13C', 'CCO')]),
    ('预测乙醇的氢谱、碳谱和 ¹H–¹³C 2D HSQC', [('nmr.hsqc.transpeaknet', 'CCO'), ('nmr.forward.1H', 'CCO'), ('nmr.forward.13C', 'CCO')]),
    ('预测乙醇的 1H/13C NMR', [('nmr.forward.1H', 'CCO'), ('nmr.forward.13C', 'CCO')]),
])
def test_axes_leave_explicit_one_dimensional_requests(service, prompt, expected):
    info = service._analyze_harness_input('test', prompt, True)
    assert [(task, fields.get('smiles')) for task, fields in info['steps']] == expected


@pytest.mark.parametrize('prompt, task', [
    ('对乙醇作 HSQC 归属','nmr.hsqc.transpeaknet'),
    ('请做乙醇的¹H-¹³C HSQC归属','nmr.hsqc.transpeaknet'),
    ('请做乙醇的¹H–¹³C 2D HSQC归属','nmr.hsqc.transpeaknet'),
    ('用HSQC交叉峰检索结构','nmr.hsqc.retrieval'),
])
def test_upload_hsqc_preserves_carbon_first(service,prompt,task):
    pairs = [[18.49123,1.18247], [58.02468,3.64891]]
    info = service._analyze_harness_input('test',prompt,True,spectra=upload_data(hsqc_peaks=pairs))
    assert not info['clarification'] and not info['chain_assign']
    assert [t for t, _ in info['steps']] == [task]
    assert info['steps'][0][1]['hsqc_peaks'] == pairs


@pytest.mark.parametrize('prompt, spectra', [
    ('帮我归属乙醇碳谱', upload_data(nmr_h=_UPLOAD_H)),
    ('帮我归属乙醇氢谱 1.2,3.8 ppm', _UPLOAD_HC),
    ('用红外和拉曼计算能隙',upload_data(ir=_UPLOAD_IR)),
    ('用实测红外峰检索',{'ir':{'domain':'theoretical','values':_UPLOAD_IR}}),
    ('用附件归属乙醇',upload_data(nmr_h=_UPLOAD_H,hsqc_peaks=[[18.,1.2]])),
])
def test_inconsistent_upload_never_falls_back_to_prediction(chat_service, prompt, spectra):
    chat_service.tool = AsyncMock()
    result = asyncio.run(chat_service.agent(None,'test',{'prompt':prompt,'spectra':spectra}))
    assert result['transport'] == 'Input clarification' and not result['tasks']
    chat_service.tool.assert_not_awaited()


@pytest.mark.parametrize('prompt, task, keys', [
    ('帮我从实测红外谱预测能隙','vibrational.gap.ir',{'ir'}),
    ('根据拉曼计算能隙','vibrational.gap.raman',{'raman'}),
    ('用IR、拉曼和氢谱碳谱计算能隙','vibrational.gap.ir_raman_hc',{'ir','raman','nmr_h','nmr_c'}),
    ('用红外和拉曼检索候选结构','vibrational.retrieval',{'ir','raman'}),
    ('根据实测红外检索候选','vibrational.exp_ir.retrieval',{'peaks_cm1'}),
    ('用精确质量和核磁位移推断分子式','multispectral.formula', {'nmr_h','nmr_c'}),
    ('做多谱联合结构解析','multispectral.elucidate',{'nmr_h','nmr_c'}),
])
def test_spectrum_upload_channel_selection(service,prompt,task,keys):
    spectra = {**_UPLOAD_HC,**upload_data(ir=_UPLOAD_IR,raman=_UPLOAD_RAMAN)}
    if task == 'vibrational.retrieval':
        prompt += ' {"candidates":["CCO","COC"]}'
    info = service._analyze_harness_input('test',prompt,True,spectra=spectra)
    assert not info['clarification']
    assert [t for t,_ in info['steps']] == [task]
    inputs = dict(info['steps'][0][1])
    if task == 'vibrational.retrieval':
        assert inputs.pop('candidates') == ['CCO','COC']
    expected = {k: spectra[k]['values'] if k in spectra else [400+512*3600/1023] for k in keys}
    assert inputs == expected


def test_analyze_attached_measurement_does_not_predict_again(service):
    result = service._analyze_harness_input('test', '帮我分析乙醇的氢谱和碳谱', True, spectra=_UPLOAD_HC)
    assert not result['steps'] and result['no_tools_requested']


@pytest.mark.parametrize('prompt,reply,task', [
    ('归属这两张谱','CCO','nmr.assignment'),
    ('根据附件检索候选分子','["CCO","COC"]','nmr.retrieval.hc.s2m'),
    ('用这两张谱生成结构','C2H6O','nmr.generation.hc'),
])
def test_upload_survives_required_input_followup(chat_service,prompt,reply,task):
    chat_service.tool = AsyncMock(return_value={'value':1.0})
    payload = {'prompt':prompt, 'spectra':_UPLOAD_HC}
    first = asyncio.run(chat_service.agent(None,'first',payload))
    assert first.get('clarification_kind')
    chat_service.db.execute('insert into runs(id,payload) values (?,?)',('first',json.dumps(payload)))
    chat_service._finish_run('first', first)
    out = asyncio.run(chat_service.agent(None,'second',{'prompt':reply,'previous_run_id':'first'}))
    inputs = [call.args[2]['inputs'] for call in chat_service.tool.await_args_list]
    if task == 'nmr.assignment':
        assert out['tasks'] == [task,task]
        assert [row['peaks_ppm'] for row in inputs] == [_UPLOAD_H,_UPLOAD_C]
    else:
        assert out['tasks'] == [task]
        query = serve.nmr_query(inputs[0]['query'])
        assert query['h_nmr'][0]['chemical_shift'] == '-0.125678, 1.18247, 3.64891'
        assert query['c_nmr'][0]['chemical_shift'] == '18.49123, 58.02468'


@pytest.mark.parametrize('task,prompt,spectra,wrong,expected', [
    ('nmr.assignment','请对乙醇的氢谱归属',_UPLOAD_HC,
     {'nucleus':'1H','peaks_ppm':[1.18,3.65],'nmr_c':[65.]},
     {'smiles':'CCO','nucleus':'1H','peaks_ppm':_UPLOAD_H}),
    ('vibrational.gap.ir','用红外估算能隙',upload_data(ir=_UPLOAD_IR),
     {'ir':[0.5]*1024}, {'ir':_UPLOAD_IR}),
])
def test_model_cannot_replace_upload_or_see_full_grid(chat_service,task,prompt,spectra,wrong,expected):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    call = {'id':'mock','function':{'name':'spectra_predict','arguments':json.dumps({'task':task,'inputs':wrong})}}
    chat_service.completion_stream = Mock(side_effect=[
        {'choices':[{'message':{'tool_calls':[call]}}]}, {'choices':[{'message':{'content':'已完成。'}}]}])
    chat_service.tool = AsyncMock(return_value={'value':1.})
    out = asyncio.run(chat_service.agent(session,'run',{'prompt':prompt, 'spectra':spectra}))
    assert out['tasks'] == [task] and not out.get('provider_error')
    assert chat_service.tool.await_args.args[2]['inputs'] == expected
    hint = chat_service.completion_stream.call_args_list[0].args[1][1]['content']
    assert 'uploaded_spectra' in hint and 'experimental' in hint
    assert json.dumps(_UPLOAD_IR) not in hint


@pytest.mark.parametrize('prompt,task,expected', [
    ('预测乙醇的 QM9S 红外光谱', 'vibrational.forward', {'smiles':'CCO','reference_profile':'qm9s'}),
    ('按乙醇红外光谱算能隙', 'vibrational.gap.ir', {'smiles':'CCO'}),
    ('用红外谱估算能隙 ' + json.dumps({'ir':_UPLOAD_IR}), 'vibrational.gap.ir', {'ir':_UPLOAD_IR}),
])
def test_model_cannot_invent_vibrational_measurements_or_profile(chat_service,prompt,task,expected):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    wrong = {'ir':_UPLOAD_RAMAN,'reference_profile':'openspec' if task == 'vibrational.forward' else 'qm9s',
             'raman':_UPLOAD_IR,'nmr_h':[8.],'molecule':'C'}
    validation = _provider_call(task,wrong,'validate')
    validation['choices'][0]['message']['tool_calls'][0]['function']['name'] = 'spectra_validate'
    chat_service.event = Mock()
    chat_service.completion_stream = Mock(side_effect=[
        validation, _provider_call(task,wrong), {'choices':[{'message':{'content':'已完成。'}}]}])
    chat_service.tool = AsyncMock(return_value={'value':1.})
    out = asyncio.run(chat_service.agent(session,'run',{'prompt':prompt}))
    assert out['tasks'] == [task] and not out.get('provider_error')
    assert chat_service.tool.await_args.args[2]['inputs'] == expected
    assert not [call for call in chat_service.event.call_args_list if call.args[1] == 'tool_error']
    checked = [call.args[2]['result'] for call in chat_service.event.call_args_list
               if call.args[1] == 'tool_end' and call.args[2]['name'] == 'spectra_validate']
    assert len(checked) == 1 and checked[0]['valid']
    assert ('note' in checked[0]) == (task in serve.GAP_TASKS and 'ir' not in expected)


def test_open_ended_gap_requires_traceable_spectra(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    task = 'vibrational.gap.ir'
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call(task,{'smiles':'CCO','ir':_UPLOAD_IR,'reference_profile':'qm9s'}),
        {'choices':[{'message':{'content':'已完成。'}}]}])
    chat_service.tool = AsyncMock(return_value={'gap_ev':5.})
    out = asyncio.run(chat_service.agent(session,'run',{'prompt':'全面分析乙醇的性质'}))
    assert out['tasks'] == [task] and not out.get('provider_error')
    assert chat_service.tool.await_args.args[2]['inputs'] == {'smiles':'CCO'}


@pytest.mark.parametrize('prompt', [
    '根据乙醇实测红外谱估算能隙', '用附件里的红外谱估算乙醇能隙',
    'Predict the gap from the measured IR spectrum of ethanol',
    'Estimate the bandgap of ethanol from the attached IR spectrum',
])
def test_measured_gap_waits_for_the_first_attachment(chat_service,upload_turn,prompt):
    ask = upload_turn('ask',prompt)
    assert ask['missing_spectra'] == ['ir'] and not ask['tasks']
    wrong = upload_turn('wrong','补充红外谱','ask',raman=_UPLOAD_RAMAN)
    assert wrong['missing_spectra'] == ['ir'] and not wrong['tasks']
    chat_service.tool.assert_not_awaited()
    done = upload_turn('ok',serve._FILE_ONLY_PROMPT,'wrong',ir=_UPLOAD_IR)
    assert done['tasks'] == ['vibrational.gap.ir']
    assert done['task_outcomes'][0]['inputs'] == {'ir':_UPLOAD_IR,'smiles':'CCO'}
    assert done['_spectrum_sources'] == {'ir':'ok'}


def test_measured_gap_rejects_explicitly_theoretical_spectra(service):
    uploaded = {'ir':{'domain':'theoretical','values':_UPLOAD_IR}}
    info = service._analyze_harness_input('test','根据乙醇实测红外谱估算能隙',True,spectra=uploaded)
    assert '理论谱' in info['clarification']


@pytest.mark.parametrize('prompt', [
    '用乙醇 QM9S 红外光谱预测能隙', 'Estimate the gap of ethanol from QM9S Raman',
    '先预测乙醇的 QM9S 红外光谱，再用这张红外谱估算能隙',
])
def test_qm9s_incompatible_gap_is_explained_before_inference(chat_service,upload_turn,prompt):
    answer = upload_turn('ask',prompt)
    assert not answer['tasks'] and '997' in answer['answer'] and '1024' in answer['answer']
    chat_service.tool.assert_not_awaited()


def test_gap_from_earlier_spectrum_survives_intervening_molecule(chat_service):
    chat_service.tool = AsyncMock(side_effect=[{'ir':_UPLOAD_IR,'raman':_UPLOAD_RAMAN},
                                              {'dipole':0.}, {'gap_ev':5.}])
    prompt = '先预测乙醇的理论红外和拉曼，再算苯的偶极矩，然后按前面的拉曼谱预测能隙'
    out = asyncio.run(chat_service.agent(None,'run',{'prompt':prompt}))
    assert out['tasks'] == ['vibrational.forward','vibrational.dipole','vibrational.gap.raman']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'smiles':'CCO','raman':_UPLOAD_RAMAN}


def test_gap_references_full_precision_grid_in_prior_turn(chat_service):
    result = chat_pair(chat_service, '预测乙醇的理论红外谱', '用这张红外谱估算能隙',
                       [{'ir':_UPLOAD_IR,'raman':_UPLOAD_RAMAN}, {'gap_ev':5.}])
    assert result['tasks'] == ['vibrational.gap.ir']
    assert chat_service.tool.await_args.args[2]['inputs'] == {'smiles':'CCO','ir':_UPLOAD_IR}


@pytest.mark.parametrize('task', sorted(serve.SPECTRAL_CHAIN_TASKS))
def test_upload_all_vibrational_chain_routes(service,task):
    spectra = {**_UPLOAD_HC,**upload_data(ir=_UPLOAD_IR,raman=_UPLOAD_RAMAN)}
    needed = serve._spectral_channels(task)
    prompt = ZH_INTENTS[task] + ' {"candidates":["CCO","COC"]}'
    uploads = {k:spectra[k] for k in needed}
    info = service._analyze_harness_input('test',prompt,True,spectra=uploads)
    assert not info['clarification'] and [name for name,_ in info['steps']] == [task]
    assert {key:info['steps'][0][1][key] for key in needed} == {k:v['values'] for k,v in uploads.items()}


@pytest.mark.parametrize('task', ['nmr.retrieval.h.s2m','nmr.retrieval.c.s2m','nmr.retrieval.hc.s2m',
                                 'nmr.generation.h','nmr.generation.c','nmr.generation.hc'])
def test_uploaded_nmr_reverse_routes_require_real_candidates_or_formula(service, task):
    prompt = ZH_INTENTS[task]
    first = service._analyze_harness_input('test', prompt, True, spectra=_UPLOAD_HC)
    generation = '.generation.' in task
    assert first['clarification_kind'] == ('nmr_formula' if generation else 'nmr_candidates')
    prompt += '，分子式 C2H6O' if generation else ' {"candidates":["CCO","COC"]}'
    info = service._analyze_harness_input('test',prompt,True,spectra=_UPLOAD_HC)
    assert not info['clarification'] and [name for name,_ in info['steps']] == [task]
    query = info['steps'][0][1]['query']
    if generation:
        assert query['formula'] == 'C2H6O'
    for key in ('h','c'):
        assert query[key+'_nmr'] == (_UPLOAD_HC['nmr_'+key]['values'] if key in task.split('.')[2] else [])


def test_upload_largest_peak_list_keeps_numeric_precision(service):
    shifts = [i + 0.1234567890123 for i in range(256)]
    prompt = '从氢谱生成分子结构，分子式 C2H6O'
    info = service._analyze_harness_input('test',prompt,True,spectra=upload_data(nmr_h=shifts))
    task, values = info['steps'][0]
    normalized = serve.public_inputs(values,task)
    assert serve.public_inputs(normalized,task) == normalized
    assert [float(v) for v in normalized['query']['h_nmr'][0]['chemical_shift'].split(', ')] == shifts


def test_multiple_clarifications_keep_the_original_upload(chat_service):
    chat_service.tool = AsyncMock(return_value={'value':1.})
    payload = {'prompt':'请对氢谱和碳谱归属', 'spectra':upload_data(nmr_h=_UPLOAD_H)}
    for identifier, kind, reply in [('first','assignment_labels','13C: 18.49123,58.02468 ppm'),
                                    ('second','assignment_smiles','CCO')]:
        out = asyncio.run(chat_service.agent(None, identifier, payload))
        assert out['clarification_kind'] == kind
        chat_service.db.execute('insert into runs(id,payload) values (?,?)',(identifier,json.dumps(payload)))
        chat_service._finish_run(identifier,out)
        payload = {'prompt':reply,'previous_run_id':identifier}
    out = asyncio.run(chat_service.agent(None,'third',payload))
    assert out['tasks'] == ['nmr.assignment','nmr.assignment']
    assert [r['inputs']['peaks_ppm'] for r in out['task_outcomes']] == [_UPLOAD_H,_UPLOAD_C]


def test_unmatched_upload_cannot_be_reassigned_in_final_text(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    task = 'nmr.assignment'
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call(task,{'smiles':'CCO','nucleus':'1H'},'h'),
        _provider_call(task,{'smiles':'c1ccccc1','nucleus':'13C'},'c'),
        {'choices':[{'message':{'content':'4.95813 ppm 已确定为羟基。'}}]}])
    chat_service.tool = AsyncMock(side_effect=[
        {'symbol':'H','assignments':[],'unmatched_ppm':[4.95813]},
        {'symbol':'C','assignments':[{'observed_ppm':128.03447,'predicted_ppm':128.03,'atom_indices':[0]}]}])
    out = asyncio.run(chat_service.agent(session,'run',{'prompt':'请对乙醇的氢谱、苯的碳谱，分别做峰归属。',
        'spectra':upload_data(nmr_h=[4.95813],nmr_c=[128.03447])}))
    assert out['tasks'] == [task,task] and not out.get('provider_error')
    assert '4.95813' in out['answer'] and '128.03' in out['answer'] and '羟基' not in out['answer']
    assert 'CCO' in out['answer'] and 'c1ccccc1' in out['answer']
    assert not out['reasoning'] and chat_service.completion_stream.call_count == 2
    assert chat_service.completion_stream.call_args.kwargs.get('defer_display')


def test_upload_allows_preflight_of_both_nuclei_before_ordered_execution(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.call = AsyncMock(return_value={'valid':True})
    chat_service.tool = AsyncMock(return_value={'value':1.})
    calls = [{'id':name+nuc, 'function':{'name':name, 'arguments':json.dumps(
        {'task':'nmr.assignment','inputs':{'smiles':'CCO','nucleus':nuc}})}}
        for name in ['spectra_validate','spectra_predict'] for nuc in ['1H','13C']]
    chat_service.completion_stream = Mock(side_effect=[
        {'choices':[{'message':{'tool_calls':calls}}]}, {'choices':[{'message':{'content':'已完成。'}}]}])
    out = asyncio.run(chat_service.agent(session,'run',{'prompt':'对乙醇的氢谱和碳谱分别归属','spectra':_UPLOAD_HC}))
    assert not out.get('provider_error') and out['tasks'] == ['nmr.assignment']*2
    assert [call.args[3]['inputs']['peaks_ppm'] for call in chat_service.call.await_args_list] == [_UPLOAD_H,_UPLOAD_C]
    assert [call.args[2]['inputs']['peaks_ppm'] for call in chat_service.tool.await_args_list] == [_UPLOAD_H,_UPLOAD_C]


@pytest.fixture
def upload_turn(chat_service):
    """Store the original browser submission, never the merged internal payload."""
    chat_service.tool = AsyncMock(return_value={'value':1.})

    def turn(rid, prompt=serve._FILE_ONLY_PROMPT, previous=None, **channels):
        payload = {'kind':'agent', 'prompt':prompt}
        if channels:
            payload['spectra'] = upload_data(**channels)
        if previous:
            payload['previous_run_id'] = previous
        chat_service.db.execute('insert into runs(id,payload) values(?,?)', (rid,json.dumps(payload)))
        result = asyncio.run(chat_service.agent(None, rid, payload))
        chat_service._finish_run(rid, result)
        return result
    return turn


@pytest.mark.parametrize('reply', ['补充苯的碳谱','Add the 13C spectrum of benzene.','补充碳谱'])
def test_named_split_upload_rejects_wrong_molecule_then_recovers(chat_service,upload_turn,reply):
    ask = upload_turn('first', '给乙醇的氢谱和苯的碳谱分别做归属', nmr_h=_UPLOAD_H)
    assert not ask['tasks'] and ask['missing_spectra'] == ['nmr_c'] and '苯' in ask['answer']
    rejected = upload_turn('wrong', '补充乙醇的碳谱', 'first', nmr_c=_UPLOAD_C)
    assert not rejected['tasks'] and '未合并' in rejected['answer']
    assert rejected['_spectrum_sources'] == {'nmr_h':'first'}
    chat_service.tool.assert_not_awaited()
    result = upload_turn('ok', reply, 'wrong', nmr_c=[128.03447])
    assert result['tasks'] == ['nmr.assignment']*2
    assert result['_spectrum_sources'] == {'nmr_h':'first','nmr_c':'ok'}
    assert [r['inputs'] for r in result['task_outcomes']] == [
        {'smiles':'CCO','nucleus':'1H','peaks_ppm':_UPLOAD_H},
        {'smiles':'c1ccccc1','nucleus':'13C','peaks_ppm':[128.03447]}]
    denied = upload_turn('joint', '用刚才的附件联合检索候选 CCO 和 COC', 'ok')
    assert not denied['tasks'] and '同一样品' in denied['answer']
    denied = upload_turn('bad', '用刚才的附件给乙醇做归属', 'joint')
    assert not denied['tasks'] and '分子' in denied['answer']
    out = upload_turn('carbon', '用刚才上传的碳谱给苯归属', 'bad')
    assert out['tasks'] == ['nmr.assignment']
    assert out['task_outcomes'][0]['inputs'] == result['task_outcomes'][1]['inputs']
    assert chat_service.tool.await_count == 3


@pytest.mark.parametrize('prompt', ['这是乙醇的氢谱', 'Here is the 1H NMR spectrum of ethanol.'])
def test_named_upload_caption_is_preview_and_checks_later_assignments(chat_service, upload_turn, prompt):
    chat_service.key = 'test'
    preview = upload_turn('labelled',prompt,nmr_h=_UPLOAD_H)
    assert preview['transport'] == 'Spectrum preview' and not preview['tasks']
    assert preview['_spectrum_subjects'] == {'nmr_h':'CCO'}
    wrong = upload_turn('wrong','给苯的氢谱做归属','labelled')
    assert not wrong['tasks'] and wrong['transport'] == 'Input clarification'
    chat_service.tool.assert_not_awaited()
    chat_service.key = ''
    ok = upload_turn('ok','用附件给乙醇归属','wrong')
    assert ok['tasks'] == ['nmr.assignment']
    assert ok['task_outcomes'][0]['inputs']['peaks_ppm'] == _UPLOAD_H


@pytest.mark.parametrize('caption,request_text', [
    ('这是乙醇的氢谱和苯的碳谱','请对这两张谱分别做归属'),
    ('苯的碳谱、乙醇的氢谱','用附件做归属'),
    ('Here are the 1H NMR of ethanol and the 13C NMR of benzene.','Assign both spectra.'),
])
def test_upload_two_captions_survive_followup(chat_service, upload_turn, caption, request_text):
    chat_service.key = 'test'
    preview = upload_turn('labelled',caption,nmr_h=_UPLOAD_H,nmr_c=[128.03447])
    assert preview['transport'] == 'Spectrum preview' and not preview['tasks']
    assert preview['_spectrum_subjects'] == {'nmr_h':'CCO','nmr_c':'c1ccccc1'}
    chat_service.tool.assert_not_awaited()
    chat_service.key = None
    result = upload_turn('do',request_text,'labelled')
    assert result['tasks'] == ['nmr.assignment']*2
    assert [row['inputs'] for row in result['task_outcomes']] == [
        {'smiles':'CCO','nucleus':'1H','peaks_ppm':_UPLOAD_H},
        {'smiles':'c1ccccc1','nucleus':'13C','peaks_ppm':[128.03447]}]
    for i,prompt in enumerate(('用附件给 XYZABC 做归属','用附件给它做归属')):
        ask = upload_turn('ask'+str(i),prompt,'labelled')
        assert not ask['tasks'] and ask['transport'] == 'Input clarification'
    assert chat_service.tool.await_count == 2


def test_bare_upload_needs_no_llm_and_supersedes_old_molecule(chat_service, upload_turn):
    upload_turn('old', '预测苯的氢谱')
    chat_service.key = 'test'
    chat_service.completion_stream = Mock(side_effect=AssertionError('unexpected request'))
    preview = upload_turn('file', previous='old', nmr_h=_UPLOAD_H)
    assert preview['has_spectra'] and not preview['tasks']
    assert '¹H' in preview['answer'] and '-0.125678' in preview['answer']
    ask = upload_turn('ask', '用刚才的峰归属，不要预测', 'file')
    assert ask['clarification_kind'] == 'assignment_smiles'
    chat_service.completion_stream.assert_not_called()
    chat_service.key = None
    result = upload_turn('answer', 'SMILES: CCO', 'ask')
    assert result['tasks'] == ['nmr.assignment']
    assert result['task_outcomes'][0]['inputs'] == {'smiles':'CCO', 'nucleus':'1H', 'peaks_ppm':_UPLOAD_H}


@pytest.mark.parametrize('first,second,prompt', [
    ('nmr_h','nmr_c',serve._FILE_ONLY_PROMPT),
    ('nmr_c','nmr_h','补上氢谱'),
    ('nmr_h','nmr_c','Here is the missing 13C NMR spectrum.'),
])
def test_split_upload_keeps_full_precision_after_preview(upload_turn, first, second, prompt):
    upload_turn('file', **{first:_UPLOAD_HC[first]['values']})
    ask = upload_turn('ask', '用刚才的附件给乙醇 (CCO) 做氢谱和碳谱归属，简述结果。', 'file')
    assert ask['missing_spectra'] == [second] and not ask['tasks']
    out = upload_turn('next', prompt, 'ask', **{second:_UPLOAD_HC[second]['values']})
    assert out['_spectrum_sources'] == {first:'file', second:'next'}
    assert out['tasks'] == ['nmr.assignment'] * 2
    assert [row['inputs']['peaks_ppm'] for row in out['task_outcomes']] == [_UPLOAD_H,_UPLOAD_C]
    followup = upload_turn('again', '用刚才上传的碳谱检索候选 CCO,COC', 'next')
    assert followup['tasks'] == ['nmr.retrieval.c.s2m']
    query = followup['task_outcomes'][0]['inputs']['query']
    assert query['c_nmr'] == _UPLOAD_C and not query['h_nmr']


@pytest.mark.parametrize('bad', [{'nmr_h':[13.]}, {'nmr_c':[13.]}, {'nmr_h':[1.], 'nmr_c':[13.]}])
def test_mislabeled_or_duplicate_upload_remains_retryable(upload_turn, bad):
    upload_turn('file', '给乙醇的氢谱和碳谱归属', nmr_h=_UPLOAD_H)
    refused = upload_turn('wrong', '补充氢谱', 'file', **bad)
    assert '未合并' in refused['answer'] and refused['missing_spectra'] == ['nmr_c']
    assert refused['_spectrum_sources'] == {'nmr_h':'file'} and not refused['tasks']
    out = upload_turn('next', previous='wrong', nmr_c=_UPLOAD_C)
    assert [row['inputs']['peaks_ppm'] for row in out['task_outcomes']] == [_UPLOAD_H,_UPLOAD_C]


def test_expired_channel_cannot_trigger_a_prediction(chat_service, upload_turn):
    upload_turn('file', '给乙醇氢谱和碳谱归属', nmr_h=_UPLOAD_H)
    upload_turn('next', previous='file', nmr_c=_UPLOAD_C)
    chat_service.db.execute('delete from runs where id=?', ('file',))
    out = upload_turn('ask', '用刚才的附件给乙醇归属', 'next')
    assert '重新上传' in out['answer'] and not out['tasks'] and not out.get('has_spectra')
    assert chat_service.tool.await_count == 2


@pytest.mark.parametrize('prompt,reply,task', [
    ('用氢谱和碳谱检索候选', 'CCO 和 COC', 'nmr.retrieval.hc.s2m'),
    ('用氢谱和碳谱检索候选', '候选分子：CCO、COC。', 'nmr.retrieval.hc.s2m'),
    ('用氢谱和碳谱检索候选', 'CCO and COC', 'nmr.retrieval.hc.s2m'),
    ('用氢谱和碳谱联合生成分子结构', '分子式为 C2H6O', 'nmr.generation.hc'),
])
def test_split_reverse_upload_then_candidates_or_formula(upload_turn, prompt, reply, task):
    ask = upload_turn('ask', prompt, nmr_h=_UPLOAD_H)
    assert ask['missing_spectra'] == ['nmr_c']
    pending = upload_turn('file', '补充碳谱', 'ask', nmr_c=_UPLOAD_C)
    assert pending['clarification_kind'] in ('nmr_formula', 'nmr_candidates')
    result = upload_turn('answer', reply, 'file')
    assert result['tasks'] == [task]
    fields = result['task_outcomes'][0]['inputs']
    assert fields['query']['h_nmr'] == _UPLOAD_H and fields['query']['c_nmr'] == _UPLOAD_C
    if task.startswith('nmr.retrieval'):
        assert fields['candidates'] == ['CCO', 'COC']
    else:
        assert fields['query']['formula'] == 'C2H6O'


_FOUR_CHANNELS = dict(nmr_h=_UPLOAD_H, nmr_c=_UPLOAD_C, ir=_UPLOAD_IR, raman=_UPLOAD_RAMAN)


@pytest.mark.parametrize('caption,channel,followup,task', [
    ('这是乙醇的实测红外谱','ir','用附件里的红外谱估算苯的能隙','vibrational.gap.ir'),
    ('Here is the Raman spectrum of ethanol.','raman',
     'Estimate the gap of benzene from this Raman spectrum.','vibrational.gap.raman'),
    ('乙醇的 HSQC 谱','hsqc_peaks','用附件给苯做HSQC归属','nmr.hsqc.transpeaknet'),
])
def test_upload_caption_binds_spectrum_across_turns(chat_service,upload_turn,caption,channel,followup,task):
    values = {**_FOUR_CHANNELS, 'hsqc_peaks':[[18.49123,1.18247]]}[channel]
    chat_service.key = 'test'
    chat_service.completion_stream = Mock(side_effect=AssertionError('unexpected provider request'))
    preview = upload_turn('file',caption,**{channel:values})
    assert preview['transport'] == 'Spectrum preview'
    assert preview['_spectrum_subjects'] == {channel:'CCO'}
    refused = upload_turn('wrong',followup,'file')
    assert refused['transport'] == 'Input clarification' and not refused['tasks']
    assert refused['_spectrum_subjects'] == {channel:'CCO'}
    chat_service.completion_stream.assert_not_called()
    chat_service.tool.assert_not_awaited()
    chat_service.key = None
    prompt = '用附件做 HSQC 归属' if channel == 'hsqc_peaks' else '用附件中的谱估算能隙'
    recovered = upload_turn('ok',prompt,'wrong')
    assert recovered['tasks'] == [task] and recovered['_spectrum_sources'] == {channel:'file'}
    inputs = recovered['task_outcomes'][0]['inputs']
    assert inputs['smiles'] == 'CCO' and inputs[channel] == values


@pytest.mark.parametrize('caption', [
    '这是乙醇的红外谱和苯的拉曼谱',
    'Here are the IR spectrum of ethanol and the Raman spectrum of benzene.',
])
def test_joint_and_independent_gap_uploads(chat_service,upload_turn,caption):
    preview = upload_turn('file',caption,ir=_UPLOAD_IR,raman=_UPLOAD_RAMAN)
    labels = {'ir':'CCO','raman':'c1ccccc1'}
    assert preview['_spectrum_subjects'] == labels and not preview['tasks']
    denied = upload_turn('joint','用这两张谱一起估算能隙','file')
    assert not denied['tasks'] and '同一样品' in denied['answer']
    chat_service.tool.assert_not_awaited()
    result = upload_turn('ok','用附件的红外谱估算能隙，再用附件的拉曼谱估算能隙。','joint')
    assert result['tasks'] == ['vibrational.gap.ir','vibrational.gap.raman']
    assert [row['inputs'] for row in result['task_outcomes']] == [
        {'smiles':labels[ch],ch:_FOUR_CHANNELS[ch]} for ch in ('ir','raman')]
    assert result['_spectrum_subjects'] == labels


@pytest.mark.parametrize('prompt', [
    '先用乙醇的红外估算能隙，再用苯的红外估算能隙',
    '用乙醇的红外和苯的拉曼预测能隙',
    'Estimate the gap from the IR of ethanol and Raman of benzene',
])
def test_conflicting_uploads_never_generate_a_new_prediction(chat_service,upload_turn,prompt):
    refused = upload_turn('ask',prompt,ir=_UPLOAD_IR,raman=_UPLOAD_RAMAN)
    assert not refused['tasks'] and refused['transport'] == 'Input clarification'
    chat_service.tool.assert_not_awaited()


@pytest.mark.parametrize('reply', ['preview', 'swapped', 'correct'])
def test_gap_summary_after_rejected_merge_uses_current_results(chat_service, upload_turn, reply):
    caption = '这是乙醇的红外谱和苯的拉曼谱'
    preview = upload_turn('file', caption, ir=_UPLOAD_IR, raman=_UPLOAD_RAMAN)
    prompt = '用这两张谱一起预测能隙'
    mixed = upload_turn('joint', prompt, 'file')
    assert not mixed['tasks']
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    correct = '乙醇 IR 4.468 eV，苯 Raman 6.926 eV。'
    response = {'preview':preview['answer'], 'swapped':'乙醇 6.926 eV，苯 4.468 eV', 'correct':correct}[reply]
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.gap.ir', {'smiles':'CCO'}, 'ir'),
        _provider_call('vibrational.gap.raman', {'smiles':'c1ccccc1'}, 'ra'),
        {'choices':[{'message':{'content':response}}]}])
    chat_service.tool = AsyncMock(side_effect=[
        {'gap_ev':4.467665672302246, 'input_modalities':['IR']},
        {'gap_ev':6.926469802856445, 'input_modalities':['Raman']}])
    payload = {'previous_run_id':'joint',
               'prompt':'用附件中乙醇的红外谱估算能隙，再用苯的拉曼谱估算能隙。请逐项给出分子名和能隙，保留三位小数。',
               'history':[{'role':'user','content':caption}, {'role':'assistant','content':preview['answer']},
                          {'role':'user','content':prompt}, {'role':'assistant','content':mixed['answer']}]}
    result = asyncio.run(chat_service.agent(session, 'separate', payload))
    summary = chat_service.completion_stream.call_args
    assert [m['role'] for m in summary.args[1]] == ['system','user']
    assert summary.kwargs['defer_display']
    assert chat_service.tool.await_count == 2 and chat_service.completion_stream.call_count == 3
    assert result['tasks'] == ['vibrational.gap.ir','vibrational.gap.raman']
    answer = result['answer']
    assert answer.index('乙醇') < answer.index('4.468 eV') < answer.index('苯') < answer.index('6.926 eV')
    assert '请说明要做的分析' not in answer
    if reply == 'correct':
        assert answer == correct


@pytest.mark.parametrize('prompt,formatted', [
    ('保留两位小数', '4.47'), ('保留0位小数', '4'),
    ('round to three decimal places', '4.468'), ('', '4.4677'),
])
def test_saved_gap_summary_uses_unrounded_values(prompt, formatted):
    outcomes = [dict(task='vibrational.gap.ir', status='completed', inputs={'smiles':'CCO'})]
    results = [dict(gap_ev=4.46766567, input_modalities=['IR'])]
    text = serve._summarize_completed_steps(outcomes, results, False, prompt)
    assert 'ethanol' in text and f'{formatted} eV' in text
    assert not serve._stale_spectrum_answer(text, prompt, outcomes, results)
    assert serve._stale_spectrum_answer('0.123 eV', prompt, outcomes, results)
    assert not serve._stale_spectrum_answer('{"gap_ev":4.46766567}', 'Return JSON', outcomes, results)


def test_rejected_first_upload_is_never_a_source(chat_service,upload_turn):
    pending = upload_turn('ask','根据乙醇实测红外估算能隙')
    assert pending['missing_spectra'] == ['ir']
    rejected = upload_turn('wrong','补充苯的红外谱','ask',ir=_UPLOAD_RAMAN)
    assert not rejected.get('has_spectra') and rejected['missing_spectra'] == ['ir']
    later = upload_turn('later','请用附件的红外谱估算乙醇能隙','wrong')
    assert later['missing_spectra'] == ['ir'] and not later.get('has_spectra')
    mismatch = upload_turn('mismatch','这是乙醇的红外谱',raman=_UPLOAD_RAMAN)
    assert not mismatch.get('has_spectra') and '谱种' in mismatch['answer']
    assert not upload_turn('retry','用附件的拉曼谱估算乙醇能隙','mismatch')['tasks']
    chat_service.tool.assert_not_awaited()
    valid = upload_turn('ok','补充乙醇的红外谱','later',ir=_UPLOAD_IR)
    assert valid['_spectrum_sources'] == {'ir':'ok'} and valid['tasks'] == ['vibrational.gap.ir']
    assert valid['task_outcomes'][0]['inputs'] == {'smiles':'CCO','ir':_UPLOAD_IR}


@pytest.mark.parametrize('reply,channel', [('红外谱','ir'), ('Raman','raman')])
def test_singular_upload_with_two_grids_waits_for_selection(chat_service,upload_turn,reply,channel):
    preview = upload_turn('file','这是乙醇的红外和拉曼谱',ir=_UPLOAD_IR,raman=_UPLOAD_RAMAN)
    assert preview['_spectrum_subjects'] == {'ir':'CCO','raman':'CCO'}
    ask = upload_turn('ask','用这张谱算能隙','file')
    assert ask['clarification_kind'] == 'upload_grid'
    chat_service.tool.assert_not_awaited()
    result = upload_turn('ok',reply,'ask')
    assert result['tasks'] == ['vibrational.gap.'+channel]
    assert result['task_outcomes'][0]['inputs'] == {'smiles':'CCO', channel:_FOUR_CHANNELS[channel]}


def test_upload_gap_tracks_labels_while_waiting_for_other_channels(chat_service,upload_turn):
    upload_turn('first','这是乙醇的红外谱',ir=_UPLOAD_IR)
    ask = upload_turn('ask','用附件中红外和拉曼谱估计能隙','first')
    assert ask['missing_spectra'] == ['raman']
    wrong = upload_turn('wrong','补充苯的拉曼谱','ask',raman=_UPLOAD_IR)
    assert wrong['missing_spectra'] == ['raman'] and wrong['_spectrum_sources'] == {'ir':'first'}
    chat_service.tool.assert_not_awaited()
    ok = upload_turn('ok','Add the Raman spectrum of ethanol.','wrong',raman=_UPLOAD_RAMAN)
    assert ok['tasks'] == ['vibrational.gap.ir_raman']
    assert ok['task_outcomes'][0]['inputs'] == {'smiles':'CCO','ir':_UPLOAD_IR,'raman':_UPLOAD_RAMAN}
    assert ok['_spectrum_subjects'] == {'ir':'CCO','raman':'CCO'}


def test_split_upload_gap_allows_distinct_molecules_for_independent_calls(upload_turn):
    ask = upload_turn('ir','请用乙醇的红外算能隙，然后用苯的拉曼谱算能隙',ir=_UPLOAD_IR)
    assert ask['missing_spectra'] == ['raman'] and ask['_spectrum_subjects'] == {'ir':'CCO'}
    bad = upload_turn('wrong','补充乙醇的拉曼谱','ir',raman=_UPLOAD_IR)
    assert not bad['tasks'] and bad['_spectrum_sources'] == {'ir':'ir'}
    ok = upload_turn('raman','补充苯的拉曼谱','wrong',raman=_UPLOAD_RAMAN)
    assert ok['tasks'] == ['vibrational.gap.ir','vibrational.gap.raman']
    assert ok['_spectrum_subjects'] == {'ir':'CCO','raman':'c1ccccc1'}
    assert ok['_spectrum_sources'] == {'ir':'ir','raman':'raman'}


@pytest.mark.parametrize('channels', list(itertools.permutations(_FOUR_CHANNELS)))
def test_four_channel_gap_rejects_foreign_upload_at_every_position(chat_service,upload_turn,channels):
    ask = upload_turn('ask','用乙醇的实测红外、拉曼和核磁估算能隙')
    assert ask['missing_spectra'] == sorted(channels)
    labels = {'nmr_h':'氢谱','nmr_c':'碳谱','ir':'红外谱','raman':'拉曼谱'}
    previous = 'ask'
    for i,ch in enumerate(channels):
        bad = upload_turn('wrong'+ch, '补充苯的'+labels[ch],previous,**{ch:_FOUR_CHANNELS[ch][::-1]})
        assert bad['missing_spectra'] == sorted(channels[i:]) and '未合并' in bad['answer']
        assert bad.get('_spectrum_sources',{}) == {k:k for k in channels[:i]}
        chat_service.tool.assert_not_awaited()
        ok = upload_turn(ch, '补充乙醇的'+labels[ch], 'wrong'+ch, **{ch:_FOUR_CHANNELS[ch]})
        previous = ch
    assert ok['tasks'] == ['vibrational.gap.ir_raman_hc']
    assert ok['_spectrum_sources'] == {k:k for k in channels}
    assert ok['_spectrum_subjects'] == dict.fromkeys(channels,'CCO')
    assert ok['task_outcomes'][0]['inputs'] == {'smiles':'CCO',**_FOUR_CHANNELS}
    chat_service.tool.assert_awaited_once()


@pytest.mark.parametrize('channels', list(itertools.permutations(_FOUR_CHANNELS)))
def test_four_channel_gap_in_any_upload_order(upload_turn, channels):
    previous = None
    for i, name in enumerate(channels):
        prompt = '用IR和拉曼和氢谱和碳谱联合预测能隙' if not previous else serve._FILE_ONLY_PROMPT
        result = upload_turn(name, prompt, previous, **{name:_FOUR_CHANNELS[name]})
        if i < 3:
            assert result['missing_spectra'] == sorted(channels[i+1:]) and not result['tasks']
        previous = name
    assert result['tasks'] == ['vibrational.gap.ir_raman_hc']
    assert result['_spectrum_sources'] == {k:k for k in channels}
    fields = result['task_outcomes'][0]['inputs']
    assert {k:fields[k] for k in channels} == _FOUR_CHANNELS


def test_reference_to_prior_molecule_cannot_fill_missing_measurement(chat_service, upload_turn):
    chat_service.tool.return_value = {'records':[{'prediction_ppm':[18.,58.]}]}
    upload_turn('carbon', '预测乙醇的碳谱')
    out = upload_turn('file', '用它的氢谱和碳谱联合检索候选 CCO 和 COC', 'carbon', nmr_h=_UPLOAD_H)
    assert out['missing_spectra'] == ['nmr_c'] and not out['tasks']


def test_single_missing_nucleus_can_be_supplied_later(upload_turn):
    upload_turn('file', nmr_h=_UPLOAD_H)
    ask = upload_turn('ask', '给乙醇碳谱做归属', 'file')
    assert ask['missing_spectra'] == ['nmr_c']
    result = upload_turn('next', previous='ask', nmr_c=_UPLOAD_C)
    assert result['tasks'] == ['nmr.assignment']
    assert result['task_outcomes'][0]['inputs']['peaks_ppm'] == _UPLOAD_C


def test_new_sample_and_new_task_ignore_pending_upload(upload_turn):
    upload_turn('first', '给乙醇氢谱和碳谱归属', nmr_h=_UPLOAD_H)
    out = upload_turn('other', '给苯的氢谱做归属', 'first', nmr_h=[7.293])
    assert out['_spectrum_sources'] == {'nmr_h':'other'}
    assert out['task_outcomes'][0]['inputs'] == {'smiles':'c1ccccc1', 'nucleus':'1H', 'peaks_ppm':[7.293]}
    upload_turn('ask', '给附件做归属', nmr_h=_UPLOAD_H)
    result = upload_turn('different', 'CCO 的偶极矩', 'ask')
    assert result['tasks'] == ['vibrational.dipole'] and not result.get('has_spectra')


def test_spectrum_choice_error_clears_transient_credentials(chat_service):
    chat_service._ephemeral_providers['run'] = {'api_key':'test'}
    chat_service._resume_spectrum_choice = Mock(side_effect=ValueError('expired'))
    with pytest.raises(ValueError, match='expired'):
        asyncio.run(chat_service.agent(None, 'run', {'prompt':'test'}))
    assert not chat_service._ephemeral_providers


def test_summary_omits_tool_definitions_and_failed_summary_keeps_both_uploads(chat_service, upload_turn):
    upload_turn('file', '对乙醇的氢谱和碳谱做归属', nmr_h=_UPLOAD_H)
    chat_service.key = 'test'
    tool = SimpleNamespace(input_schema={'properties':{}}, name='spectra_predict', description='predict')
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[tool])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('nmr.assignment', {'nucleus':'1H'}),
        _provider_call('nmr.assignment', {'nucleus':'13C'}),
        serve._ProviderError('Invalid model stream content'),
    ])
    payload = {'previous_run_id':'file', 'prompt':serve._FILE_ONLY_PROMPT, 'spectra':upload_data(nmr_c=_UPLOAD_C)}
    chat_service.db.execute('insert into runs(id,payload) values(?,?)', ('next', json.dumps(payload)))
    out = asyncio.run(chat_service.agent(session,'next',payload))
    chat_service._finish_run('next',out)
    assert [len(c.args[2]) for c in chat_service.completion_stream.call_args_list] == [1,1,0]
    assert out['tasks'] == ['nmr.assignment'] * 2
    assert out['task_outcomes'][-1]['status'] == 'failed'
    chat_service.key = None
    again = upload_turn('repeat', '用刚才的附件给乙醇归属', 'next')
    assert [v['inputs']['peaks_ppm'] for v in again['task_outcomes']] == [_UPLOAD_H, _UPLOAD_C]


@pytest.mark.parametrize('prompt', ['如何上传文件检索', 'How can I upload a file for retrieval?'])
def test_upload_help_never_starts_a_search(service, prompt):
    assert '_upload_issue' not in service._resume_spectrum_choice({'prompt':prompt})
    info = service._analyze_harness_input('help', prompt, True)
    assert info['no_tools_requested'] and not info['steps'] and not info['clarification']


@pytest.mark.parametrize('prompt', ['不用上次的附件，预测乙醇氢谱', '预测乙醇氢谱'])
def test_explicit_forward_ignores_previous_upload(upload_turn, prompt):
    upload_turn('file', nmr_h=_UPLOAD_H)
    result = upload_turn('forward', prompt, 'file')
    assert result['tasks'] == ['nmr.forward.1H'] and not result.get('has_spectra')


def test_new_measured_text_ignores_previous_upload(upload_turn):
    upload_turn('file', nmr_h=_UPLOAD_H)
    result = upload_turn('text', '帮我根据实测碳谱 16, 42 ppm 给乙醇归属', 'file')
    assert result['tasks'] == ['nmr.assignment'] and not result.get('has_spectra')
    assert result['task_outcomes'][0]['inputs']['peaks_ppm'] == [16,42]


def test_explicit_add_before_task_and_duplicate_retry(upload_turn):
    upload_turn('first', nmr_h=_UPLOAD_H)
    duplicate = upload_turn('dup', '补充氢谱', 'first', nmr_h=[7.1])
    assert '未合并' in duplicate['answer']
    preview = upload_turn('second', '追加碳谱', 'dup', nmr_c=_UPLOAD_C)
    assert preview['_spectrum_sources'] == {'nmr_h':'first', 'nmr_c':'second'}
    assert '¹H' in preview['answer'] and '¹³C' in preview['answer']
    result = upload_turn('assign', '请用这两张谱给乙醇做归属', 'second')
    assert [v['inputs']['peaks_ppm'] for v in result['task_outcomes']] == [_UPLOAD_H,_UPLOAD_C]


@pytest.mark.parametrize('prompt', ['请用这两张谱给乙醇做归属', '用两张谱检索候选 CCO 和 COC', '用这两张谱生成分子结构'])
def test_bare_upload_without_pending_task_does_not_merge_another_sample(upload_turn, prompt):
    upload_turn('first', nmr_h=_UPLOAD_H)
    preview = upload_turn('second', previous='first', nmr_c=_UPLOAD_C)
    assert preview['_spectrum_sources'] == {'nmr_c':'second'}
    ask = upload_turn('ask', prompt, 'second')
    assert ask['missing_spectra'] == ['nmr_h'] and not ask['tasks']


@pytest.mark.parametrize('label,channel', [('氢谱','h'), ('碳谱','c')])
def test_ambiguous_singular_reference_requires_selection(upload_turn, label, channel):
    upload_turn('file', nmr_h=_UPLOAD_H, nmr_c=_UPLOAD_C)
    ask = upload_turn('ask', '用这张谱检索候选 CCO 和 COC', 'file')
    assert ask['clarification_kind'] == 'upload_channel' and not ask['tasks']
    result = upload_turn('select', label, 'ask')
    assert result['tasks'] == [f'nmr.retrieval.{channel}.s2m']
    query = result['task_outcomes'][0]['inputs']['query']
    assert query[channel + '_nmr'] == _UPLOAD_HC['nmr_'+channel]['values']


def test_smiles_can_precede_the_missing_channel(upload_turn):
    upload_turn('file', '用附件做氢谱和碳谱归属', nmr_h=_UPLOAD_H)
    ask = upload_turn('molecule', 'CCO', 'file')
    assert ask['missing_spectra'] == ['nmr_c'] and not ask['tasks']
    result = upload_turn('next', previous='molecule', nmr_c=_UPLOAD_C)
    assert result['tasks'] == ['nmr.assignment']*2
    assert [v['inputs']['smiles'] for v in result['task_outcomes']] == ['CCO','CCO']


@pytest.mark.parametrize('prompt,channels,values', [
    ('用刚才的这张谱给它再算一次', {}, _UPLOAD_H),
    ('再算一次', {'nmr_h':[2.514]}, [2.514]),
    ('用这张谱再算一次', {'nmr_c':_UPLOAD_C}, _UPLOAD_C),
])
def test_repeat_assignment_respects_new_measurements(upload_turn, prompt, channels, values):
    upload_turn('first', '给乙醇做归属', nmr_h=_UPLOAD_H)
    out = upload_turn('second', prompt, 'first', **channels)
    assert out['tasks'] == ['nmr.assignment']
    assert out['task_outcomes'][0]['inputs']['peaks_ppm'] == values
    assert set(out['_spectrum_sources'].values()) == ({'second'} if channels else {'first'})


def test_timeout_keeps_sources_for_next_request(chat_service, upload_turn):
    upload_turn('first', '给乙醇氢谱和碳谱做归属', nmr_h=_UPLOAD_H)
    chat_service._run_agent = AsyncMock(side_effect=asyncio.TimeoutError())
    result = upload_turn('second', previous='first', nmr_c=_UPLOAD_C)
    assert '超时' in result['answer']
    assert result['_spectrum_sources'] == {'nmr_h':'first', 'nmr_c':'second'}


_WATER = serve.canonical_xyz('3\nethanol.xyz\nO -1.23e-7 0 0\nH 0.757123456 0.586 0\nH -0.757 0.586 0\n')
_BENT = _WATER.replace('0.757123456', '0.821234567')


@pytest.fixture
def xyz_turn(chat_service):
    chat_service.tool = AsyncMock(return_value={'formula':'H2O','coordinate_method':'XYZ · uploaded conformer'})

    def turn(rid, prompt=serve._FILE_ONLY_PROMPT, previous=None, xyz=None):
        payload = {'kind':'agent', 'prompt':prompt}
        if xyz:
            payload['xyz'] = xyz
        if previous:
            payload['previous_run_id'] = previous
        chat_service.db.execute('insert into runs(id,payload) values(?,?)', (rid,json.dumps(payload)))
        result = asyncio.run(chat_service.agent(None, rid, payload))
        chat_service._finish_run(rid, result)
        return result
    return turn


@pytest.mark.parametrize('prompt', ['请预测它的红外光谱','用 XYZ 生成拉曼','IR','拉曼谱',
                                    'generate IR spectrum from XYZ','请用刚才上传的 XYZ 坐标预测理论红外和拉曼光谱，简述结果。'])
def test_xyz_preview_refresh_and_replacement(chat_service, xyz_turn, prompt):
    file = xyz_turn('file', xyz=_WATER)
    assert file['has_xyz'] and file['tasks'] == [] and 'H2O' in file['answer']
    assert not chat_service.tool.called
    first = xyz_turn('first', prompt, 'file')
    assert first['tasks'] == ['vibrational.forward']
    assert first['task_outcomes'][0]['inputs'] == {'xyz':_WATER}
    assert first['_xyz_source'] == 'file' and 'H2O' in first['answer']
    for rid,previous,new,expected in [('again','first',None,_WATER), ('replace','again',_BENT,_BENT)]:
        out = xyz_turn(rid, '再算一次', previous, new)
        assert out['tasks'] == ['vibrational.forward']
        assert out['task_outcomes'][0]['inputs'] == {'xyz':expected}
    ethanol = xyz_turn('new', '预测乙醇的红外谱', 'replace')
    assert 'has_xyz' not in ethanol
    assert ethanol['task_outcomes'][0]['inputs'] == {'smiles':'CCO'}


def test_xyz_gap_selection_uses_atom_inventory_and_expired_files_do_not_fall_back(chat_service, xyz_turn):
    xyz_turn('file', xyz=_WATER)
    out = xyz_turn('prediction', '先预测红外和拉曼谱，然后估算能隙', 'file')
    assert out['tasks'] == ['vibrational.forward', 'vibrational.gap.ir_raman']
    assert all(row['inputs'] == {'xyz':_WATER} for row in out['task_outcomes'])
    again = xyz_turn('again', '再算一次', 'prediction')
    assert again['tasks'] == out['tasks']
    assert again['_xyz_source'] == 'file'
    chat_service.db.execute("delete from runs where id='file'")
    chat_service.tool.reset_mock()
    expired = xyz_turn('expired', '用刚才的 XYZ 再算一次', 'again')
    assert not expired['tasks'] and '重新上传' in expired['answer']
    chat_service.tool.assert_not_called()


@pytest.mark.parametrize('prompt', ['对这份附件做峰归属','这份附件的氢谱','预测红外谱，然后计算偶极矩',
                                    '根据红外、拉曼和核磁谱估算能隙','预测乙醇的红外光谱'])
def test_xyz_rejects_incompatible_or_ambiguous_requests(chat_service, xyz_turn, prompt):
    chat_service.key = 'test'
    out = xyz_turn('file', prompt, xyz=_WATER)
    assert not out['tasks'] and out['transport'] == 'Input clarification'
    chat_service.tool.assert_not_called()


def test_xyz_never_interprets_legacy_previews_as_peak_lists(chat_service, xyz_turn):
    chat_service.key = 'test'
    prompt = '对这份附件做峰归属\n\n[附带分子 XYZ 坐标] 文件: ethanol.xyz\n' + _WATER
    out = xyz_turn('file', prompt)
    assert not out['tasks'] and '重新上传' in out['answer']
    chat_service.tool.assert_not_called()


def test_xyz_preflight_and_execution_use_only_the_original_structure(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    task = 'vibrational.forward'
    bad_inputs = {'smiles':'CCO','xyz':_BENT,'peaks_ppm':[1.2]}
    validate = _provider_call(task,bad_inputs,'check')
    validate['choices'][0]['message']['tool_calls'][0]['function']['name'] = 'spectra_validate'
    chat_service.completion_stream = Mock(side_effect=[
        validate, _provider_call(task,bad_inputs), {'choices':[{'message':{'content':'已使用上传的坐标。'}}]}])
    chat_service.tool = AsyncMock(return_value={'formula':'H2O','ir':[0.,1.,0.],'raman':[0.,0.7,0.],
                                               'wavenumber':[500.,620.,750.]})
    out = asyncio.run(chat_service.agent(session, 'file', {'prompt':'预测它的红外和拉曼光谱','xyz':_WATER,
        'history':[{'role':'user','content':'给乙醇做峰归属'}]}))
    assert out['tasks'] == [task] and not out.get('provider_error')
    assert chat_service.tool.await_args.args[2] == {'task':task, 'inputs':{'xyz':_WATER}}
    messages = chat_service.completion_stream.call_args_list[-1].args[1]
    assert '0.757123456' not in str(messages) and 'uploaded_xyz' in str(messages)
    assert '"valid": true' in str(messages)


@pytest.mark.parametrize('narrative', [
    '水分子的典型峰位为 3657 cm⁻¹。',
    'IR 最强峰为 1543.7 cm⁻¹，对应弯曲振动，二者已完成模式指认。',
    'IR 1543.7 cm⁻¹，Raman 3753.67 cm⁻¹，另一个峰为 1640 cm⁻¹。',
    'A stretching mode was assigned to the 3753.67 cm^-1 peak.',
])
def test_xyz_unverified_modes_and_unreported_peaks_use_numeric_table(chat_service, narrative):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('vibrational.forward'),
        {'choices':[{'message':{'content':narrative,'reasoning_content':'draft'}}]}])
    value = {'formula':'H2O','ir':[0.,1.,0.,0.16669,0.],'raman':[0.,0.18549,0.,1.,0.],
             'wavenumber':[500.,1543.7,2000.,3753.67,4000.],'coordinate_method':'XYZ · uploaded conformer'}
    chat_service.tool = AsyncMock(return_value=value)
    out = asyncio.run(chat_service.agent(session, 'file', {'prompt':'预测红外和拉曼光谱','xyz':_WATER}))
    assert out['tasks'] == ['vibrational.forward'] and out['results'] == [value] and not out.get('provider_error')
    assert narrative not in out['answer'] and not out.get('reasoning')
    assert '| IR | 1543.7 | 1.0 |' in out['answer'] and '| Raman | 3753.67 | 1.0 |' in out['answer']
    assert '振动模式尚未指认' in out['answer']
    assert chat_service.completion_stream.call_args.kwargs['defer_display']
    assert not serve._needs_vibrational_table('预测 IR 1543.7 cm⁻¹ 和 Raman 3753.67 cm⁻¹。',value)


@pytest.mark.parametrize('ending', ['success', 'length', 'tool_call', 'filter'])
def test_summary_length_retry_is_text_only_and_bounded(chat_service, ending):
    chat_service.key = 'test'
    tool = SimpleNamespace(input_schema={'properties':{}}, name='spectra_predict', description='predict')
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[tool])))
    cutoff = {'choices':[{'message':{'content':'unfinished text'}, 'finish_reason':'length'}]}
    refused = {'choices':[{'message':{'content':''}, 'finish_reason':'content_filter'}]}
    responses = [_provider_call(name, call_id=str(i)) for i, name in enumerate(
        ('vibrational.exp_raman.forward', 'nmr.forward.jcoupling', 'nmr.forward.1H'))]
    responses.append(refused if ending == 'filter' else cutoff)
    responses.append({'success': {'choices':[{'message':{'content':'完成三项预测'}}]},
                      'tool_call': _provider_call('nmr.forward.1H')}.get(ending,cutoff))
    chat_service.completion_stream = Mock(side_effect=responses)
    chat_service.tool = AsyncMock(side_effect=[{'peaks_cm1':[1350]}, {'unit':'Hz'},
                                              {'records':[{'prediction_ppm':[2.1]}]}])
    out = asyncio.run(chat_service.agent(session,'run',{'prompt':
        '预测乙醇的实验拉曼谱、苯的质子耦合常数和丙酮的氢谱'}))
    assert len(out['results']) == chat_service.tool.await_count == 3
    assert 'unfinished text' not in out['answer']
    assert chat_service.completion_stream.call_count == (4 if ending == 'filter' else 5)
    if ending != 'filter':
        retry = chat_service.completion_stream.call_args
        assert not retry.args[2] and 'output limit' in retry.args[1][-1]['content']
        assert len(json.loads(retry.args[1][-2]['content'])['completed_results']) == 3
    if ending == 'success':
        assert out['answer'] == '完成三项预测' and len(out['task_outcomes']) == 3
    else:
        assert out['task_outcomes'][-1]['task'] == 'LLM'
        assert out['task_outcomes'][-1]['status'] == 'failed'


@pytest.mark.parametrize('suffix, expected', [
    ('', {}), (' in methanol', {'solvent':'MeOH'}), (' in MeOH', {'solvent':'MeOH'}),
    (' {"solvent":"MeOH"}', {'solvent':'MeOH'}),
])
def test_optical_medium_is_bound_to_the_user_request(chat_service, suffix, expected):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    chat_service.completion_stream = Mock(side_effect=[
        _provider_call('nmr.hsqc.transpeaknet'), _provider_call('nmr.cosy.forward'),
        _provider_call('uvvis.forward', {'solvent':'MeOH'}),
        {'choices':[{'message':{'content':'Done'}}]}])
    chat_service.tool = AsyncMock(side_effect=[{'peaks':[]}, {'peaks':[]}, {'experimental_lambda_max_nm':270.3}])
    prompt = 'Predict HSQC of ethanol, COSY of benzene and UV-Vis absorption of acetone' + suffix
    result = asyncio.run(chat_service.agent(session,'run',{'prompt':prompt}))
    assert result['answer']=='Done'
    assert chat_service.tool.await_args.args[2]['inputs']=={'smiles':'CC(=O)C',**expected}
    assert result['task_outcomes'][0]['inputs']=={'smiles':'CCO','solvent':'CDCl3'}


@pytest.mark.parametrize('text, inputs', [
    ('预测丙酮在甲醇中的紫外谱', {'smiles':'CC(=O)C','solvent':'MeOH'}),
    ('Predict UV-Vis absorption of methanol', {'smiles':'CO'}),
])
def test_optical_analyte_and_solvent_are_distinct(service, text, inputs):
    assert service._analyze_harness_input('run', text, True)['steps'] == [('uvvis.forward',inputs)]


def test_missing_task_reminder_does_not_silently_dispatch_predictions(chat_service):
    chat_service.key = 'test'
    session = SimpleNamespace(list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])))
    invalid = _provider_call(None)
    valid = _provider_call('vibrational.forward')
    final = {'choices':[{'message':{'content':'Both results are ready.'}}]}
    chat_service.completion_stream = Mock(side_effect=[
        invalid, invalid, valid, _provider_call('nmr.relaxation.noe_t1_forward'), final])
    chat_service.tool = AsyncMock(side_effect=[{'ir':[1.0]}, {'median_t1_seconds':2.4}])
    prompt = 'Predict theoretical IR and Raman spectra of ethanol and NOE contacts and T1 relaxation of benzene'
    result = asyncio.run(chat_service.agent(session,'run',{'prompt':prompt},timeout=4))
    assert not result.get('provider_error')
    assert result['tasks']==['vibrational.forward','nmr.relaxation.noe_t1_forward']
    assert chat_service.tool.await_count==2
    assert any('Next arguments:' in str(m) and 'CCO' in str(m)
               for m in chat_service.completion_stream.call_args_list[2].args[1])
