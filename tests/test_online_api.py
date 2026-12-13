"""Anonymous API boundaries; real model execution is checked separately."""
import asyncio
import io
import json
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
import uuid

from online_api.serve import Service, clean, handler, public_inputs, model_tool_message


class PublicAPIContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = Service(SimpleNamespace(database=Path(self.tmp.name) / 'runs.sqlite',
            model='test', models_root=Path('/server/nmr'), portable_root=Path('/server/vib'),
            model_python='/server/python'), 'test-only-secret')
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever)
        self.thread.start()
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0), self.loop).result(timeout=2)
        self.service.loop = self.loop
        self.service.queue = asyncio.Queue()
        self.service.ready = True

    def tearDown(self):
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0), self.loop).result(timeout=2)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join()
        self.loop.close()
        self.service.db.close()
        self.tmp.cleanup()

    def test_tokenplan_model_picker_is_scoped_to_its_endpoint(self):
        self.service.args.base_url = 'https://discovery-api.intern-ai.org.cn/v1'
        self.assertIn('TokenPlan', self.service.status()['provider'])
        self.assertIn('Sage-A1.5', self.service.status()['available_models'])
        payload = {'kind':'agent', 'prompt':'Hello', 'model':'intern-s2'}
        run = self.service.submit(payload, 'client')
        asyncio.run_coroutine_threadsafe(self.service.queue.get(), self.loop).result(timeout=2)
        self.assertEqual(self.service._ephemeral_providers[run['id']], {'model':'intern-s2'})
        self.service.args.base_url = 'https://example.invalid/intern-ai.org.cn'
        self.assertNotIn('TokenPlan', self.service.status()['provider'])
        self.assertEqual(self.service.status()['available_models'], ['test'])
        run = self.service.submit(payload, 'client')
        asyncio.run_coroutine_threadsafe(self.service.queue.get(), self.loop).result(timeout=2)
        self.assertNotIn(run['id'], self.service._ephemeral_providers)

    def test_custom_endpoint_cannot_inherit_gateway_credentials(self):
        self.service.args.base_url = 'https://discovery-api.intern-ai.org.cn/v1'
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler(self.service))
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        with patch('online_api.serve.subprocess.run') as worker:
            connection = HTTPConnection(*server.server_address, timeout=3)
            try:
                connection.request('POST', '/api/rsi/discover', json.dumps({
                    'mode': 'llm_deepseek', 'api_base': 'https://example.invalid/v1',
                }))
                response = connection.getresponse()
                self.assertEqual(response.status, 400)
                body = response.read().decode()
                self.assertIn('requires its own API key', body)
                self.assertNotIn(self.service.key, body)
                worker.assert_not_called()
            finally:
                connection.close()

    def test_xyz_fingerprint_ignores_comments_but_not_coordinates(self):
        xyz = '3\nethanol.xyz\nO -1.23e-7 0 0\nH 0.757123456 0.586 0\nH -0.757 0.586 0\n'
        payload = {'kind':'agent','prompt':'predict IR','xyz':xyz,'request_id':str(uuid.uuid4()),
                   '_xyz_source':'ignored'}
        run = self.service.submit(payload, 'client')
        self.assertEqual(self.service.submit({**payload,'xyz':xyz.replace('ethanol.xyz','')}, 'client'), run)
        with self.assertRaisesRegex(ValueError,'request_id'):
            self.service.submit({**payload,'xyz':xyz.replace('123456','123457')}, 'client')
        rid, request = asyncio.run_coroutine_threadsafe(self.service.queue.get(), self.loop).result(timeout=2)
        self.assertIn('-0.000000123', request['xyz'])
        self.assertNotIn('ethanol.xyz', request['xyz'])
        self.assertNotIn('_xyz_source', request)
        self.service._finish_run(rid, {'answer':'done','has_xyz':True,'_xyz_source':rid,
            'task_outcomes':[{'task':'vibrational.forward','status':'completed','inputs':{'xyz':request['xyz']}}]})
        self.service.event(rid,'tool_start',{'args':{'xyz':request['xyz']}})
        public = self.service.get(rid)
        self.assertTrue(public['result']['has_xyz'])
        self.assertNotIn('_xyz_source', str(public))
        self.assertNotIn('0.757123456', str(public))

    def test_invalid_xyz_does_not_consume_quota(self):
        xyz = '2\n\nH 0 0 0\nH 0.74 0 0'
        for bad in [None, [], xyz.replace('2','3'), xyz + '\n' + xyz, xyz.replace('H','Xx'),
                    xyz.replace('H','Og'), *[xyz.replace('0.74', v) for v in ['NaN','∞','1e500','0.01','6','1 2']]]:
            with self.assertRaises(ValueError):
                self.service.submit({'kind':'agent','prompt':'IR','xyz':bad}, 'client')
        with self.assertRaises(ValueError):
            public_inputs({'xyz':xyz,'smiles':'CCO'},'vibrational.forward')
        with self.assertRaises(ValueError):
            public_inputs({'xyz':xyz},'nmr.assignment')
        self.assertEqual(self.service.db.execute('select count(*) from budgets').fetchone()[0], 0)

    def test_xyz_cache_and_gap_input_preserve_conformer(self):
        xyz = '2\n\nH 0 0 0\nH 0.74 0 0'
        task = 'vibrational.forward'
        first = public_inputs({'xyz':xyz}, task)
        second = public_inputs({'xyz':xyz.replace('0.74','0.75')}, task)
        rid = self.service.submit({'kind':'tool','task':task,'inputs':first}, 'client')['id']
        grids = [{'ir':[0.]*1023+[i],'raman':[i]+[0.]*1023} for i in (0.5,1.)]
        self.service.geometry = Mock(side_effect=grids)
        self.service.vib_gap = Mock(return_value={'gap_ev':2.0})
        def call(name, fields):
            return asyncio.run(self.service.tool(None,rid,{'task':name,'inputs':fields}))
        self.assertEqual([call(task,f)['ir'][-1] for f in (first,second,first)], [0.5,1.,0.5])
        self.assertEqual(call('vibrational.gap.ir',second),{'gap_ev':2.0})
        self.service.vib_gap.assert_called_once_with('vibrational.gap.ir',{'ir':grids[1]['ir'],'spectrum_source':'Equiformer-v3 · XYZ'})
        self.assertEqual(self.service.geometry.call_count,2)

    def test_cached_geometry_cannot_override_an_exclusion_or_supplied_spectrum(self):
        from online_api import serve
        s = self.service
        supplied = [0.25]+[0.]*1023
        generated = [0.]*1023+[1.]
        s.geometry = Mock(return_value={'ir':generated,'smiles':'CCO','reference_profile':'openspec'})
        s.vib_gap = Mock(side_effect=lambda task, inp: {'gap_ev':inp['ir'][0]+2.})
        s.event = Mock()
        async def check():
            async def gap(name, fields, exclude):
                token = serve._DECLINED_MODELS.set([('vibrational.forward',None)] if exclude else [])
                try:
                    return await s.tool(None,name,{'task':'vibrational.gap.ir','inputs':{'smiles':'CCO',**fields}})
                finally:
                    serve._DECLINED_MODELS.reset(token)
            first = await gap('first',{},False)
            warm, blocked, measured, malformed = await asyncio.gather(
                gap('warm',{},False), gap('declined',{},True), gap('measured',{'ir':supplied},True),
                gap('bad',{'ir':[1.2,1.3]},False), return_exceptions=True)
            self.assertEqual(first,{'gap_ev':2.})
            self.assertEqual(warm,first)
            self.assertIsInstance(blocked,ValueError)
            self.assertIn('excludes vibrational.forward',str(blocked))
            self.assertEqual(measured,{'gap_ev':2.25})
            self.assertIsInstance(malformed,ValueError)
            self.assertIn('1024',str(malformed))
        asyncio.run(check())
        self.assertEqual(s.geometry.call_count,1)
        self.assertEqual(s.vib_gap.call_count,2)

    def test_incomplete_or_mismatched_vibrational_channels_are_rejected_before_queueing(self):
        grid = [0.]*1023+[1.]
        full = 'vibrational.gap.ir_raman_hc'
        for task,fields in [
            (full,{'ir':grid,'raman':grid}), (full,{'ir':grid,'raman':grid,'nmr_h':[1.]}),
            (full,{'ir':grid,'raman':grid,'nmr_c':[2.]}),
            (full,{'smiles':'CCO','nmr_h':[True]}), (full,{'smiles':'CCO','nmr_c':[]}),
            ('vibrational.gap.raman',{'smiles':'CCO','raman':[1.]*997}),
            ('vibrational.gap.ir',{'smiles':'CCO','ir':[[1.]]*1024}),
            ('vibrational.gap.ir',{'smiles':'CCO','ir':[True]*1024}),
            ('vibrational.gap.ir',{'smiles':'CCO','reference_profile':'qm9s'}),
            ('vibrational.gap.raman',{'smiles':'CCO','ir':[1.]*1024}),
            ('vibrational.ir.nist_calibrate',{'smiles':'CCO','ir':[]}),
            ('vibrational.retrieval.ir',{'smiles':'CCO','ir':None}),
        ]:
            with self.subTest(task=task,fields=sorted(fields)), self.assertRaises(ValueError):
                self.service.submit({'kind':'tool','task':task,'inputs':fields},'client')
        self.assertEqual(self.service.db.execute('select count(*) from budgets').fetchone()[0],0)

    def test_four_channel_gap_never_uses_a_model_with_missing_nuclei(self):
        from online_api import warm_worker
        s = self.service
        s.event = Mock()
        grid = [0.]*1023+[1.]
        s.geometry = Mock(return_value={'ir':grid,'raman':grid,'nmr_h':[1.3],'nmr_c':[]})
        s.vib_gap = Mock(return_value={'gap_ev':3.})
        task = 'vibrational.gap.ir_raman_hc'
        with self.assertRaisesRegex(ValueError,'nmr_c'):
            warm_worker._run_vib_gap({'task':task,'ir':grid,'raman':grid})
        with self.assertRaisesRegex(ValueError,'nmr_c'):
            asyncio.run(s.tool(None,'missing',{'task':task,'inputs':{'smiles':'O'}}))
        s.vib_gap.assert_not_called()
        with self.assertRaisesRegex(ValueError,'nmr_c'):
            asyncio.run(s.tool(None,'partial',{'task':task,'inputs':{'ir':grid,'raman':grid,'nmr_h':[1.3]}}))
        s.vib_gap.assert_not_called()

    def test_vibrational_interpretation_uses_returned_grid_and_channel_intensities(self):
        value = {'wavenumber':[430.,435.25,441.,451.,460.,462.,470.],
                 'ir':[0.,0.2,0.,1.,0.,0.5,0.],'raman':[0.,1.,0.,0.2,0.,0.,0.]}
        view = json.loads(model_tool_message({'completed':True,'task':'vibrational.forward','result':value}))
        maxima = view['prediction_summary']['predicted_local_maxima_by_intensity']
        self.assertEqual([v['cm-1'] for v in maxima['ir']], [451.,462.,435.25])
        self.assertEqual([v['cm-1'] for v in maxima['raman']], [435.25,451.])

    def test_spectrum_references_are_internal_to_the_service(self):
        request = {'kind':'agent', 'prompt':'请查看附件',
                   'spectra':{'nmr_h':{'domain':'experimental', 'values':[1.23456]}},
                   '_spectrum_sources':{'nmr_c':'client-supplied'}, '_spectrum_subjects':{'nmr_h':'CCO'},
                   '_joint_spectra':True, '_missing_subject':'CCO'}
        run = self.service.submit(request, 'client')
        rid = run['id']
        self.service._finish_run(rid, {'answer':'已收到', 'has_spectra':True, '_spectrum_sources':{'nmr_h':rid},
                                       '_spectrum_subjects':{'nmr_h':'CCO'}, '_missing_subject':'CCO',
                                       '_joint_spectra':True})
        payload, result = self.service.db.execute('select payload,result from runs where id=?', (rid,)).fetchone()
        self.assertNotIn('_spectrum_sources', json.loads(payload))
        self.assertNotIn('_spectrum_subjects', json.loads(payload))
        self.assertNotIn('_joint_spectra', json.loads(payload))
        self.assertNotIn('_missing_subject', json.loads(payload))
        self.assertEqual(json.loads(result)['_spectrum_sources'], {'nmr_h':rid})
        public = self.service.get(rid)
        self.assertEqual(public['result'], {'answer':'已收到', 'has_spectra':True})
        self.assertNotIn('payload', public)

    def test_browser_cannot_override_model_paths(self):
        run = self.service.submit({'kind': 'tool', 'task': 'nmr.forward.13C',
            'inputs': {'smiles': 'CCO', 'root': '/attacker', 'python': 'bad',
                       'model_settings': {'root': '/attacker'}}}, 'client')
        payload = self.service.db.execute('SELECT payload FROM runs WHERE id=?', (run['id'],)).fetchone()[0]
        self.assertNotIn('attacker', payload)
        self.assertEqual(self.service.settings('nmr.forward.13C')['root'], '/server/nmr')

    def test_unknown_tasks_and_malformed_requests_are_rejected(self):
        for payload in [[], {'kind': 'tool', 'task': 'shell', 'inputs': {}},
                        {'kind': 'agent', 'prompt': ' '}, {'kind': 'agent', 'prompt': 'x' * 6001}]:
            with self.assertRaises(ValueError): self.service.submit(payload, 'client')

    def test_public_candidate_and_peak_limits(self):
        self.assertEqual(len(public_inputs({'candidates': ['CCO'] * 64})['candidates']), 64)
        for inputs in [{'smiles': 'C' * 257}, {'candidates': ['CCO'] * 65},
                       {'candidates': ['CCO', {'python': 'bad'}]}, {'nmr_h': [1.] * 257}]:
            with self.assertRaises(ValueError): public_inputs(inputs)

    def test_nonfinite_numbers_are_rejected_before_queueing(self):
        for invalid in (float('inf'), -float('inf'), float('nan')):
            with self.assertRaisesRegex(ValueError, 'finite'):
                self.service.submit({'kind':'tool', 'task':'uvvis.retrieval',
                                     'inputs':{'peaks_nm':[240.0,invalid]}}, 'client')
        self.assertEqual(self.service.db.execute('select count(*) from budgets').fetchone()[0], 0)

    def test_invalid_worker_output_is_not_cached(self):
        self.service.args.solution_python = 'unused'
        payload = {'task':'vibrational.dipole','inputs':{'smiles':'CCO'}}
        run = self.service.submit({'kind':'tool', **payload}, 'client')
        self.service.local_worker = lambda *args: {'dipole':float('nan')}
        with self.assertRaisesRegex(ValueError, 'non-finite'):
            asyncio.run(self.service.tool(None, run['id'], payload))
        self.assertFalse(self.service._result_cache)
        self.service.local_worker = lambda *args: {'dipole':1.2}
        self.assertEqual(asyncio.run(self.service.tool(None, run['id'], payload)), {'dipole':1.2})
        events = self.service.get(run['id'])['events']
        self.assertEqual([row['type'] for row in events], ['tool_start','tool_error','tool_start','tool_end'])
        ids = [row['data']['id'] for row in events]
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(ids[2], ids[3])
        self.assertNotEqual(ids[0], ids[2])

    def test_failed_local_step_gets_one_terminal_event_and_keeps_other_molecules(self):
        self.service.args.solution_python = 'unused'
        self.service.key = None
        payload = {'kind':'agent','prompt':'计算乙醇的偶极矩，然后计算苯的偶极矩，然后计算甲醇的偶极矩'}
        rid = self.service.submit(payload,'client')['id']
        self.service.local_worker = Mock(side_effect=[{'dipole_moment_debye':1.6},ValueError('model failed'),
                                                      {'dipole_moment_debye':1.7}])
        result = asyncio.run(self.service.agent(None, rid, payload))
        self.service._finish_run(rid, result)
        run = self.service.get(rid)
        self.assertEqual(run['status'],'failed')
        self.assertEqual([r['inputs']['smiles'] for r in result['task_outcomes']],['CCO','c1ccccc1','CO'])
        self.assertEqual([r['dipole_moment_debye'] for r in result['results']], [1.6,1.7])
        events = [e for e in run['events'] if e['type'].startswith('tool_')]
        self.assertEqual([e['type'] for e in events],['tool_start','tool_end','tool_start','tool_error','tool_start','tool_end'])
        for begin, end in zip(events[::2],events[1::2]):
            self.assertEqual(begin['data']['id'],end['data']['id'])

    def test_mcp_error_redaction_and_cancelled_attempt_keep_original_ids(self):
        payload = {'kind':'tool','task':'nmr.forward.13C','inputs':{'smiles':'CCO'}}
        rid = self.service.submit(payload, 'client')['id']
        session = SimpleNamespace(call_tool=AsyncMock(side_effect=[
            RuntimeError('failed test-only-secret'), asyncio.CancelledError()]))
        with self.assertRaisesRegex(ValueError,'redacted'):
            asyncio.run(self.service.call(session,rid,'spectra_predict',payload))
        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(self.service.call(session,rid,'spectra_predict',payload))
        events = self.service.get(rid)['events']
        self.assertNotIn('test-only-secret', str(events))
        self.assertEqual([row['type'] for row in events],['tool_start','tool_error']*2)
        for begin, end in zip(events[::2],events[1::2]):
            self.assertEqual(begin['data']['id'],end['data']['id'])
        self.assertFalse(events[1]['data']['interrupted'])
        self.assertTrue(events[3]['data']['interrupted'])

    def test_measured_shifts_keep_sign_and_exponent(self):
        values = [-0.25, 12., 0.5]
        text = '¹H NMR (400 MHz) δ −.25, 1.2e1 (d, J=7 Hz), .5'
        self.assertEqual(public_inputs({'peaks_ppm': text})['peaks_ppm'], values)
        self.assertEqual(public_inputs({'source_ppm': ['δ −.25e1 ppm']})['source_ppm'], -2.5)
        for fields in ({'peaks_ppm': [True]}, {'peaks_ppm': [{'ppm': None}]},
                       {'source_ppm': [1., 2.]}, {'source_ppm': '1 or 2 ppm'}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                public_inputs(fields)

    def test_assignment_and_retrieval_use_the_supplied_nuclei(self):
        fields = {'1H': [-.25], '13C': [58.]}
        with self.assertRaisesRegex(ValueError, 'nucleus'):
            public_inputs(fields, 'nmr.assignment')
        self.assertEqual(public_inputs({'1H': [-.25]}, 'nmr.assignment'),
                         {'nucleus': '1H', 'peaks_ppm': [-.25]})
        self.assertEqual(public_inputs({**fields, 'nucleus': '13C'}, 'nmr.assignment')['peaks_ppm'], [58.])
        self.assertEqual(public_inputs({'1H': [1.2], 'tolerance_ppm': .15}, 'nmr.assignment')['tolerance_ppm'], .15)
        with self.assertRaisesRegex(ValueError, 'tolerance'):
            public_inputs({'1H': [1.2], 'tolerance_ppm': 0}, 'nmr.assignment')
        for task in ('nmr.retrieval.hc.s2m', 'nmr.generation.hc'):
            normalized = public_inputs(fields, task)
            self.assertEqual(normalized['query'], {'h_nmr': [{'chemical_shift': '-0.25'}],
                                                   'c_nmr': [{'chemical_shift': '58.0'}]})
            self.assertEqual(public_inputs(normalized, task), normalized)
            self.assertEqual(public_inputs({'1H': '−.25, 1.2e1, .5'}, task)['query']['h_nmr'],
                             [{'chemical_shift': '-0.25, 12, 0.5'}])

    def test_structured_model_tokens_keep_shift_values_and_interval_width(self):
        from spec2struct_fork.structured import SHIFT, WIDTH, parse_nmr_record
        rows = parse_nmr_record({'chemical_shift': '−.25, 1.2e1, .5–1.5 (d, J=7 Hz)'}, 'h')
        self.assertEqual([(row[SHIFT], row[WIDTH]) for row in rows], [(-.25, 0.), (12., 0.), (1., 1.)])

    def test_agent_spectra_validate_before_queue_and_participate_in_idempotency(self):
        self.assertTrue(self.service.status()['supports_spectrum_inputs'])
        payload = {'kind':'agent', 'prompt':'用附件给乙醇做归属', 'request_id':str(uuid.uuid4())}
        for key,values in [('nmr_h',[]),('nmr_c',[True]),('nmr_c',[1.2]*257),('nmr_h',[float('nan')]),
                           ('hsqc_peaks',[[3.2]]),('hsqc_peaks',[[1,True]]),('ir',[1.]*1024),('raman',[1.,0.]),
                           ('ir',[0.]*1023+[1.1]),('unknown',[1.])]:
            with self.assertRaises(ValueError):
                self.service.submit({**payload,'spectra':{key:{'domain':'experimental','values':values}}},'client')
        self.assertEqual(self.service.db.execute('select count(*) from runs').fetchone()[0],0)
        spectra = {'nmr_h':{'domain':'experimental','values':[-0.123456,1.18247]}}
        run = self.service.submit({**payload,'spectra':spectra},'client')
        stored = self.service.db.execute('select payload from runs where id=?',(run['id'],)).fetchone()[0]
        self.assertEqual(json.loads(stored)['spectra'],spectra)
        self.assertEqual(self.service.submit({**payload,'spectra':spectra},'client'),run)
        spectra['nmr_h']['values'][0] = -0.124
        with self.assertRaisesRegex(ValueError, 'different request'):
            self.service.submit({**payload,'spectra':spectra},'client')

    def test_concurrent_queue_is_bounded(self):
        payload = {'kind': 'tool', 'task': 'nmr.forward.13C', 'inputs': {'smiles': 'CCO'}}
        for _ in range(24): self.service.submit(payload, 'client')
        with self.assertRaisesRegex(ValueError, 'queue is full'): self.service.submit(payload, 'client')

    def test_simultaneous_retries_share_one_run_and_one_budget_charge(self):
        payload = {'kind':'agent', 'prompt':'predict 13C NMR for ethanol', 'request_id':str(uuid.uuid4())}
        barrier = threading.Barrier(12)
        def submit(_):
            barrier.wait(timeout=5)
            return self.service.submit(payload, 'client')
        with ThreadPoolExecutor(max_workers=12) as workers:
            replies = list(workers.map(submit, range(12)))
        self.assertEqual(len({reply['id'] for reply in replies}), 1)
        self.assertEqual(self.service.db.execute('select count(*) from runs').fetchone()[0], 1)
        self.assertEqual(self.service.db.execute('select used from budgets order by key').fetchall(), [(1,)] * 3)
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0),self.loop).result(timeout=2)
        self.assertEqual(self.service.queue.qsize(), 1)
        another = self.service.submit({**payload,'request_id':str(uuid.uuid4())}, 'client')
        self.assertNotEqual(another['id'], replies[0]['id'])

    def test_replay_returns_existing_result_even_when_queue_is_full(self):
        payload = {'kind':'tool','task':'nmr.forward.13C','inputs':{'smiles':'CCO'}}
        original = {**payload,'request_id':str(uuid.uuid4())}
        run_id = self.service.submit(original, 'client')['id']
        self.service._finish_run(run_id, {'result':{'value':2}})
        for _ in range(24):
            self.service.submit(payload, 'client')
        self.assertEqual(self.service.submit(original, 'client'), {'id':run_id, 'status':'completed'})
        with self.assertRaisesRegex(ValueError, 'request_id'):
            self.service.submit({**original,'inputs':{'smiles':'CCC'}},'client')
        self.assertEqual(self.service.db.execute('select count(*) from runs').fetchone()[0], 25)

    def test_queue_scheduling_failure_rolls_back_charges_and_credentials(self):
        payload = {'kind':'agent','prompt':'predict ethanol 1H','request_id':str(uuid.uuid4()),
                   'provider':{'api_key':'only-in-memory','base_url':'https://example.invalid/v1'}}
        with patch.object(self.loop,'call_soon_threadsafe',side_effect=RuntimeError('closed')):
            with self.assertRaisesRegex(ValueError,'queue'):
                self.service.submit(payload, 'client')
        self.assertFalse(self.service._ephemeral_providers)
        self.assertEqual(self.service.db.execute('select count(*) from budgets').fetchone()[0], 0)
        self.assertEqual(self.service.db.execute('select count(*) from runs').fetchone()[0], 0)
        run_id = self.service.submit(payload, 'client')['id']
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0),self.loop).result(timeout=2)
        self.assertIn(run_id,self.service._ephemeral_providers)
        self.assertNotIn('only-in-memory', ''.join(self.service.db.iterdump()))
        self.assertEqual(self.service.submit(payload, 'client')['id'], run_id)

    def test_run_survives_retry_after_restart_until_normal_retention_expiry(self):
        payload = {'kind':'agent','prompt':'predict ethanol 1H','request_id':str(uuid.uuid4())}
        run_id = self.service.submit(payload, 'client')['id']
        args = self.service.args
        asyncio.run_coroutine_threadsafe(asyncio.sleep(0),self.loop).result(timeout=2)
        self.service.db.close()
        self.service = Service(args, 'test-only-secret')
        self.service.loop, self.service.queue, self.service.ready = self.loop, asyncio.Queue(), True
        self.assertEqual(self.service.submit(payload, 'client'), {'id':run_id, 'status':'failed'})
        self.assertTrue(self.service.queue.empty())
        self.assertEqual(self.service.submission_receipt(payload['request_id'])['status'], 'failed')
        self.service.db.execute("update runs set created=0 where id=?", (run_id,))
        self.assertNotEqual(self.service.submit(payload, 'client')['id'], run_id)
        self.assertIsNone(self.service.get(run_id))

    def test_receipt_http_lookup_is_read_only_and_returns_no_prompt_or_key(self):
        self.assertTrue(self.service.status()['supports_submission_lookup'])
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler(self.service))
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        request_id = str(uuid.uuid4())

        def lookup(expected, token=request_id):
            connection = HTTPConnection(*server.server_address, timeout=3)
            try:
                connection.request('GET', '/api/submissions/' + token + '?poll=1')
                response = connection.getresponse()
                self.assertEqual(response.status, expected)
                self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                return json.loads(response.read())
            finally:
                connection.close()

        lookup(404)
        self.assertFalse(self.service.db.execute('select * from budgets').fetchall())
        payload = {'kind':'agent', 'prompt':'predict the spectrum of ethanol', 'request_id':request_id,
                   'provider':{'api_key':'secret', 'base_url':'https://example.invalid/v1'}}
        original = self.service.submit(payload, 'client')
        self.assertEqual(lookup(200, request_id.upper()), {**original,'request_id':request_id})
        lookup(404, str(uuid.uuid4()))
        with self.service.lock, self.service.db:
            self.service.db.execute("update runs set status='running', created=0")
        self.assertEqual(lookup(200)['status'], 'running')
        with self.service.lock, self.service.db:
            self.service.db.execute("update runs set status='completed'")
        lookup(404)
        self.assertEqual(self.service.db.execute('select count(*) from runs').fetchone()[0], 1)
        self.assertEqual(self.service.db.execute('select used from budgets').fetchall(), [(1,)] * 3)

    def test_invalid_submission_id_never_consumes_quota(self):
        for invalid in ('', 'not-a-uuid', 12, [], str(uuid.uuid1())):
            with self.assertRaisesRegex(ValueError,'request_id'):
                self.service.submit({'kind':'agent','prompt':'test','request_id':invalid}, 'client')
        self.assertFalse(self.service.db.execute('select * from budgets').fetchall())

    def test_global_agent_budget_precedes_provider_calls(self):
        import time
        self.service.db.execute('INSERT INTO budgets VALUES (?,800)', ('daily:' + str(int(time.time() // 86400)) + ':agent',))
        self.service.db.commit()
        with self.assertRaisesRegex(ValueError, 'daily'):
            self.service.submit({'kind': 'agent', 'prompt': 'Predict CCO'}, 'new-client')
        self.assertEqual(self.service.db.execute('SELECT count(*) FROM runs').fetchone()[0], 0)

    def test_public_status_omits_inactive_workers_and_interpreter_paths(self):
        self.service._warm_pool._procs.update({
            '/mnt/test/python':Mock(poll=Mock(return_value=None)),
            ('/mnt/test/python','geo'):Mock(poll=Mock(return_value=None)),
            ('/mnt/test/python','ms'):Mock(poll=Mock(return_value=1)),
        })
        status = self.service.status()
        self.assertTrue(status['supports_request_id'])
        self.assertEqual(status['warm_workers'], ['model','geo'])
        self.assertNotIn('/mnt/test', str(status))

    def test_one_shot_fallback_uses_the_same_worker_protocol(self):
        process = SimpleNamespace(returncode=0, stdout='init\nOMS_WARM_V1:{"ok":true,"result":{"count":1}}\n')
        with patch.object(self.service._warm_pool, 'call', side_effect=BrokenPipeError), \
                patch('online_api.serve.subprocess.run', return_value=process) as run:
            inputs = {'task':'ms.annotation.magma', 'inputs':{'smiles':'CCO'}}
            self.assertEqual(self.service.local_worker('online_api.v7_task', inputs, 'python'), {'count':1})
            self.assertEqual(run.call_args.args[0], ['python','-m','online_api.warm_worker'])
            self.assertEqual(json.loads(run.call_args.kwargs['input']),
                             {'module':'online_api.v7_task', 'inputs':inputs})
            process.stdout = 'OMS_WARM_V1:{"ok":false,"error":"Invalid peak"}\n'
            with self.assertRaisesRegex(ValueError, 'Invalid peak'):
                self.service.local_worker('online_api.v7_task', inputs, 'python')

    def test_one_bad_model_result_does_not_kill_worker(self):
        from online_api import warm_worker
        requests = io.StringIO('{"module":"test","inputs":{}}\n' * 2)
        output = io.StringIO()
        worker = Mock(side_effect=[{'mass':float('nan')}, {'mass':12.0}])
        with patch.dict(warm_worker.HANDLERS, {'test':worker}), \
                patch('sys.stdin', requests), patch('sys.stdout', output):
            warm_worker.main()
        first, second = [json.loads(s.removeprefix('OMS_WARM_V1:')) for s in output.getvalue().splitlines()]
        self.assertFalse(first['ok'])
        self.assertEqual(second, {'ok':True, 'result':{'mass':12.0}})

    def test_service_shutdown_stops_prewarm_and_blocks_worker_restart(self):
        pool = self.service._warm_pool
        proc = Mock(poll=Mock(return_value=None))
        pool._procs['python'] = proc
        pool.close()
        pool.close()
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once()
        self.assertEqual(pool.active_workers(), [])
        with patch('online_api.serve.subprocess.run') as run:
            with self.assertRaisesRegex(ValueError, 'shutting down'):
                self.service.local_worker('online_api.v7_task', {}, 'python')
            run.assert_not_called()

    def test_private_paths_are_removed_without_changing_scientific_values(self):
        value = clean({'result': {'prediction_ppm': [17.774, 57.774]},
                       'python': '/mnt/private/python', 'checkpoint': '/mnt/private/weights.pt'})
        self.assertEqual(value['result']['prediction_ppm'], [17.774, 57.774])
        self.assertNotIn('/mnt', str(value))
        self.assertNotIn('python', value)

    def test_dense_ms_output_remains_valid_json_with_actual_highest_peaks(self):
        import json
        peaks = [[float(i), i / 10000.] for i in range(4000)]
        result = {'completed': True, 'task': 'ms.forward.glacier',
                  'result': {'predicted_peaks': peaks, 'instrument': 'QTOF', 'adduct': '[M+H]+'}}
        shown = json.loads(model_tool_message(result))['prediction_summary']
        self.assertEqual(shown['predicted_peak_count'], 4000)
        self.assertEqual(shown['top20_predicted_peaks_by_intensity'], list(reversed(peaks[-20:])))
        self.assertEqual(len(result['result']['predicted_peaks']), 4000)

    def test_agent_reads_assignment_alternatives_as_atom_indices(self):
        import json
        from online_api.serve import ROOT
        case = json.loads((ROOT / 'website/assets/harness/quercetin-agent.json').read_text())
        result = next(e['data']['result'] for e in case['events']
                      if e['type'] == 'tool_end' and e['data']['name'] == 'spectra_predict')
        raw = next(row for row in result['result']['assignments'] if row['observed_ppm'] == 115.0)
        shown = json.loads(model_tool_message(result))['result']
        peak = next(row for row in shown['assignments'] if row['observed_ppm'] == 115.0)
        self.assertEqual(shown['observed_peaks'], 14)
        self.assertEqual(raw['other_sites_within_tolerance'], [3, 8])
        self.assertEqual(peak['alternative_atom_index_groups'],
                         [result['result']['sites'][i]['atom_indices'] for i in (3, 8)])
        self.assertNotIn('other_sites_within_tolerance', peak)


if __name__ == '__main__': unittest.main()
