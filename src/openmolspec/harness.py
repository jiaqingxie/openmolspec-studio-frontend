"""Spectra Harness: validated, observable model calls by spectroscopy family.

Inspired by the replaceable tool/service boundaries in DeepSeek Harness:
https://github.com/deepseek-ai/deepseek-harness . No DSH runtime is required.
"""
from dataclasses import dataclass
import hashlib
import json
import math
import time


def _finite_vector(value, name, length=None):
    if not isinstance(value,(list,tuple)) or not value or (length is not None and len(value)!=length):
        raise ValueError(f'{name} requires '+(f'{length} finite values' if length else 'a nonempty numeric list'))
    if any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in value):
        raise ValueError(f'{name} contains nonfinite or nonnumeric values')


@dataclass
class HarnessPlugin:
    """Backend functions for a family of spectroscopy tasks.

    Parameters
    ----------
    name : str
        Display name of the model family.
    task_ids : tuple of str
        Task identifiers served by this plugin.
    validate : callable
        ``validate(task, inputs, model_config)`` checks the request and raises
        ``ValueError`` for invalid fields.
    execute : callable
        ``execute(task, inputs, model_config)`` runs the model and returns a
        JSON-serializable prediction dictionary.
    """
    name: str
    task_ids: tuple
    validate: object
    execute: object


class SpectraHarness:
    """Discover, validate and run spectroscopy model tasks.

    Parameters
    ----------
    plugins : iterable of HarnessPlugin or None, default None
        Model plugins to register. ``None`` installs the NMR, MS and vibrational
        plugins returned by :func:`default_plugins`.

    Examples
    --------
    >>> harness = SpectraHarness()
    >>> tasks = harness.catalog()
    >>> inputs = {'smiles': 'CCO'}
    >>> settings = {'root': 'models', 'python': '/path/to/nmr-env/bin/python'}
    >>> harness.validate('nmr.forward.13C', inputs, settings)['valid']
    True
    """
    def __init__(self,plugins=None):
        self.plugins={}
        for plugin in plugins or default_plugins():
            for task_id in plugin.task_ids:
                if task_id in self.plugins:raise ValueError('Task already registered: '+task_id)
                self.plugins[task_id]=plugin

    def catalog(self):
        """List the registered model tasks.

        Returns
        -------
        list of dict
            Task ID, title, modalities, data domain and Harness family name.
        """
        from openmolspec_bench.catalog import records
        return [{'task':r['id'],'title':r['title'],'modalities':r['modalities'],'domain':r['domain'],
                 'harness':self.plugins[r['id']].name} for r in records() if r['id'] in self.plugins]

    def validate(self,task,inputs,model_config):
        """Check task fields and spectral array shapes.

        Parameters
        ----------
        task : str
            Registered task identifier.
        inputs : dict
            Molecular or spectral fields expected by the selected task.
        model_config : dict
            Model paths and runtime settings. NMR uses ``root`` or
            ``checkpoint``; MS uses ``source`` and ``weights``; vibrational
            models use ``root``. ``python`` selects the model environment.

        Returns
        -------
        dict
            ``valid=True``, task identifier and plugin family.

        Raises
        ------
        ValueError
            If a task or required request field is invalid.
        """
        if task not in self.plugins:raise ValueError('No direct-call harness registered for '+task)
        if not isinstance(inputs,dict) or not isinstance(model_config,dict):raise ValueError('inputs and model_config must be objects')
        self.plugins[task].validate(task,inputs,model_config)
        return {'valid':True,'task':task,'harness':self.plugins[task].name}

    def run(self,task,inputs,model_config,*,repeats=1):
        """Run a model request and return its prediction and call history.

        Parameters
        ----------
        task : str
            Model task from :meth:`catalog`.
        inputs : dict
            Task inputs, using the same fields as :meth:`validate`.
        model_config : dict
            Model and interpreter paths for the selected plugin.
        repeats : int, default 1
            Number of identical calls, from 1 to 5.

        Returns
        -------
        dict
            ``completed``, ``result``, ``calls``, prediction/output hashes and
            repeat equality fields. For repeated requests, ``repeat_results``
            contains the individual outputs. Each call records elapsed seconds,
            status and, on failure, its error type and message.
        """
        self.validate(task,inputs,model_config)
        if isinstance(repeats,bool) or not isinstance(repeats,int) or not 1<=repeats<=5:raise ValueError('repeats must be 1–5')
        request_hash=hashlib.sha256(json.dumps({'task':task,'inputs':inputs,'model_config':model_config},sort_keys=True,allow_nan=False).encode()).hexdigest()
        calls=[];outputs=[];prediction_hashes=[]
        for index in range(repeats):
            start=time.monotonic()
            try:
                result=self.plugins[task].execute(task,inputs,model_config)
                digest=hashlib.sha256(json.dumps(result,sort_keys=True,allow_nan=False).encode()).hexdigest()
                # Runtime provenance can include fresh temporary input paths.
                # Keep its raw digest and compare the prediction fields separately.
                prediction={k:v for k,v in result.items() if k!='provenance'}
                prediction_hash=hashlib.sha256(json.dumps(prediction,sort_keys=True,allow_nan=False).encode()).hexdigest()
                prediction_hashes.append(prediction_hash)
                outputs.append(result);calls.append({'index':index,'status':'passed','elapsed_seconds':time.monotonic()-start,'output_sha256':digest,'prediction_sha256':prediction_hash})
            except Exception as error:
                calls.append({'index':index,'status':'failed','elapsed_seconds':time.monotonic()-start,'error_type':type(error).__name__,'error':str(error)})
                break
        passed=len(outputs)==repeats
        return {'version':'1.0','task':task,'harness':self.plugins[task].name,'request_sha256':request_hash,
                'completed':passed,'calls':calls,'result':outputs[-1] if outputs else None,
                'repeat_outputs_equal':len({x['output_sha256'] for x in calls if x['status']=='passed'})==1 if passed and repeats>1 else None,
                'repeat_predictions_equal':len(set(prediction_hashes))==1 if passed and repeats>1 else None,
                'repeat_results':outputs if repeats>1 else [],
                'validation_scope':'request contract, execution and repeated serialized outputs; scientific accuracy requires reference data'}


def _nmr_validate(task,x,config):
    if task.startswith('nmr.forward.') or task=='nmr.assignment':
        if not isinstance(x.get('smiles'),str) or not x['smiles'].strip():raise ValueError('Supply a SMILES structure')
        nucleus=task.rsplit('.',1)[-1] if task.startswith('nmr.forward.') else x.get('nucleus','13C')
        if task == 'nmr.assignment' and nucleus not in ('1H','13C'):
            raise ValueError('Atom assignment supports 1H and 13C')
        if task=='nmr.assignment':_finite_vector(x.get('peaks_ppm'),'peaks_ppm')
        if not config.get('root'):raise ValueError('Supply the selected model directory or model root')
    else:
        if not config.get('checkpoint'):raise ValueError('Supply a compatible NMR Transformer checkpoint')
        query=x.get('query')
        if not isinstance(query,dict):raise ValueError('Supply query with H/C NMR records')
        view=task.split('.')[2]
        for field in (['h_nmr'] if view=='h' else ['c_nmr'] if view=='c' else ['h_nmr','c_nmr']):
            if not query.get(field):raise ValueError('Required modality missing: '+field)
        if '.generation.' in task and not query.get('formula'):raise ValueError('Generation requires an explicitly supplied formula')
        if '.retrieval.' in task:
            if not isinstance(x.get('candidates'),list) or not x['candidates'] or any(not isinstance(s,str) or not s for s in x['candidates']):raise ValueError('Supply candidate SMILES')
            if task.endswith('.m2s'):raise ValueError('Use the benchmark API for molecule-to-spectrum retrieval')


def _nmr_execute(task,x,config):
    from .model import NMRNet,NMRTransformer
    settings={k:v for k,v in config.items() if k in ('python','device')}
    if task.startswith('nmr.forward.') or task=='nmr.assignment':
        nucleus=task.rsplit('.',1)[-1] if task.startswith('nmr.forward.') else x.get('nucleus','13C')
        from pathlib import Path
        from ._runtime import invoke
        root = Path(config['root']).expanduser().resolve()
        if task == 'nmr.assignment' and config.get('backend') == 'assigned':
            return invoke(dict(backend='assigned_sites', model_dir=str(root), nucleus=nucleus, smiles=x['smiles'],
                               solvent=x.get('solvent'), peaks=x['peaks_ppm'], tolerance=x.get('tolerance_ppm')),
                          python=config.get('python'))
        if task.startswith('nmr.forward.') and config.get('backend') not in ('nmrnet', 'nmrnetpp'):
            directory = root if (root / 'model.json').is_file() else root / nucleus
            if nucleus not in ('1H', '13C') or (directory / 'model.json').is_file():
                return invoke(dict(backend='released_shift', model_dir=str(directory), nucleus=nucleus,
                                   smiles=x['smiles'], solvent=x.get('solvent')), python=config.get('python'))
        if task == 'nmr.forward.13C':
            preset = config.get('backend')
            if preset == 'nmrnetpp' or (preset is None and (root / 'nmrnetpp/checkpoints').is_dir()):
                return invoke(dict(backend='carbon_folds', models_root=str(root), smiles=[x['smiles']]), python=config.get('python'))
        model=NMRNet.from_pretrained(config['root'],nucleus=nucleus,**settings)
        return model.assign(x['smiles'],x['peaks_ppm'],tolerance_ppm=x.get('tolerance_ppm')) if task=='nmr.assignment' else model.predict(x['smiles'])
    generation='.generation.' in task;query=dict(x['query']);view=task.split('.')[2]
    query['modality_mask']={'h':[1,0],'c':[0,1],'hc':[1,1]}[view]
    model=NMRTransformer.from_pretrained(config['checkpoint'],stage='generate' if generation else 'align',**settings)
    return model.predict(query,beam_size=x.get('beam_size',5)) if generation else model.retrieve(query,x['candidates'],top_k=x.get('top_k',10))


def _ms_validate(task,x,config):
    missing = [key for key in ('smiles','adduct','instrument') if not isinstance(x.get(key),str) or not x[key].strip()]
    energy=x.get('collision_energy')
    bad_energy = False
    try:
        value=float(energy)
        if isinstance(energy,bool) or not math.isfinite(value) or value<0:
            bad_energy = True
    except (TypeError,ValueError):
        bad_energy = True
    if bad_energy:
        missing.append('collision_energy (finite nonnegative float, e.g. 30)')
    if missing:
        raise ValueError('Supply ' + ', '.join(missing))
    for key in ('source','weights'):
        if not config.get(key):raise ValueError('Supply MS '+key)


def _ms_execute(task,x,config):
    from .model import MSPredictor
    return MSPredictor(model=task.rsplit('.',1)[-1],**config).predict(**x)


def _vibrational_validate(task,x,config):
    if not config.get('root'):raise ValueError('Supply the vibrational checkpoint root')
    allow=x.get('allow_missing_modalities',False)
    expected = {'ir','raman','nmr_h','nmr_c'} if task.endswith(('.hc','_hc')) else (
        {task.rsplit('.',1)[1]} if task.endswith(('.ir','.raman')) else {'ir','raman'})
    for key,size in [('ir',1024),('raman',1024),('nmr_h',None),('nmr_c',None)]:
        if key not in expected:
            if x.get(key) is not None: raise ValueError('Unexpected channel for '+task+': '+key)
            continue
        if x.get(key) is None and allow:continue
        _finite_vector(x.get(key),key,size)
    if '.retrieval' in task or '.reranking' in task:
        if not isinstance(x.get('candidates'),list) or len(x['candidates'])<2:raise ValueError('Supply at least two candidate structures')
        if 'estimate_missing_nmr' in x and type(x['estimate_missing_nmr']) is not bool:
            raise ValueError('estimate_missing_nmr must be true or false')
        if 'shortlist' in x and ('reranking' not in task or type(x['shortlist']) is not int or x['shortlist'] < x.get('top_k',10)):
            raise ValueError('A reranking shortlist must cover top_k')


def _vibrational_execute(task,x,config):
    from .model import GapModel,Vib2Mol
    values={k:x[k] for k in ('ir','raman','nmr_h','nmr_c') if x.get(k) is not None}
    allow=x.get('allow_missing_modalities',not task.endswith(('.hc','_hc')))
    if '.gap.' in task:return GapModel(**config).predict(values,allow_missing_modalities=allow)
    backend = config.get('backend', 'reference' if task in ('vibrational.retrieval.ir','vibrational.retrieval.raman') else 'vib2mol')
    if backend == 'reference' and ('.retrieval' in task or '.reranking' in task):
        from ._runtime import invoke
        if x.get('shortlist') not in (None,32):
            raise ValueError('Reference reranking uses a fixed shortlist of 32')
        if x.get('nmr_reference_id'):
            values['nmr_reference_id'] = x['nmr_reference_id']
        return invoke(dict(backend='vib_reference', inputs=values, candidates=x['candidates'],
                           root=str(config['root']), top_k=x.get('top_k',10),
                           rerank='reranking' in task, shortlist=x.get('shortlist') == 32),
                      python=config.get('python'))
    model=Vib2Mol(**{k:v for k,v in config.items() if k != "backend"})
    if '.retrieval' in task or '.reranking' in task:
        return model.retrieve(values,x['candidates'],top_k=x.get('top_k',10),rerank='reranking' in task,allow_missing_modalities=allow,
                              estimate_missing_nmr=x.get('estimate_missing_nmr',task in ('vibrational.retrieval','spectroscopy.reranking')),
                              shortlist=x.get('shortlist'))
    return model.predict(values,top_k=x.get('top_k',10),allow_missing_modalities=allow)


def _language_validate(task, x, config):
    from openmolspec_bench.spectral_language import validate
    validate(task, x, config)


def _language_execute(task, x, config):
    import os
    from ._runtime import invoke
    return invoke(dict(backend='spectral_language',task=task,inputs=x,checkpoint=config['checkpoint'],
                       adapter=config.get('adapter'),device=config.get('device','cuda')),python=os.getenv('OPENMOLSPEC_LM_PYTHON'))


def _solvent_validate(task, x, config):
    if x.get('nucleus') not in ('1H','13C'): raise ValueError('Supply nucleus 1H or 13C')
    _finite_vector([x.get('source_ppm')],'source_ppm')
    explicit = 'method' in x and x.get('method') is not None
    method = x.get('method') or ('reference' if (x['nucleus'] == '1H' and x.get('smiles') and config.get('library')) else 'ridge')
    if method not in ('ridge', 'reference'):
        raise ValueError('Choose ridge or reference')
    if explicit and method == 'reference' and not (x.get('smiles') and config.get('library')):
        raise ValueError('Reference transfer needs query SMILES and a configured paired-reference library')
    for k in ('source_solvent','target_solvent'):
        if not isinstance(x.get(k),str) or not x[k].strip(): raise ValueError('Supply '+k)


def _solvent_execute(task, x, config):
    import json
    from importlib.resources import files
    from openmolspec_bench.solvent_fit import predict
    explicit = 'method' in x and x.get('method') is not None
    method = x.get('method') or ('reference' if (x['nucleus'] == '1H' and x.get('smiles') and config.get('library')) else 'ridge')
    ref_err = None
    if method == 'reference':
        from pathlib import Path
        from openmolspec_bench.solvent_transfer import ReferenceTransfer
        try:
            library = ReferenceTransfer(json.loads(Path(config['library']).read_text()))
            return library.predict(x['smiles'], x['nucleus'], x['source_solvent'], x['target_solvent'], x['source_ppm'])
        except ValueError as err:
            if explicit:
                raise
            ref_err = str(err)
    model = json.loads(files('openmolspec').joinpath('assets','solvent_shift_fit.json').read_text())
    result = predict(model, x['nucleus'],x['source_solvent'],x['target_solvent'],x['source_ppm'])
    out = {**result, 'method': model['method']}
    if ref_err:
        out['fallback_note'] = f'Paired reference unavailable ({ref_err}); used fitted ridge transfer model.'
    return out


def _fragment_validate(task, x, config):
    for key in ('smiles','adduct','instrument'):
        if not isinstance(x.get(key),str) or not x[key].strip(): raise ValueError('Supply '+key)
    _finite_vector([x.get('collision_energy')],'collision_energy')
    _finite_vector(x.get('mz'),'mz')
    if x['collision_energy'] < 0 or min(x['mz']) <= 0: raise ValueError('Invalid collision energy or m/z')


def _fragment_execute(task, x, config):
    import os
    from ._runtime import invoke
    return invoke(dict(backend='mechfrag_annotation',inputs=x),python=os.getenv('OPENMOLSPEC_MS_PYTHON'))


def default_plugins():
    """Create the NMR, MS and vibrational model plugins.

    Returns
    -------
    list of HarnessPlugin
        The three plugin families and their task bindings.
    """
    from openmolspec_bench.catalog import TASKS
    nmr=tuple(t.id for t in TASKS if t.enabled and ((t.id.startswith('nmr.forward.') or t.id == 'nmr.assignment') or t.id.startswith('nmr.generation.') or t.id.startswith('nmr.retrieval.') and t.id.endswith('.s2m')))
    ms=tuple(t.id for t in TASKS if t.id.startswith('ms.forward.'))
    vib=tuple(t.id for t in TASKS if t.enabled and (t.id.startswith('vibrational.') and t.id!='vibrational.forward' or t.id.startswith('spectroscopy.reranking')))
    return [HarnessPlugin('NMR Spectra Harness',nmr,_nmr_validate,_nmr_execute),
            HarnessPlugin('MS Spectra Harness',ms,_ms_validate,_ms_execute),
            HarnessPlugin('Vibrational Spectra Harness',vib,_vibrational_validate,_vibrational_execute),
            HarnessPlugin('Spectral language models',('spectroscopy.qa','multispectral.spectrallm.generation'),_language_validate,_language_execute),
            HarnessPlugin('Solvent shift fit',('nmr.solvent_transfer',),_solvent_validate,_solvent_execute),
            HarnessPlugin('MechFrag-MS',('ms.annotation.mechfrag',),_fragment_validate,_fragment_execute)]


def main():
    """Run the ``spectra-harness`` command-line interface.

    Commands are ``catalog``, ``validate --request request.json`` and
    ``run --request request.json --output result.json``. Request files contain
    ``task``, ``inputs``, ``model_config`` and optional ``repeats``.
    """
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=('catalog','validate','run'))
    parser.add_argument('--request',type=Path);parser.add_argument('--output',type=Path)
    args=parser.parse_args();harness=SpectraHarness()
    if args.command=='catalog':result=harness.catalog()
    else:
        if not args.request:parser.error('--request is required')
        x=json.loads(args.request.read_text());method=harness.validate if args.command=='validate' else harness.run
        result=method(x['task'],x['inputs'],x['model_config'],**({'repeats':x.get('repeats',1)} if args.command=='run' else {}))
    text=json.dumps(result,ensure_ascii=False,indent=2)+'\n'
    if args.output:
        with args.output.open('x') as stream:stream.write(text)
    else:print(text)


if __name__=='__main__':main()
