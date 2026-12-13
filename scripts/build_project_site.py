"""Build the GitHub Pages project portal from real documentation evidence.

No server or frontend build dependency is required. Relative asset paths support
the requested /MindSpec.github.io/ project URL and local preview prefixes.
"""
import argparse
import hashlib
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import unquote, urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from openmolspec_bench.catalog import TASKS
from documentation_content import group
from manual_profiles import profile
from manual_citations import REFERENCES

DOCS='docs/'
DATA_FIGURES=[
    ('data-cleaned-nmr','Cleaned H/C NMR molecular distributions'),
    ('data-cleaned-nmr-shifts','Experimental proton and carbon chemical shifts'),
    ('data-cleaned-experimental','Cleaned experimental spectra by nucleus and modality'),
    ('data-cleaned-ms','Experimental mass spectra and molecular distributions'),
    ('data-cleaned-vibrational','Experimental IR and Raman peak distributions'),
]


class PortalLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == 'id' and value:
                if value in self.ids:
                    raise ValueError(f'Duplicate portal ID: {value}')
                self.ids.add(value)
            elif key in ('href', 'src', 'data-guide') and value:
                self.links.add(value)


def validate_portal(text, output, manual):
    """Check the packaged UI and both languages before writing the entry page."""
    parsed = PortalLinks()
    parsed.feed(text)
    required = {'tool-workspace', 'agent-demo', 'explore-lab', 'measured-records',
                'dataset-filter', 'dataset-search', 'dataset-records', 'dataset-detail', 'preview-count'}
    missing = required - parsed.ids
    for link in parsed.links:
        url = urlsplit(link)
        if url.scheme or url.netloc:
            continue
        path = unquote(url.path)
        if not path:
            if url.fragment and unquote(url.fragment) not in parsed.ids:
                missing.add(link)
        elif path.startswith(DOCS):
            # Check the supplied manual, even if an earlier build left files in output.
            relative = path[len(DOCS):]
            for name in ([relative] if relative.startswith('zh/') else [relative, 'zh/'+relative]):
                if not (manual/name).is_file():
                    missing.add(DOCS+name)
        elif not (output/path).is_file():
            missing.add(path)
    if missing:
        raise ValueError('Missing portal targets: '+', '.join(sorted(missing)))


def contract(task):
    name=task.id
    if name.startswith('nmr.forward.'):return 'Molecular structure; nucleus','Atom-indexed shifts (ppm)'
    if name=='nmr.hsqc.transpeaknet':return 'Known structure and solvent','Carbon-indexed HSQC cross-peaks (ppm)'
    if name=='nmr.assignment':return 'Known structure; observed H/C peaks','Candidate peak-to-atom assignments'
    if name=='nmr.solvent_transfer':return 'Structure; source shifts; solvent pair','Target shifts and reference provenance'
    if name.startswith('nmr.retrieval.'):
        return ('Molecular structure; candidate spectra','Ranked spectra') if name.endswith('.m2s') else ('NMR peaks; candidate structures','Ranked molecular structures')
    if name.startswith('nmr.generation.'):return 'NMR peaks; supplied molecular formula','SMILES candidates'
    if name.startswith('ms.forward.'):return 'Structure; adduct; collision energy; instrument','MS/MS m/z–intensity peaks'
    if name=='spectroscopy.qa':return 'Spectrum text and a question','Model answer'
    if name=='multispectral.spectrallm.generation':return 'Multispectral text prompt','SMILES candidates'
    if name.startswith('ms.annotation.'):return 'Structure; MS/MS peaks; precursor conditions','Candidate fragment annotations'
    if name=='vibrational.forward':return 'Elements and 3D Cartesian coordinates','IR and Raman spectra'
    modalities=', '.join(task.modalities)
    if name.startswith('spectroscopy.reranking'):return modalities+'; candidate structures','Reranked molecular structures'
    if '.gap.' in name:return modalities,'HOMO–LUMO gap (eV)'
    if '.generation' in name:return modalities,'SMILES candidates'
    return modalities+'; candidate structures','Ranked molecular structures'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--manual',type=Path,required=True,help='Verified bilingual Sphinx HTML directory to include at docs/')
    args=parser.parse_args();output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
    manual=args.manual.resolve()
    manifest=json.loads((manual/'build-manifest.json').read_text())
    if not manifest.get('completed') or not manifest.get('internal_links_verified'):
        raise ValueError('Build and verify the bilingual manual before packaging the project site')
    shutil.copytree(manual,output/'docs',dirs_exist_ok=True)
    assets=ROOT/'documentation/assets';gallery=assets/'gallery'
    public_assets=ROOT/'website/assets'
    preview=json.loads((public_assets/'dataset-preview.json').read_text())
    recording=json.loads((public_assets/'harness/quercetin-agent.json').read_text())
    verification=json.loads((public_assets/'online-verification.json').read_text())
    if recording.get('status')!='completed' or not any(e['type']=='tool_end' and e['data']['name']=='spectra_predict' for e in recording['events']):
        raise ValueError('The agent demonstration must contain a completed real prediction')
    if not verification.get('completed'):raise ValueError('Verify every exposed online model workflow')
    for sample in preview['samples']:
        if not (ROOT/'website'/sample['structure_svg']).is_file():raise ValueError('Missing molecular structure asset')
    for name in ['01-plan.png','02-tools.png','03-result.png']:
        if not (public_assets/'agent-demo'/name).is_file():raise ValueError('Missing recorded demonstration screenshot')
    extra={f'{slug}-example-{number}' for slug in ['nmr-generation-hc','ms-forward-glacier','ms-forward-iceberg'] for number in [2,3]}
    allowed={task.id.replace('.','-') for task in TASKS if task.enabled}|{slug for slug,_ in DATA_FIGURES}|extra
    shutil.copytree(assets/'brand',output/'assets/brand',dirs_exist_ok=True)
    (output/'assets/gallery').mkdir(parents=True,exist_ok=True)
    for path in (output/'assets/gallery').iterdir():
        if path.is_file() and path.stem not in allowed:path.unlink()
    for path in gallery.iterdir():
        if path.stem in allowed and path.suffix in ['.png','.svg','.pdf']:shutil.copyfile(path,output/'assets/gallery'/path.name)
    text=(ROOT/'website/portal.html').read_text()
    for name in ['site.css','site.js','portal.css','portal.js','launch.css','molecule-playground.js','hsqc-figure.js','atlas.css','language.js',
                 'explore-lab.js','explore-lab.css','harness-showcase.js','harness-showcase.css','mindspec-ui.css','mindspec-v2.css','agent-chat.js','rsi-demo.js','studio-shell.js','flow-diagrams.js']:
        asset = ROOT/'website'/name
        shutil.copyfile(asset,output/name)
        version = hashlib.sha256(asset.read_bytes()).hexdigest()[:12]
        text = text.replace(f'"{name}"', f'"{name}?v={version}"')
    shutil.copytree(ROOT/'website/assets',output/'assets',dirs_exist_ok=True)
    carbon_report = json.loads((ROOT/'results/forward_carbon_folds.json').read_text())
    carbon = next(row for row in carbon_report['fresh_replay']['examples']
                  if row['nucleus'] == '13C' and row['smiles'] == 'CCO')
    text = text.replace('__ETHANOL_CARBON_SHIFTS__', json.dumps(carbon['prediction_ppm']))
    tasks=[task for task in TASKS if task.enabled]
    proof=json.loads((ROOT/'results/doc_notebook_execution.json').read_text())
    summary=json.loads((assets/'cleaned-data-summary.json').read_text())
    cleaned=summary['nmr']
    metrics=[(f'{(cleaned["counts"]["h_spectra"]+cleaned["counts"]["c_spectra"])/1e6:.2f}M', 'Experimental H/C spectra'),
             (f'{cleaned["molecular_identities"]/1e6:.2f}M', 'Unique H/C molecules'),
             (str(len(tasks)), 'Documented tasks'),
             (str(proof['executed_notebooks']), 'Executed tutorials')]
    text=text.replace('__LAUNCH_METRICS__', ''.join(f'<div><dt>{label}</dt><dd>{value}</dd></div>' for value,label in metrics))
    views = summary['experimental']['views']
    dashboards = [
        ('H/C NMR', [('¹H', 'opendatalab_nmr', cleaned['counts']['h_spectra']),
                     ('¹³C', 'opendatalab_nmr', cleaned['counts']['c_spectra'])]),
        ('Other NMR nuclei', [(label, 'opendatalab_'+key.lower(), views[key]['spectra'])
                              for key, label in [('19F','¹⁹F'), ('31P','³¹P'), ('11B','¹¹B'), ('29Si','²⁹Si')]]),
        ('IR, Raman & MS', [(key, 'opendatalab_'+key.lower(), views[key]['spectra'])
                            for key in ('IR','Raman','MS')])]
    sections = []
    for title, channels in dashboards:
        items = ''.join(f'<li><button type="button" data-collection="{dataset}" data-nucleus="{label}">'
                        f'<span>{label}</span><strong>{number:,}</strong></button></li>'
                        for label, dataset, number in channels)
        sections.append(f'<section><h4>{escape(title)}</h4><ul>{items}</ul></section>')
    text = text.replace('__COVERAGE__', ''.join(sections))
    def result_file(name):
        return json.loads((ROOT/'results'/name).read_text())
    assignment = result_file('assignment_all_heldout_sites.json')['nuclei']
    gap = result_file('gap_four_channel_1024.json')['results'][0]['metrics']
    qa = result_file('specmol_qa32.json')['metrics']
    multi = result_file('vib_library4096_four.json')
    ranking = multi['shortlist_itm_rank']
    records = [
        ('¹H peak-to-atom accuracy', f"{assignment['1H']['accuracy']:.1%}", f"{assignment['1H']['peaks']:,} labeled peaks", 'nmr'),
        ('¹³C peak-to-atom accuracy', f"{assignment['13C']['accuracy']:.1%}", f"{assignment['13C']['peaks']:,} labeled peaks", 'nmr'),
        ('Four-channel energy gap', f"{gap['mae_ev']:.3f} eV", f"MAE · {gap['examples']:,} computed molecules", 'vibrational'),
        ('Four-spectrum retrieval', f"{ranking['top1_hits']} / {ranking['queries']}", f"Top 1 · {len(multi['pool']):,} candidates · top-{multi['shortlist']} reranked", 'vibrational'),
        ('SpecMol question answering', f"{qa['exact_rate']:.1%}", f"Exact answers · {qa['examples']} held-out questions", 'multimodal')]
    cards = []
    for label, value, cohort, family in records:
        cards.append(f'<a href="docs/benchmarks/{family}.html"><span>{label}</span><strong>{value}</strong><small>{cohort}</small></a>')
    text = text.replace('__BENCHMARKS__', ''.join(cards))
    if not cleaned['completed']:
        raise ValueError('The project site requires the completed cleaned NMR collection')
    text=text.replace('__INTRO_COUNTS__',f'The cleaned H/C NMR collection contains {cleaned["molecular_identities"]:,} molecular identities. Explore {len(tasks)} tasks and {proof["executed_notebooks"]} tutorials covering prediction, structure elucidation, training and spectroscopy.')
    counts=json.loads((assets/'dataset-counts.json').read_text())['datasets']
    def totals(name):return counts[name]['spectra'],counts[name]['molecules']
    rows=[('OpenDataLab · cleaned H/C NMR','Experimental · MindSpec collection','Proton and carbon chemical shifts, molecular structures, formulas and experimental conditions; predefined train/validation/test files.',cleaned['counts']['h_spectra']+cleaned['counts']['c_spectra'],cleaned['molecular_identities'],DOCS+'data/nmr.html'),
          ('NMRexp v2 · H/C view','Experimental · external','Literature-derived proton and carbon spectra paired with valid molecular structures.',*totals('nmrexp_hc'),'https://zenodo.org/records/17296666'),
          ('TransPeakNet · HSQC test set','Experimental · external','Expert-annotated 2D C–H cross-peaks. The authors provide training and validation spectra upon request.',479,478,'https://github.com/siriusxiao62/2dNMR/blob/2e93db82a9d627ac01109474e9b6e594065e3d56/data_annotation/HSQC_Annotation_TestData.zip'),
          ('MindSpec · computed test view','Computed · MindSpec benchmark','IR/Raman spectra for 20,390 calculation records, with H/C shifts, structures and electronic properties.',*totals('openspec_test'),DOCS+'data/vibrational.html'),
          ('MassSpecGym v1.5 · prediction view','Experimental · external','Tandem mass spectra paired with molecular structures and acquisition conditions for forward prediction.',*totals('massspecgym_1_5'),'https://huggingface.co/datasets/roman-bushuiev/MassSpecGym'),
          ('MassBank · MS2 view','Experimental · external','Numerical tandem mass spectra with parseable molecular structures and repository acquisition metadata.',*totals('massbank_ms2'),'https://github.com/MassBank/MassBank-data'),
          ('QMe14S · paired IR/Raman view','Computed · external','184,252 finite, nonconstant infrared/Raman pairs across 14 elements; each channel counts as one spectrum.',*totals('qme14s_paired'),'https://arxiv.org/abs/2501.18876')]
    if 'experimental' in summary:
        report=summary['experimental']
        if report.get('completed'):
            descriptions={'IR':'Measured infrared peak positions in cm⁻¹, paired with standardized molecular structures.',
                'Raman':'Measured Raman peak positions in cm⁻¹ and source experimental metadata.',
                'MS':'Measured m/z–intensity peak lists paired with standardized molecular structures.',
                '11B':'Boron chemical shifts in ppm with boron-containing molecular structures.',
                '19F':'Fluorine chemical shifts in ppm with fluorine-containing molecular structures.',
                '29Si':'Silicon chemical shifts in ppm with silicon-containing molecular structures.',
                '31P':'Phosphorus chemical shifts in ppm with phosphorus-containing molecular structures.'}
            for modality,counts in report.get('views',{}).items():
                count=counts['spectra']
                if count: rows.insert(1,(f'OpenDataLab · {modality}','Experimental · MindSpec collection',descriptions[modality],count,counts['molecules'],DOCS+'data/index.html'))
    text=text.replace('__DATA_ROWS__',''.join(f'<tr><td><a href="{url}">{escape(name)}</a></td><td>{escape(domain)}</td><td>{escape(description)}</td><td>{spectra:,}</td><td>{molecules:,}</td></tr>' for name,domain,description,spectra,molecules,url in rows))
    text=text.replace('__REFERENCES__',''.join(f'<li>{escape(reference)} <a href="{url}">Source ↗</a></li>' for reference,url in REFERENCES.values()))
    example_rows=[]
    for slug,title,description in [
        ('nmr-generation-hc','Structure elucidation from NMR','The top-ranked structure matches the reference molecule in this H/C NMR example.'),
        ('ms-forward-glacier','Predicting tandem mass spectra','GLACIER predictions compared with 14 measured peaks: cosine similarity 0.869; entropy similarity 0.796.'),
        ('vibrational-forward','IR and Raman from a molecular geometry','Use the openSpec model to predict IR and Raman spectra from atomic coordinates.'),
        ('vibrational-gap-ir_raman_hc','Predicting the HOMO–LUMO gap','Combine IR, Raman and NMR spectra to predict the energy gap in eV.')]:
        guide=DOCS+'tasks/'+slug+'.html'
        example_rows.append(f'<figure><h3><a href="{guide}">{title}</a></h3><a href="assets/gallery/{slug}.png" data-figure data-guide="{guide}"><img src="assets/gallery/{slug}.png" alt="{title}" loading="lazy"></a><figcaption>{description}</figcaption></figure>')
    text=text.replace('__EXAMPLES__',''.join(example_rows))
    shutil.copytree(assets/'viewer',output/'assets/viewer',dirs_exist_ok=True)
    figures=[]
    for slug,label in DATA_FIGURES:
        if (gallery/(slug+'.png')).exists():figures.append(f'<figure><a href="assets/gallery/{slug}.png" data-figure data-guide="{DOCS}data/index.html"><img src="assets/gallery/{slug}.png" alt="{label}" loading="lazy"></a><figcaption>{label}</figcaption></figure>')
    text=text.replace('__DATA_FIGURES__',''.join(figures))
    task_rows=[];task_names={};task_families={}
    titles_zh = {}
    for task in tasks:
        slug=task.id.replace('.','-');title=profile(task)[0];family=group(task);inputs,outputs=contract(task)
        titles_zh[title] = profile(task,en=False)[0]
        task_names[slug]=title;task_families[slug]=family
        purpose=profile(task)[1]
        titles_zh[purpose]=profile(task,en=False)[1]
        task_rows.append(f'<tr data-family="{family}"><td><a href="{DOCS}tasks/{slug}.html">{escape(title)}</a><small>{escape(purpose)}</small></td><td>{escape(inputs)}</td><td>{escape(outputs)}</td></tr>')
    text=text.replace('__TASK_ROWS__',''.join(task_rows))
    examples = assets/'examples'
    generation = json.loads((examples/'nmr-generation-hc.json').read_text())['examples'][0]
    retrieval = json.loads((examples/'nmr-retrieval-hc-s2m.json').read_text())['examples'][0]
    nmr_samples = {'generate': {'query': generation['input']},
                   'retrieve': {'query': retrieval['input'], 'candidates': [row['smiles'] for row in retrieval['output']]}}
    (output/'assets/nmr-workspace-examples.json').write_text(json.dumps(nmr_samples, ensure_ascii=False)+'\n')
    tutorials=[('SDK inference','sdk-inference','Call NMRNet on a real molecular input and compare measured peaks.'),('Training workflow','sdk-training-preflight','Prepare train/validation data and inspect an explicit training plan.'),('NMR Fourier transform','theory-nmr-fourier','Simulate an FID and recover its frequencies.'),('NMR inversion','theory-nmr-inversion','Recover a relaxation distribution from simulated noisy signals.'),('IR / Raman broadening','theory-vibrational-broadening','Connect normal-mode activities to continuous spectra.'),('MS isotope envelopes','theory-ms-isotopes','Explore isotope probabilities and resolving power.')]
    text=text.replace('__TUTORIALS__',''.join(f'<a class="tutorial-card" href="{DOCS}notebooks/{slug}.html"><h3>{title}</h3><p>{desc}</p><span>Open executed tutorial →</span></a>' for title,slug,desc in tutorials))
    cards=[]
    for path in sorted(gallery.glob('*.png')):
        if path.stem not in allowed:continue
        slug=path.stem;base=re.sub(r'-example-[23]$','',slug);family=task_families.get(base,'data')
        title=task_names.get(base,dict(DATA_FIGURES).get(slug,slug.replace('-',' ').replace('_',' ').capitalize()))
        if base!=slug:title+=' · Example '+slug.rsplit('-',1)[1]
        guide=DOCS+('tasks/'+base+'.html' if base in task_names else 'data/index.html')
        cards.append(f'<article class="gallery-card" data-family="{family}"><a href="assets/gallery/{slug}.png" data-figure data-guide="{guide}"><img src="assets/gallery/{slug}.png" alt="{escape(title)} — actual recorded results" loading="lazy"></a><div class="gallery-caption"><h3>{escape(title)}</h3><a href="{guide}">Inputs, outputs and source →</a><a class="download" href="assets/gallery/{slug}.svg">SVG ↗</a></div></article>')
    text=text.replace('__GALLERY__',''.join(cards)).replace('__FIGURE_COUNT__',str(len(cards)))
    if '__' in text:raise ValueError('Unfilled site template marker')
    text = text.replace('</head>', '<script type="application/json" id="task-titles-zh">'+json.dumps(titles_zh,ensure_ascii=False).replace('<','\\u003c')+'</script>\n</head>')
    validate_portal(text, output, manual)
    (output/'index.html').write_text(text)
    (output/'.nojekyll').write_text('')
    shutil.copyfile(ROOT/'website/README.md',output/'README.md')
    report={'completed':True,'active_tasks':len(tasks),'scientific_figures':len(cards),'executed_tutorials':proof['executed_notebooks'],
        'cleaned_nmr_molecular_identities':cleaned['molecular_identities'],'interactive_molecular_isomers':2,
        'manual_html_pages':manifest['html_pages'],'manual_languages':manifest['languages'],
        'dataset_preview_records':len(preview['samples']),'dataset_preview_views':len(preview['datasets']),
        'verified_online_workflows':len(verification['tasks']),'agent_demo':'recorded real API and MCP execution',
        'navigation':['Workspace','Explore','Agent Harness','Benchmarks','Documentation','GitHub'], 'interface_languages':['en','zh-Hans'],
        'cdn_dependencies':False,'online_inference_requires_api':True,
        'target':'https://jiaqingxie.github.io/MindSpec.github.io/'}
    (output/'build-report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
