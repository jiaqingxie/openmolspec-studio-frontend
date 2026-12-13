"""Desktop end-to-end smoke test. Serve the built frontend from disk and isolate all API requests."""

import argparse
import asyncio
import json
import os
import subprocess
import time
import urllib.error
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from scripts.check_precision_agent import BASE, FOLDER, PROVIDER, URL, call


async def desktop(args, status):
    root = args.static.resolve()
    assert (root / "index.html").is_file()
    origin = "https://jiaqingxie.github.io/MindSpec.github.io/app/"
    endpoint = "https://api.invalid"
    headers = {
        "access-control-allow-origin": "*",
        "access-control-allow-headers": "content-type",
        "access-control-allow-methods": "GET, POST, OPTIONS",
    }
    errors, posts = [], []

    async def route_handler(route):
        req = route.request
        url = urlsplit(req.url)
        if url.path.endswith("/service-config.json"):
            return await route.fulfill(json={"api_base": endpoint})
        if req.url.startswith(origin):
            path = (root / (url.path.split("/app/", 1)[1] or "index.html")).resolve()
            if path.is_relative_to(root) and path.is_file():
                return await route.fulfill(path=path)
        if url.hostname == "api.invalid" and url.path.startswith("/api/"):
            if req.method == "OPTIONS":
                return await route.fulfill(status=204, headers=headers)
            response = await route.fetch(
                url=URL + url.path[5:] + ("?" + url.query if url.query else ""),
                timeout=35000,
            )
            if req.method == "POST" and url.path == "/api/runs":
                if req.post_data_json.get("model") != PROVIDER:
                    errors.append("Unexpected model selection")
                if {"provider", "api_key", "prediction_profile"}.intersection(
                    req.post_data_json
                ):
                    errors.append("Unexpected provider override")
                posts.append((await response.json())["id"])
            return await route.fulfill(
                response=response, headers={**response.headers, **headers}
            )
        return await route.fulfill(status=404, body="")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=args.chromium,
            env=os.environ.copy(),
            args=["--disable-dev-shm-usage"],
        )
        try:
            page = await browser.new_page(
                viewport={
                    "width": 1440,
                    "height": (
                        1500
                        if args.hc or args.geminal
                        else (1200 if args.nmrgym else 900)
                    ),
                },
                is_mobile=False,
                has_touch=False,
                service_workers="block",
            )
            page.on("pageerror", lambda err: errors.append(str(err)[:150]))
            await page.route("**/*", route_handler)
            await page.goto(origin)
            prompt = (
                "预测阿司匹林的氢谱，按 NMRGym 输出未指认峰表"
                if args.nmrgym
                else "预测乙醇的氢谱、苯的偶极矩和丙酮的各向同性极化率"
            )
            if args.silicon:
                from online_api.silicon_research import TASK, version

                fixture = json.loads(
                    (BASE / "results/precision_silicon_worker.json").read_text()
                )
                assert (
                    fixture["revision"]
                    == version()
                    == status["prediction_models"][TASK]["prediction_revision"]
                )
                prompt = "预测 " + fixture["example"]["smiles"] + " 的硅谱"
            if args.multi:
                from online_api.multi_service import version

                TASK = "nmr.forward.19F"
                fixture = json.loads((FOLDER / "multi/19F/worker.json").read_text())
                assert (
                    fixture["revision"]
                    == version()
                    == status["prediction_models"][TASK]["prediction_revision"]
                )
                prompt = "预测 " + fixture["example"]["smiles"] + " 的氟谱"
            if args.hc:
                prompt = "预测乙醇的氢谱和丙酮的碳谱"
            if args.geminal:
                from scripts.hc_desktop import hsqc_fixture

                prompt = (
                    "预测 " + hsqc_fixture()["smiles"] + " 在 CDCl3 中的 HSQC 交叉峰"
                )
            await page.locator("textarea").first.fill(prompt)
            async with page.expect_response(
                lambda r: r.url == endpoint + "/api/runs"
                and r.request.method == "POST",
                timeout=60000,
            ) as accepted:
                await page.locator("button.send-button").click()
            assert (await accepted.value).status == 202
            await page.wait_for_function(
                "document.querySelector('.message-assistant:last-of-type .message-content') || document.querySelector('.failed-label')",
                timeout=420000,
            )
            await page.locator("button.stop-button").wait_for(
                state="hidden", timeout=420000
            )
            assert len(posts) == 1, posts
            job = call("runs/" + posts[0])
            result = job.get("result") or {}
            tasks = [r["task"] for r in result.get("results", [])]
            evidence = dict(
                prompt=prompt,
                status=job["status"],
                errors=errors,
                tasks=tasks,
                served=result.get("served_models"),
                provider=status["provider"],
                transport=result.get("transport"),
                revisions=[
                    r.get("prediction_revision") for r in result.get("results", [])
                ],
                results=[
                    r.get("prediction_profile") for r in result.get("results", [])
                ],
            )
            print(evidence, flush=True)
            if args.geminal:
                from scripts.hc_desktop import geminal

                return await geminal(page, job, evidence, errors, posts)
            if args.hc:
                from scripts.hc_desktop import verify

                return await verify(page, job, evidence, errors, posts)
            if args.silicon or args.multi:
                tag = "multi" if args.multi else "silicon"
                profile = "multi" if args.multi else "silicon_research"
                nuc = "19F" if args.multi else "29Si"
                assert job["status"] == "completed" and tasks == [TASK]
                assert not errors and not result.get("provider_error")
                assert evidence["served"] and set(evidence["served"]) == {PROVIDER}
                assert evidence["results"] == [profile] and evidence["revisions"] == [
                    version()
                ]
                row = result["results"][0]
                rec = row["records"][0]
                assert rec["smiles"] == fixture["example"]["smiles"]
                assert rec["atom_indices"] == fixture["example"]["atom_indices"]
                expected = fixture["example"]["environments"]
                assert len(expected) == len(rec["environments"]) == 2
                for a, b in zip(expected, rec["environments"]):
                    assert (
                        a["atom_indices"] == b["atom_indices"]
                        and abs(a["prediction_ppm"] - b["prediction_ppm"]) < 0.0001
                    )
                shifts = [f"{e['prediction_ppm']:.3f}" for e in rec["environments"]]
                indices = [
                    ", ".join(str(i) for i in e["atom_indices"])
                    for e in rec["environments"]
                ]
                answer = result["answer"]
                assert (
                    "试验模型" in answer
                    and "对称" not in answer
                    and "三甲基" not in answer
                )
                assert all(
                    f"`[{i}]` · δ **{s} ppm**" in answer
                    for i, s in zip(indices, shifts)
                )
                evidence["answer"] = answer
                card = (
                    page.locator(".ms-result-card")
                    .filter(has_text=nuc + " 溶液化学位移预测")
                    .last
                )
                await card.wait_for(timeout=20000)
                assert (
                    await card.locator("tbody tr strong").all_text_contents() == shifts
                )
                assert (
                    await card.locator("tbody tr code").all_text_contents() == indices
                )
                await card.scroll_into_view_if_needed()
                await page.wait_for_timeout(500)
                await card.screenshot(
                    path=BASE / f"results/precision_desktop_{tag}.png"
                )
                async with page.expect_download() as pending:
                    await card.locator("button").click()
                downloaded = json.loads(
                    (await (await pending.value).path()).read_text()
                )
                if args.multi:
                    assert row["checkpoint_sha256"] == fixture[
                        "checkpoint_sha256"
                    ] and not row.get("prediction_fallback")
                    assert downloaded["component_sha256"] == fixture["component_sha256"]
                assert downloaded["records"] == row["records"]
                assert downloaded["checkpoint_sha256"] == row["checkpoint_sha256"]
                await page.reload()
                await card.wait_for(timeout=20000)
                assert (
                    await card.locator("tbody tr strong").all_text_contents() == shifts
                    and len(posts) == 1
                )
                evidence.update(
                    usage=[u["total_tokens"] for u in result["usage"]],
                    mcp=any(
                        e["type"] == "discovery"
                        and e["data"]["transport"] == "MCP stdio"
                        for e in job["events"]
                    ),
                    passed=True,
                    download_matches=True,
                    reload_without_repeat=True,
                    ppm=shifts,
                    indices=indices,
                    checkpoint_sha256=row["checkpoint_sha256"],
                )
                assert not errors and evidence["mcp"] and min(evidence["usage"]) > 0
                (BASE / f"results/precision_desktop_{tag}.json").write_text(
                    json.dumps(evidence, indent=2, ensure_ascii=False) + "\n"
                )
                return
            if args.nmrgym:
                assert job["status"] == "completed" and tasks == ["nmr.forward.1H"]
                assert (
                    evidence["results"] == ["precision"]
                    and not errors
                    and not result.get("provider_error")
                )
                assert evidence["served"] and set(evidence["served"]) == {PROVIDER}
                assert evidence["revisions"] == [
                    status["prediction_models"][tasks[0]]["prediction_revision"]
                ]
                row = result["results"][0]
                shifts = [f"{x:.3f}" for x in row["nmrgym"]["prediction_ppm"]]
                assert (
                    row["records"][0]["prediction_ppm"]
                    != row["nmrgym"]["prediction_ppm"]
                )
                expected = "δ " + ", ".join(shifts) + " ppm"
                assert result["answer"].splitlines()[-1] == expected
                card = (
                    page.locator(".ms-result-card")
                    .filter(has_text="NMRGym 未指认峰表")
                    .last
                )
                await card.wait_for(timeout=12000)
                assert (
                    await card.locator("tbody tr strong").all_text_contents() == shifts
                )
                visible = await card.inner_text()
                assert (
                    "积分" not in visible
                    and "原子" not in visible
                    and "裂分" not in visible
                )
                await card.evaluate(
                    "(el) => el.scrollIntoView({block: 'center', behavior: 'instant'})"
                )
                await page.wait_for_timeout(400)
                await card.screenshot(
                    path=BASE / "results/precision_desktop_nmrgym.png"
                )
                async with page.expect_download() as pending:
                    await card.locator("button").click()
                downloaded = json.loads(
                    (await (await pending.value).path()).read_text()
                )
                assert downloaded["prediction_ppm"] == row["nmrgym"]["prediction_ppm"]
                manifest = json.loads(
                    (BASE / "online_api/precision_models.json").read_text()
                )
                expected_sha = manifest.get("proton_sites", manifest["proton_list"])
                assert (
                    downloaded["checkpoint_sha256"]
                    == row["nmrgym"]["checkpoint_sha256"]
                    == expected_sha
                )
                evidence["checkpoint_sha256"] = expected_sha
                assert (
                    downloaded["unit"] == "ppm"
                    and downloaded["smiles"] == row["records"][0]["smiles"]
                )
                await page.reload()
                await card.wait_for(timeout=15000)
                assert (
                    await card.locator("tbody tr strong").all_text_contents() == shifts
                )
                assert len(posts) == 1 and not errors
                evidence.update(
                    reload_without_repeat=True,
                    passed=True,
                    ppm=shifts,
                    download_matches=True,
                )
                (BASE / "results/precision_desktop_nmrgym.json").write_text(
                    json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
                )
                return
            await page.screenshot(path=BASE / "results/precision_desktop.png")
            assert job["status"] == "completed" and tasks == [
                "nmr.forward.1H",
                "vibrational.dipole",
                "vibrational.polarizability",
            ]
            assert (
                evidence["results"] == ["precision"] * 3
                and not errors
                and not result.get("provider_error")
            )
            assert len(evidence["served"]) >= 2 and set(evidence["served"]) == {
                PROVIDER
            }
            assert all(
                rev == status["prediction_models"][task]["prediction_revision"]
                for task, rev in zip(tasks, evidence["revisions"])
            )
            assert await page.locator(
                ".message-assistant .message-content"
            ).last.inner_text()
            await page.reload()
            await page.locator(".message-assistant .message-content").last.wait_for()
            assert len(posts) == 1 and not errors
            evidence.update(reload_without_repeat=True, passed=True)
            (BASE / "results/precision_desktop.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
            )
        finally:
            await browser.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--static", type=Path, default=BASE.parent / "mindspec-web/web/out")
    p.add_argument("--chromium", required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--nmrgym", action="store_true")
    mode.add_argument("--silicon", action="store_true")
    mode.add_argument("--multi", action="store_true")
    mode.add_argument("--hc", action="store_true")
    mode.add_argument("--geminal", action="store_true")
    args = p.parse_args()
    command = ["bash", str(FOLDER / "start.sh"), "preview"]
    if args.silicon:
        command = ["bash", str(BASE / "scripts/start_silicon_preview.sh"), "preview"]
    if args.multi:
        command = ["bash", str(BASE / "scripts/start_multi_preview.sh"), "preview"]
    if args.hc or args.geminal:
        command = ["bash", str(BASE / "scripts/start_hc_preview.sh"), "preview"]
    with subprocess.Popen(command, cwd=BASE) as server:
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("Cannot start isolated worker")
                try:
                    status = call("status")
                    if status.get("connected"):
                        break
                except urllib.error.URLError:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Connection timeout")
            assert "TokenPlan" in status["provider"] and status["model"] == PROVIDER
            asyncio.run(desktop(args, status))
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(10)
                except subprocess.TimeoutExpired:
                    server.kill()
