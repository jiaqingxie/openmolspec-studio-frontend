"""Exercise a built portal in Chromium with a local, deterministic API simulation."""
import argparse
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs
import uuid

from playwright.sync_api import expect, sync_playwright


def verify(site, chromium=None):
    site = site.resolve()
    if not (site / 'index.html').is_file():
        raise ValueError('Pass the output directory of build_project_site.py')
    if (site / 'app/index.html').exists():
        return verify_standalone(site, chromium)
    status = {'connected': True, 'tools': ['nmr.forward.13C', 'nmr.forward.1H'],
              'supports_request_id': True, 'agent_available': True}
    posts, errors = [], []
    runs = {}
    faults = {'lost': 0, 'missing_preview': False, 'wrong_run': False}
    config = {'api_base': 'https://first.invalid/'}
    post_hosts = []

    def handle(route):
        url = urlsplit(route.request.url)
        if url.hostname not in ('127.0.0.1', 'site.invalid', 'first.invalid', 'second.invalid'):
            return route.abort()
        if url.path == '/assets/service-config.json':
            if faults.get('no_config'):
                return route.fulfill(status=503, body='temporary configuration outage')
            return route.fulfill(json=config)
        cors = {'Access-Control-Allow-Origin':'*', 'Access-Control-Allow-Methods':'GET,POST,OPTIONS',
                'Access-Control-Allow-Headers':'Content-Type'}
        if route.request.method == 'OPTIONS':
            return route.fulfill(status=204, headers=cors)
        if url.path == '/api/status':
            if faults.get('expired') == url.hostname:
                return route.fulfill(status=503, headers=cors, body='offline')
            return route.fulfill(json=status, headers=cors)
        if url.path == '/api/runs' and route.request.method == 'POST':
            body = route.request.post_data_json
            posts.append(body)
            post_hosts.append(url.hostname)
            request_id = body.get('request_id') or str(uuid.uuid4())
            run_id = runs.setdefault(request_id, str(uuid.uuid4()))
            if faults['lost']:
                faults['lost'] -= 1
                return route.abort('failed')
            return route.fulfill(status=202, headers=cors, json={'id': run_id, 'status': 'queued'})
        if url.path.startswith('/api/runs/'):
            run_id = url.path.rsplit('/', 1)[1]
            wrong = faults['wrong_run']
            faults['wrong_run'] = False
            if run_id not in runs.values():
                return route.fulfill(status=404, json={'error': 'Unknown run'})
            return route.fulfill(headers=cors, json={'id': str(uuid.uuid4()) if wrong else run_id,
                'status': 'completed', 'events': [],
                'result': {'answer': 'WRONG RUN' if wrong else 'Verified response'}})
        if url.path == '/assets/dataset-preview.json' and faults['missing_preview']:
            return route.fulfill(status=503, body='unavailable')
        target = (site / unquote(url.path).lstrip('/')).resolve()
        if target.is_relative_to(site) and target.is_file():
            return route.fulfill(path=target)
        return route.fulfill(status=404, body='unavailable')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/*', handle)
        page.goto('http://127.0.0.1:8721/index.html?lang=en')
        page.wait_for_function('window.mindspecPortal?.connected')
        find = page.locator
        try:
            expect(find('[data-collection]')).to_have_count(9)
            expect(find('#dataset-filter')).to_be_enabled()
            find('#dataset-search').fill('¹³C')
            expect(find('.dataset-record')).not_to_have_count(0)
            assert all('13C' in s for s in find('.dataset-record small').all_text_contents())
            find('[data-nucleus="¹H"]').click()
            smiles = find('.sample-smiles').inner_text()
            find('.sample-actions button').first.click()
            expect(find('#tool-smiles')).to_have_value(smiles)
            expect(find('#tool-task')).to_have_value('nmr.forward.1H')
            expect(find('.ms-parse-pill')).to_contain_text(smiles)
            find('#tool-task').select_option('ms.forward.glacier')
            find('#ms-energy').fill('')
            find('#tool-workspace button[data-run]').first.click()
            expect(find('.tool-panel > .tool-error')).to_contain_text('collision energy')
            assert not posts

            find('#ms-cta-chat').click()
            expect(find('.ms-api-grid input[type=url]')).to_have_value('https://discovery-api.intern-ai.org.cn/v1')
            expect(find('.ms-api-grid input[type=text]')).to_have_value('Sage-A1.5')
            find('#ms-cases-summary').click()
            find('#harness-showcase .hs-footer .hs-primary').click()
            box = find('#ms-chat-input')
            send = find('#ms-chat-send')
            expect(box).to_be_visible()
            box.fill('Test question')
            box.evaluate("""node => node.dispatchEvent(new KeyboardEvent(
                'keydown', {key:'Enter', isComposing:true, bubbles:true}))""")
            expect(box).to_have_value('Test question')
            faults.update(lost=1, wrong_run=True)
            box.press('Enter')
            send.evaluate('node => node.click()')
            box.fill('Next question')
            expect(send).to_be_enabled(timeout=15000)
            expect(find('.ms-chat-feed')).to_contain_text('Verified response')
            expect(find('.ms-chat-feed')).not_to_contain_text('WRONG RUN')
            expect(box).to_have_value('Next question')
            assert len(posts) == 2 and len(runs) == 1 and posts[0] == posts[1]
            assert 'provider' not in posts[0]
            assert uuid.UUID(posts[0]['request_id']).version == 4

            faults['lost'] = 3
            send.click()
            expect(send).to_be_enabled(timeout=10000)
            expect(box).to_have_value('Next question')
            assert len(posts) == 5 and len(runs) == 2
            send.click()
            expect(send).to_be_enabled()
            assert len(posts) == 6 and len(runs) == 2
            assert posts[-1]['request_id'] == posts[-4]['request_id']
            status.pop('supports_request_id')
            page.evaluate('window.mindspecPortal.refreshStatus()')
            faults['lost'] = 3
            box.fill('Legacy backend')
            send.click()
            expect(send).to_be_enabled()
            assert len(posts) == 7 and 'request_id' not in posts[-1]
            assert faults['lost'] == 2

            faults['missing_preview'] = True
            status['connected'] = False
            page.goto('http://127.0.0.1:8721/index.html?lang=zh')
            expect(find('#tool-smiles')).to_be_visible()
            expect(find('#preview-count')).to_contain_text('预览数据加载失败')
            expect(find('[data-collection]').first).to_be_disabled()
            expect(find('#ms-studio-badge')).to_contain_text('正在连接')
            find('#language-switch').click()
            expect(find('#preview-count')).to_contain_text('Preview data could not be loaded')

            # Simulate the hosted origin, including configuration failures that
            # are invisible in local preview mode. No traffic leaves the browser.
            page.add_init_script('AbortSignal.timeout = undefined')
            faults.update(no_config=True, missing_preview=False, lost=0)
            status.update(connected=True, agent_available=True, supports_request_id=True)
            page.goto('https://site.invalid/index.html?lang=en')
            expect(find('#dataset-filter')).to_be_enabled()
            expect(find('#service-status')).to_have_attribute('data-state', 'error')
            find('#ms-cta-chat').click()
            box.fill('Question during outage')
            send.click()
            expect(send).to_be_enabled()
            expect(box).to_have_value('Question during outage')
            assert len(posts) == 7
            faults['no_config'] = False
            page.evaluate("window.dispatchEvent(new Event('online'))")
            page.wait_for_function('window.mindspecPortal.connected')
            expect(find('#service-status .status-dot')).to_have_count(1)
            assert page.evaluate('window.mindspecPortal.api') == 'https://first.invalid'
            send.click()
            expect(send).to_be_enabled()
            expect(find('.ms-chat-feed')).to_contain_text('Verified response')
            assert len(posts) == 8 and post_hosts[-1] == 'first.invalid'

            status['agent_available'] = False
            page.evaluate('window.mindspecPortal.refreshStatus()')
            expect(find('.ms-chat-badge')).to_contain_text('Agent offline')
            box.fill('Pending after reconnect')
            send.click()
            expect(send).to_be_enabled()
            expect(box).to_have_value('Pending after reconnect')
            assert len(posts) == 8

            status['agent_available'] = True
            page.evaluate('window.mindspecPortal.refreshStatus()')
            faults['lost'] = 3
            send.click()
            expect(send).to_be_enabled(timeout=10000)
            assert len(posts) == 11 and len({p['request_id'] for p in posts[-3:]}) == 1
            faults['expired'] = 'first.invalid'
            config['api_base'] = 'https://second.invalid'
            page.evaluate('window.mindspecPortal.refreshStatus()')
            assert page.evaluate('window.mindspecPortal.api') == config['api_base']
            send.click()
            expect(send).to_be_enabled()
            assert len(posts) == 11
            expect(box).to_have_value('Pending after reconnect')
            box.fill('New question on the current service')
            send.click()
            expect(send).to_be_enabled()
            assert len(posts) == 12 and post_hosts[-1] == 'second.invalid'
            expect(find('.ms-chat-feed .ms-msg-assistant').last).to_contain_text('Verified response')
            assert not errors, errors
        finally:
            page.unroute_all(behavior='ignoreErrors')
            browser.close()
    print('Portal browser checks passed')


def verify_standalone(site, chromium):
    """Check both languages, the data browser and handoff to the exported app."""
    base = 'https://site.invalid/MindSpec.github.io/'
    errors = []

    def serve(route):
        url = urlsplit(route.request.url)
        if url.path.endswith('/api/status'):
            return route.fulfill(json={'connected': True, 'tools': ['nmr.forward.1H'],
                                       'agent_available': True}, headers={'Access-Control-Allow-Origin': '*'})
        if not route.request.url.startswith(base):
            return route.abort()
        target = (site / unquote(url.path).removeprefix('/MindSpec.github.io/')).resolve()
        if target.is_dir():
            target = target / 'index.html'
        if target.is_relative_to(site) and target.is_file():
            return route.fulfill(path=target)
        errors.append(url.path)
        return route.fulfill(status=404, body='unavailable')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={'width': 1440, 'height': 900})
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.route('**/*', serve)
        try:
            page.goto(base+'?lang=en')
            find = page.locator
            expect(find('#ms-nav-cap')).to_have_text('Capabilities')
            expect(find('[data-collection]')).to_have_count(9)
            for _ in range(2):
                expect(find('#rsi, #benchmarks, #ms-cta-paper, a[href*="rsi.html"]')).to_have_count(0)
                find('#language-switch').click()
            expect(find('#dataset-filter')).to_be_enabled()
            find('[data-nucleus="¹H"]').click()
            smiles = find('.sample-smiles').inner_text()
            find('.sample-actions button').first.click()
            page.wait_for_url('**/app/?prompt=*')
            assert smiles in parse_qs(urlsplit(page.url).query)['prompt'][0]
            expect(find('body')).to_contain_text('MindSpec')
            for path in ['app/integrations/mcp/', 'docs/index.html', 'docs/zh/index.html']:
                page.goto(base+path)
                expect(find('body')).to_contain_text('MindSpec')
            assert not errors, errors
        finally:
            browser.close()
    print('Standalone MindSpec portal checks passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('site', type=Path)
    parser.add_argument('--chromium', help='Optional system Chromium executable')
    args = parser.parse_args()
    verify(args.site, args.chromium)
