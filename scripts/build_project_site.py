"""Package the MindSpec portal, exported workspace and verified bilingual manual."""
import argparse
import hashlib
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/"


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
    required = {'studio', 'spectrum-hub', 'mass-pane', 'capabilities', 'explore-lab', 'measured-records',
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
        else:
            target = output / path
            if path.endswith('/'):
                target = target / 'index.html'
            if not target.is_file():
                missing.add(path)
    if missing:
        raise ValueError('Missing portal targets: '+', '.join(sorted(missing)))


def redact_document_paths(directory):
    """Keep archived examples portable without publishing account directories."""
    for path in directory.rglob("*"):
        if path.suffix not in {".json", ".txt", ".html", ".ipynb"}:
            continue
        data = path.read_bytes()
        clean = re.sub(rb"/mnt/shared-storage(?:-user)?/[-A-Za-z0-9_.]+/", b"<workspace>/", data)
        if data != clean:
            path.write_bytes(clean.replace(b"<workspace>/", b"WORKSPACE/"))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--manual',type=Path,required=True,help='Verified bilingual Sphinx HTML directory to include at docs/')
    parser.add_argument('--app', type=Path, default=ROOT.parent/'mindspec-web/web/out',
                        help='Next.js static export of the workspace')
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError('Use an empty output directory so retired files cannot be published again')
    app = args.app.resolve()
    if not (app/'index.html').is_file() or not (app/'integrations/mcp/index.html').is_file():
        raise ValueError('Build the workspace with NEXT_STATIC_EXPORT=1 first')
    manual=args.manual.resolve()
    manifest=json.loads((manual/'build-manifest.json').read_text())
    if not manifest.get('completed') or not manifest.get('internal_links_verified'):
        raise ValueError('Build and verify the bilingual manual before packaging the project site')
    for name in ('rsi.html', 'zh/rsi.html', 'assets/rsi-architecture.jpg'):
        if (manual/name).exists():
            raise ValueError(f'Rebuild the manual without the unpublished file {name}')
    output.mkdir(parents=True, exist_ok=True)
    shutil.copytree(app, output/'app')
    shutil.copytree(manual,output/'docs',dirs_exist_ok=True)
    redact_document_paths(output/'docs')
    assets=ROOT/'documentation/assets'
    public_assets=ROOT/'website/assets'
    preview=json.loads((public_assets/'dataset-preview.json').read_text())
    for sample in preview['samples']:
        if not (ROOT/'website'/sample['structure_svg']).is_file():raise ValueError('Missing molecular structure asset')
    shutil.copytree(assets/'brand',output/'assets/brand',dirs_exist_ok=True)
    shutil.copyfile(app/'molspec-mark.svg', output/'assets/brand/molspec-mark.svg')
    # The landing page only ships assets used by the public interface.
    (output/'assets/specimen').mkdir()
    for name in ('artemisinin.json', 'artemisinin-ms.json', 'spectra.json'):
        shutil.copyfile(public_assets/'specimen'/name, output/'assets/specimen'/name)
    for name in ('type', 'molecules'):
        shutil.copytree(public_assets/name, output/'assets'/name)
    for name in ('dataset-preview.json', 'explore-comparisons.json', 'service-config.json'):
        shutil.copyfile(public_assets/name, output/'assets'/name)
    text = (ROOT/'website/portal.html').read_text()
    for name in ('site.js', 'portal.css', 'portal.js', 'nmr-lines.js', 'hsqc-figure.js', 'atlas.css', 'language.js',
                 'explore-lab.js', 'explore-lab.css', 'mindspec-v2.css', 'studio-shell.js', 'mass-lab.js', 'spectrum-hub.js', 'spectrum-hub.css', 'ms-api.py'):
        asset = ROOT/'website'/name
        shutil.copyfile(asset,output/name)
        version = hashlib.sha256(asset.read_bytes()).hexdigest()[:12]
        text = text.replace(f'"{name}"', f'"{name}?v={version}"')
    summary=json.loads((assets/'cleaned-data-summary.json').read_text())
    cleaned=summary['nmr']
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
    if '__' in text:raise ValueError('Unfilled site template marker')
    validate_portal(text, output, manual)
    (output/'index.html').write_text(text)
    (output/'.nojekyll').write_text('')
    shutil.copyfile(ROOT/'website/README.md',output/'README.md')
    report = {
        'completed': True,
        'manual_html_pages': manifest['html_pages'],
        'manual_languages': manifest['languages'],
        'dataset_preview_records': len(preview['samples']),
        'dataset_preview_views': len(preview['datasets']),
        'navigation': ['Web App', 'Spectroscopy lab', 'Capabilities', 'Explore', 'Documentation', 'GitHub'],
        'interface_languages': ['en', 'zh-Hans'],
        'online_inference_requires_api': True,
        'target': 'https://jiaqingxie.github.io/MindSpec.github.io/',
    }
    (output/'build-report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
