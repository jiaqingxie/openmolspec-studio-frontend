"""Click the deployed HSQC preset, submit it once and verify its actual API events."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from scripts.check_2d_routes import ROOT, PRESET, HSQC, MODEL, live, validate


def main():
    site = "https://jiaqingxie.github.io/MindSpec.github.io/app/"
    base = json.loads((ROOT / "website/assets/service-config.json").read_text())[
        "api_base"
    ]
    assert urlsplit(base).scheme == "https" and urlsplit(base).hostname.endswith(
        ".trycloudflare.com"
    )
    sent = []
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM_BIN"),
            proxy=(
                {"server": os.environ["HTTPS_PROXY"]}
                if os.getenv("HTTPS_PROXY")
                else None
            ),
            args=["--disable-dev-shm-usage", "--disable-http2", "--disable-quic"],
        )
        page = browser.new_page(
            viewport={"width": 1440, "height": 1320}, service_workers="block"
        )
        page.on("pageerror", lambda e: errors.append(type(e).__name__))

        def track(req):
            if req.method == "POST" and req.url == base + "/api/runs":
                sent.append(req.post_data_json)

        page.on("request", track)
        page.on(
            "requestfailed",
            lambda req: (
                print(
                    "network",
                    urlsplit(req.url).path.split("/")[-1][:25],
                    req.failure,
                    flush=True,
                )
                if req.url.startswith(site)
                else None
            ),
        )
        page.on(
            "response",
            lambda resp: (
                print(
                    resp.status, urlsplit(resp.url).path.split("/")[-1][:38], flush=True
                )
                if resp.url.startswith(site)
                else None
            ),
        )
        # For slow networks an optional verified copy can supply the exact static build.
        # The configuration, agent, events and predictions still use the public service.
        static = os.getenv("MINDSPEC_STATIC_ROOT")
        if static:
            root = Path(static).resolve()

            def assets(route):
                path = (
                    root
                    / (
                        urlsplit(route.request.url).path.split("/app/", 1)[1]
                        or "index.html"
                    )
                ).resolve()
                if path.is_relative_to(root) and path.is_file():
                    return route.fulfill(path=path)
                return route.continue_()

            page.route(site + "**", assets)

        def fetch(path):
            return page.evaluate(
                """async u => {
                const r=await fetch(u,{cache:'no-store',signal:AbortSignal.timeout(50000)});
                if(!r.ok) throw Error('HTTP '+r.status);
                return r.json();
            }""",
                base + "/api/" + path,
            )

        try:
            page.goto(site, wait_until="commit", timeout=92000)
            button = page.locator(".composer-presets button").nth(1)
            button.wait_for(timeout=225000)
            assert button.inner_text().strip() == "预测 2D HSQC 交叉峰"
            page.wait_for_function(
                "document.querySelector('.ms-model-name')?.innerText==='Sage-A1.5'",
                timeout=70000,
            )
            status = fetch("status")
            assert (
                status["prediction_release"] == live.version() and status["connected"]
            )
            print("live page ready", live.version(), flush=True)
            button.click()
            assert page.locator("textarea").first.input_value().strip() == PRESET
            with page.expect_response(
                lambda r: r.url == base + "/api/runs" and r.request.method == "POST",
                timeout=70000,
            ) as response:
                page.locator("button.send-button").click()
            assert response.value.status == 202 and len(sent) == 1
            assert sent[0]["prompt"] == PRESET and sent[0]["model"] == MODEL
            rid = response.value.json()["id"]
            card = page.locator(".ms-result-card").filter(has_text="2D HSQC 交叉峰预测")
            card.first.wait_for(timeout=240000)
            page.locator("button.stop-button").wait_for(state="hidden", timeout=90000)
            job = fetch("runs/" + rid)
            report = validate("preset", PRESET, [HSQC], job)
            assert card.count() == 1 and page.locator(".ms-result-card").count() == 1
            assert len(sent) == 1 and not errors
            with page.expect_download() as download:
                card.locator("button").click()
            data = json.loads(download.value.path().read_text())
            assert data["hsqc_predicted"] == report["predictions"]
            assert len(card.locator("tbody tr").all()) == 3
            report.update(
                release=live.version(),
                passed=True,
                download=True,
                submissions=len(sent),
                build=page.evaluate("window.__NEXT_DATA__.buildId"),
                preset=2,
                static_source="local build" if static else "GitHub Pages",
            )
            page.screenshot(path=str(ROOT / "results/route_2d_desktop.png"))
            (ROOT / "results/route_2d_desktop.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            )
            print("PASS", report["tasks"], len(report["predictions"]), flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
