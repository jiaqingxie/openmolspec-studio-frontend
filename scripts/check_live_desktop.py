import json, time, os
from pathlib import Path
from playwright.sync_api import sync_playwright
from online_api.live_precision import version

root = Path(".runtime/oms-precision-live")
fixture = json.loads(Path("results/precision_desktop_nmrgym.json").read_text())
site = "https://jiaqingxie.github.io/MindSpec.github.io/app/"
base = json.loads(Path("website/assets/service-config.json").read_text())["api_base"]
assert base == "https://recipients-ping-collections-winter.trycloudflare.com"
build = "Slbfr2ic0bxsMPqn1OqFB"
sent = []
errors = []
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path="/tmp/openmolspec-pw-browsers/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell",
        env={
            **os.environ,
            "LD_LIBRARY_PATH": "/tmp/oms-sucrose/debs/usr/lib/x86_64-linux-gnu",
        },
        proxy={"server": os.environ["HTTPS_PROXY"]},
        args=["--disable-dev-shm-usage", "--disable-http2", "--disable-quic"],
    )
    page = browser.new_page(
        viewport={"width": 1440, "height": 1320},
        is_mobile=False,
        has_touch=False,
        service_workers="block",
    )
    page.set_default_timeout(65000)
    page.on("pageerror", lambda e: errors.append(type(e).__name__))

    def monitor(r):
        if r.method == "POST" and r.url == base + "/api/runs":
            assert (
                r.post_data_json["prompt"] == fixture["prompt"]
                and r.post_data_json["model"] == "Sage-A1.5"
            )
            sent.append(r.post_data_json["request_id"])

    page.on("request", monitor)

    def fetch(path):
        return page.evaluate(
            """async u=>{const r=await fetch(u,{cache:'no-store',signal:AbortSignal.timeout(38000)});if(!r.ok)throw new Error('GET '+r.status);return await r.json()}""",
            base + "/api/" + path,
        )

    try:
        from urllib.parse import urlsplit

        page.on(
            "response",
            lambda resp: (
                print(
                    resp.status, urlsplit(resp.url).path.split("/")[-1][:48], flush=True
                )
                if "/runs/" not in resp.url and "/submissions/" not in resp.url
                else None
            ),
        )
        page.on(
            "requestfailed",
            lambda req: print(
                "failed",
                urlsplit(req.url).path.split("/")[-1][:48],
                req.failure,
                flush=True,
            ),
        )
        page.goto(site, wait_until="commit", timeout=90000)
        page.locator("textarea").first.wait_for(timeout=230000)
        assert page.evaluate("window.__NEXT_DATA__.buildId") == build
        page.locator("textarea").first.wait_for(timeout=95000)
        page.wait_for_function(
            "document.querySelector('.ms-model-name')?.innerText==='Sage-A1.5'",
            timeout=70000,
        )
        s = fetch("status")
        assert (
            s["connected"]
            and s["prediction_release"] == version()
            and s["task_count"] == 66
        )
        print("Public desktop loaded", build, version(), flush=True)
        page.locator("textarea").first.fill(fixture["prompt"])
        with page.expect_response(
            lambda r: r.url == base + "/api/runs" and r.request.method == "POST",
            timeout=80000,
        ) as response:
            page.locator("button.send-button").click()
        assert response.value.status == 202 and len(sent) == 1
        rid = response.value.json()["id"]
        card = page.locator(".ms-result-card").filter(has_text="NMRGym 未指认峰表").last
        card.wait_for(timeout=210000)
        page.locator("button.stop-button").wait_for(state="hidden", timeout=100000)
        run = fetch("runs/" + rid)
        result = run["result"]
        assert (
            run["status"] == "completed"
            and result["tasks"] == fixture["tasks"]
            and set(result["served_models"]) == {"Sage-A1.5"}
        )
        row = result["results"][0]
        assert (
            not row.get("prediction_fallback")
            and row["prediction_revision"] == fixture["revisions"][0]
        )
        assert row["nmrgym"]["checkpoint_sha256"] == fixture["checkpoint_sha256"]
        assert card.locator("tbody tr strong").all_text_contents() == fixture["ppm"]
        assert len(sent) == 1 and not errors and not result.get("provider_error")
        with page.expect_download() as pending:
            card.locator("button").click()
        downloaded = json.loads(pending.value.path().read_text())
        assert downloaded["prediction_ppm"] == row["nmrgym"]["prediction_ppm"]
        assert downloaded["checkpoint_sha256"] == fixture["checkpoint_sha256"]
        print("Displayed and downloaded all 7 shifts", flush=True)
        card.evaluate("n => n.scrollIntoView({block:'center',behavior:'instant'})")
        page.wait_for_timeout(500)
        page.screenshot(path="results/precision_public_desktop.png")
        page.reload(wait_until="commit", timeout=120000)
        card.wait_for(timeout=220000)
        assert card.locator("tbody tr strong").all_text_contents() == fixture["ppm"]
        assert len(sent) == 1 and not errors
        report = dict(
            site=site,
            release=version(),
            build=build,
            task_count=s["task_count"],
            provider=s["provider"],
            model=s["model"],
            prompt=fixture["prompt"],
            ppm=fixture["ppm"],
            requests=len(sent),
            reload=True,
            download=True,
            passed=True,
        )
        Path("results/precision_public_desktop.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
        print("Public browser PASS", flush=True)
    finally:
        browser.close()
