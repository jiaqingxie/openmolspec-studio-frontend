"""Run with Playwright after a MindSpec static export. All network calls are local fixtures."""

import argparse
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--mobile", action="store_true", help="Use a touch viewport instead of desktop Chromium.")
mobile = parser.parse_args().mobile
viewport = dict(width=390, height=844) if mobile else dict(width=1440, height=900)
widths = (320, 375, 390, 768, 1280) if mobile else (1280, 1440, 1920)
site = "https://jiaqingxie.github.io/MindSpec.github.io/app/"
studio = Path(__file__).resolve().parents[1]
web = Path(
    os.environ.get("MINDSPEC_WEB_DIR", studio.parent / "mindspec-web/web")
).resolve()
root = web / "out"
if not (root / "index.html").exists():
    raise SystemExit(
        "Build web/out with NEXT_STATIC_EXPORT=1 NEXT_PUBLIC_BASE_PATH=/MindSpec.github.io/app first"
    )
print("Assets", root)
status = dict(
    connected=True,
    server_llm_configured=True,
    agent_available=True,
    provider="端砚 TokenPlan",
    default_base_url="https://discovery-api.intern-ai.org.cn/v1",
    default_model="Sage-A1.5",
    available_models=["Sage-A1.5", "intern-s2"],
    supports_request_id=True,
    supports_submission_lookup=True,
    supports_spectrum_inputs=True,
    supports_xyz_inputs=True,
    tools=[
        line.split("\t")[0]
        for line in (studio / "tests/fixtures/harness_intents_zh.tsv")
        .read_text()
        .splitlines()
    ]
    + ["nmr.verify.closed_loop"],
)
tools = status["tools"][:-1]
assert len(tools) == 65
with sync_playwright() as p:
    browser = p.chromium.launch(
        executable_path=os.environ.get("CHROMIUM_PATH"),
        args=["--disable-dev-shm-usage"],
    )
    page = browser.new_page(
        viewport=viewport,
        is_mobile=mobile,
        has_touch=mobile,
        service_workers="block",
    )
    page.set_default_timeout(13000)
    sent = []
    docs = {}
    receipts = {}
    looked_up = []
    polled = []
    held = {"cancel", "reload", "switch", "lost", "expire", "blocked", "legacy"}
    errors = []

    def guard(route):
        req = route.request
        url = urlsplit(req.url)
        if url.path.endswith("/service-config.json"):
            return route.fulfill(json={"api_base": "https://test.invalid"})
        if req.url.startswith(site):
            sub = url.path.split("/app/", 1)[1] or "index.html"
            out = (root / sub).resolve()
            if root in out.parents and out.is_file():
                return route.fulfill(path=out)
        h = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        }
        if url.hostname != "test.invalid":
            return route.fulfill(status=404, body="")
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=h)
        if url.path == "/api/status":
            return route.fulfill(json=status, headers=h)
        if url.path.startswith("/api/submissions/"):
            request_id = url.path.split("/")[-1]
            looked_up.append(request_id)
            if request_id not in receipts:
                return route.fulfill(
                    status=404, headers=h, json={"error": "no receipt"}
                )
            return route.fulfill(
                headers=h, json={"request_id": request_id, "id": receipts[request_id]}
            )
        if url.path == "/api/runs":
            body = req.post_data_json
            sent.append(body)
            prompt = body["prompt"]
            if prompt == "busy":
                return route.fulfill(
                    status=429, json={"error": "too many requests"}, headers=h
                )
            rid = str(uuid.uuid4())
            if body.get("request_id"):
                receipts[body["request_id"]] = rid
            result = dict(
                answer="模拟任务完成",
                model=body["model"],
                tasks=["nmr.assignment"],
                results=[
                    dict(
                        assignments=[
                            dict(
                                observed_ppm=18.495,
                                predicted_ppm=18.495,
                                absolute_error_ppm=0,
                                atom_indices=[0],
                            )
                        ]
                    )
                ],
            )
            events = []
            if prompt == "short":
                task = "nmr.forward.13C"
                result.update(tasks=[task,task], results=[dict(ppm=128.034)],
                              task_outcomes=[dict(task=task,status="completed",inputs=dict(smiles=smiles))
                                             for smiles in ("CCO","c1ccccc1")])
            if prompt == "mixed":
                task = "nmr.assignment"
                rows = [
                    dict(task=task,status="completed",inputs=dict(smiles="CCO",nucleus="13C",solvent="CDCl3")),
                    dict(task=task,status="failed",inputs=dict(smiles="CCN"),error="模型未能生成结果"),
                    dict(task="vibrational.dipole",status="skipped",reason="条件未满足"),
                    dict(task=task,status="completed",inputs=dict(smiles="c1ccccc1",nucleus="13C",solvent="DMSO")),
                ]
                result.update(answer="保留了两组归属结果。",tasks=[task,task],task_outcomes=rows)
                result["results"][0]["symbol"] = "C"
                result["results"].append(dict(symbol="C",assignments=[dict(
                    observed_ppm=128.75,predicted_ppm=128.8,absolute_error_ppm=0.05,atom_indices=[0,1,2,3,4,5])]))
                for i, row in enumerate(rows):
                    if row["status"] == "skipped":
                        continue
                    args = dict(id=f"call-{i}",name=task)
                    events.append(dict(type="tool_start",data=dict(**args,args=row["inputs"])))
                    if row["status"] == "failed":
                        events.append(dict(type="tool_error",data=dict(**args,error=row["error"])))
                    else:
                        events.append(dict(type="tool_end",data=dict(**args,elapsed_seconds=0.25)))
            if prompt == "cards":
                # Use real saved model data to exercise the detailed views.
                values = []
                for fixture in ("nmr-retrieval-agent", "quercetin-agent"):
                    data = json.loads((studio / "website/assets/harness" / (fixture + ".json")).read_text())
                    values.append(next(e["data"]["result"]["result"] for e in data["events"]
                                       if e["type"] == "tool_end" and e["data"]["name"] == "spectra_predict"))
                values += [
                    dict(hsqc_predicted=[dict(carbon_atom_index=0, ppm=None)]),
                    dict(top_k=[dict(rank=1,reference_smiles="CCO",score=0.875)]),
                    dict(candidates=[dict(smiles="bad",valid=False), "CO"]),
                    dict(predicted_peaks=[[20.0,1.0],[35.25,0.4]],model="GLACIER"),
                ]
                result.update(tasks=["nmr.retrieval.hc.s2m", "nmr.assignment", "nmr.hsqc.transpeaknet",
                                     "nmr.retrieval.h.m2s", "ms.generation.denovo", "ms.forward.glacier"],
                              results=values)
            if body.get("xyz"):
                result.update(has_xyz=True, tasks=[], results=[], answer="已收到三维坐标")
            elif prompt == "请查看这些附件，帮我分析其中的分子或波谱信息。":
                result.update(has_spectra=True, tasks=[], results=[], answer="已收到一张峰表")
            if prompt == "upload":
                result["results"][0].update(
                    symbol="H", unmatched_peak_indices=[1], unmatched_ppm=[4.95813]
                )
                result["tasks"].append("nmr.assignment")
                result["results"].append(dict(symbol="C", assignments=[dict(
                    observed_ppm=18.49123, predicted_ppm=18.495,
                    absolute_error_ppm=0.00377, atom_indices=[0],
                )]))
            if prompt == "all":
                result.update(
                    tasks=tools,
                    results=[dict(value=idx, unit="test") for idx in range(len(tools))],
                )
            if prompt == "rejected":
                result = dict(
                    model="MindSpec Harness",
                    answer="附件与标注的谱种不符，请重新上传。",
                    transport="Input clarification",
                    tasks=[],
                )
            docs[rid] = dict(
                id=rid,
                status=(
                    "running"
                    if prompt in held
                    else "failed"
                    if prompt in ("partial", "mixed")
                    else "completed"
                ),
                events=events,
                result=result,
            )
            if prompt == "lost":
                return route.abort("failed")
            return route.fulfill(status=202, headers=h, json={"id": rid})
        if url.path.startswith("/api/runs/"):
            rid = url.path.split("/")[-1]
            polled.append(rid)
            if rid not in docs:
                return route.fulfill(status=404, headers=h, json={"error": "not found"})
            return route.fulfill(headers=h, json=docs[rid])
        return route.fulfill(status=404, body="")

    page.route("**/*", guard)
    page.on("pageerror", lambda e: errors.append(str(e)[:120]))
    try:
        page.goto(site)
        page.wait_for_function(
            "document.querySelector('.ms-model-name')?.innerText==='Sage-A1.5'"
        )
        page.locator(".ms-model-trigger").click()
        page.locator(".ms-model-option").last.click()
        page.wait_for_function(
            "document.querySelector('.ms-model-name')?.innerText==='intern-s2'"
        )
        box = page.locator("textarea").first

        def send(prompt):
            count = len(sent)
            box.fill(prompt)
            page.locator(".send-button").click()
            for _ in range(70):
                if len(sent) > count:
                    break
                page.wait_for_timeout(100)
            assert len(sent) == count + 1
            if prompt not in held:
                page.locator(".stop-button").wait_for(state="hidden")

        send("test")
        assert sent[0]["model"] == "intern-s2" and "provider" not in sent[0]
        page.locator(".ms-result-card").wait_for()
        card = page.locator(".ms-result-card")
        print(
            "Card",
            card.bounding_box(),
            "value",
            card.locator("tbody strong").first.inner_text(),
        )
        assert card.locator("tbody strong").first.inner_text() == "18.495"
        for width in widths:
            page.set_viewport_size(dict(viewport, width=width))
            page.wait_for_timeout(200)
            r = card.bounding_box()
            assert r["x"] >= 0 and r["width"] + r["x"] <= width, (width, r)
        page.set_viewport_size(viewport)
        print("PASS responsive cards and model selection")
        page.reload()
        page.locator(".ms-result-card").wait_for()
        send("busy")
        page.wait_for_function("document.querySelector('textarea').value==='busy'")
        assert sent[-1]["previous_run_id"] == next(iter(docs))
        send("cancel")
        before = len(sent)
        page.locator(".stop-button").click()
        page.locator(".stop-button").wait_for(state="hidden")
        page.wait_for_timeout(550)
        assert len(sent) == before and box.input_value() == "cancel"
        send("partial")
        assert [turn["content"] for turn in sent[-1]["history"]] == [
            "test",
            "模拟任务完成",
        ]
        assert (
            page.locator(".message-assistant").last.locator(".failed-label").count()
            == 1
        )
        assert page.locator(".ms-result-card").count() == 2
        print(
            "PASS reload, 429 draft recovery, cancellation, failed run with partial result"
        )
        page.locator(".new-chat").evaluate("e=>e.click()")
        send("all")
        assert "previous_run_id" not in sent[-1] and sent[-1]["history"] == []
        assert page.locator(".ms-result-card").count() == 65
        names = page.locator(".ms-result-title strong").all_inner_texts()
        assert not set(names).intersection(tools)
        assert not errors, errors
        print(
            "PASS independent conversation and 65 synthetic result cards with tool labels"
        )

        page.locator(".new-chat").evaluate("e=>e.click()")
        page.locator(".message-assistant").first.wait_for(state="hidden")

        def upload(index, name, content):
            page.locator(".attach-button").click()
            with page.expect_file_chooser() as chooser:
                page.locator(".attachment-menu button").nth(index).click()
            chooser.value.set_files(
                {"name": name, "mimeType": "text/csv", "buffer": content.encode()}
            )
            page.locator(".spectrum-upload-form button[type=submit]").click()
            page.get_by_label("移除附件 " + name, exact=True).wait_for()

        upload(0, "预测拉曼.csv", "ppm,intensity\n1.18247,3\n4.95813,1")
        upload(1, "sample_13c.csv", "ppm\n18.49123")
        send("upload")
        assert sent[-1]["prompt"] == "upload"
        assert sent[-1]["spectra"] == {
            "nmr_h": {"domain": "experimental", "values": [1.18247, 4.95813]},
            "nmr_c": {"domain": "experimental", "values": [18.49123]},
        }
        cards = page.locator(".ms-result-card")
        assert cards.count() == 2
        assert "¹H" in cards.first.inner_text() and "¹³C" in cards.last.inner_text()
        assert "4.95813 ppm" in cards.first.inner_text()
        assert "已匹配 1/2" in cards.first.inner_text()
        assert not errors, errors
        print("PASS structured uploads, isotope labels and unmatched peaks")

        # A plain file analysis has no tool calls or clarification. It must still
        # replace the previous task as the source of a follow-up after a reload.
        upload(0, "another.csv", "ppm\n2.504327")
        send("")
        assert sent[-1]["prompt"] == "请查看这些附件，帮我分析其中的分子或波谱信息。"
        upload_run = next(reversed(docs))
        page.get_by_text("已收到一张峰表", exact=True).last.wait_for()
        page.reload()
        page.get_by_text("已收到一张峰表", exact=True).last.wait_for()
        send("用这张峰表归属")
        assert sent[-1]["previous_run_id"] == upload_run
        assert "spectra" not in sent[-1] and "2.504327" not in str(sent[-1]["history"])
        print("PASS file-only conversation source after reload, without re-uploading data")

        upload(0, "wrong.csv", "ppm\n2.8875")
        send("rejected")
        rejected_run = next(reversed(docs))
        page.reload()
        page.get_by_text("附件与标注的谱种不符，请重新上传。", exact=True).last.wait_for()
        send("按附件再试")
        assert sent[-1]["previous_run_id"] == rejected_run
        assert "spectra" not in sent[-1] and "2.8875" not in str(sent[-1]["history"])
        print("PASS a rejected upload prevents reuse of the previous sample after refresh")

        page.locator(".attach-button").click()
        with page.expect_file_chooser() as chooser:
            page.locator(".attachment-menu button").nth(5).click()
        chooser.value.set_files({
            "name":"ethanol.xyz", "mimeType":"text/plain",
            "buffer":b"3\nethanol.xyz\nO -1.23e-7 0 0\nH 0.757123456 0.586 0\nH -0.757 0.586 0\n",
        })
        page.get_by_label("移除附件 H2O.xyz", exact=True).wait_for()
        send("")
        assert "ethanol.xyz" not in str(sent[-1]) and "0.757123456" in sent[-1]["xyz"]
        assert "0.757123456" not in sent[-1]["prompt"]
        xyz_run = next(reversed(docs))
        page.get_by_text("已收到三维坐标", exact=True).last.wait_for()
        page.reload()
        page.get_by_text("已收到三维坐标", exact=True).last.wait_for()
        send("用这份坐标预测红外和拉曼")
        assert sent[-1]["previous_run_id"] == xyz_run
        assert "xyz" not in sent[-1] and "0.757123456" not in str(sent[-1]["history"])
        print("PASS XYZ precision, file-only conversation source and reload")

        page.locator(".new-chat").evaluate("e=>e.click()")
        send("mixed")
        attempts = page.locator(".tool-step")
        steps = page.locator(".ms-result-step")
        for reload in (False, True):
            if reload:
                page.reload()
            steps.nth(3).wait_for()
            assert steps.count() == 4 and page.locator(".ms-result-card").count() == 2
            assert [s.get_attribute("data-status") for s in steps.all()] == [
                "completed","failed","skipped","completed"]
            assert [s.get_attribute("data-status") for s in attempts.all()] == ["completed","failed","completed"]
            assert "进行中" not in page.locator(".message-assistant").last.inner_text()
            assert "CCO · 13C · CDCl3" in steps.first.inner_text() and "18.495" in steps.first.inner_text()
            assert "CCN" in steps.nth(1).inner_text() and "未完成" in steps.nth(1).inner_text()
            assert "已跳过" in steps.nth(2).inner_text()
            assert "c1ccccc1 · 13C · DMSO" in steps.last.inner_text() and "128.750" in steps.last.inner_text()
            attempts.nth(1).locator("summary").click()
            assert "模型未能生成结果" in attempts.nth(1).inner_text()
        print("PASS distinct subjects and attempts on failure, skipped conditions, partial results and reload")

        page.locator(".new-chat").evaluate("e=>e.click()")
        send("cards")
        cards = page.locator(".ms-result-card")
        cards.nth(5).wait_for()
        assert cards.count() == 6 and cards.first.locator(".candidate").count() > 0
        assert "0.9107" in cards.first.inner_text() and "94.500" in cards.nth(1).inner_text()
        assert cards.nth(2).get_attribute("data-format") == "raw"
        with page.expect_download() as download:
            cards.nth(2).locator("button").click()
        assert json.loads(download.value.path().read_text())["hsqc_predicted"][0]["ppm"] is None
        assert "CCO" in cards.nth(3).inner_text() and "0.8750" in cards.nth(3).inner_text()
        assert "未通过结构校验" in cards.nth(4).inner_text()
        assert cards.nth(4).locator(".candidate button").count() == 1
        assert "GLACIER" in cards.last.inner_text()
        for width in widths:
            page.set_viewport_size(dict(viewport, width=width))
            for card in cards.all():
                rect = card.bounding_box()
                assert rect["x"] >= 0 and rect["x"] + rect["width"] <= width, (width,rect)
        page.set_viewport_size(viewport)
        print("PASS recorded retrieval and assignment, malformed HSQC isolation, download and later results")

        page.locator(".new-chat").evaluate("e=>e.click()")
        send("short")
        for reload in (False, True):
            if reload:
                page.reload()
            button = page.get_by_role("button",name="下载原始 JSON",exact=True)
            button.wait_for()
            assert page.locator(".ms-result-card").count() == 0
            assert page.locator('.ms-result-step[data-status="failed"]').count() == 2
            assert "有结果待核对" in page.locator(".failed-label").inner_text()
            with page.expect_download() as download:
                button.click()
            assert json.loads(download.value.path().read_text()) == [dict(ppm=128.034)]
        print("PASS ambiguous results remain unassigned and downloadable after reload")

        def start_held(prompt):
            page.locator(".new-chat").evaluate("e=>e.click()")
            page.locator(".message-assistant").first.wait_for(state="hidden")
            send(prompt)
            rid = next(reversed(docs))
            if prompt != "lost":
                page.wait_for_function(
                    "rid => JSON.parse(localStorage.getItem('mindspec.app.conversations.v1'))[0].active_run_id===rid",
                    arg=rid,
                )
            return rid, len(sent)

        def finished(rid, count):
            page.locator(".ms-result-card").wait_for()
            page.locator(".stop-button").wait_for(state="hidden")
            assert len(sent) == count and polled[-1] == rid
            saved = page.evaluate(
                "JSON.parse(localStorage.getItem('mindspec.app.conversations.v1'))"
            )
            conversation = next(
                c
                for c in saved
                if c["id"]
                == page.evaluate(
                    "localStorage.getItem('mindspec.app.active_conversation.v1')"
                )
            )
            assert (
                not conversation["active_run_id"] and len(conversation["messages"]) == 2
            )
            answer = conversation["messages"][-1]
            assert answer["meta"]["run_id"] == rid and "recovery" not in answer

        rid, count = start_held("reload")
        page.reload()
        page.locator(".stop-button").wait_for()
        docs[rid]["status"] = "completed"
        finished(rid, count)
        send("followup")
        assert sent[-1]["previous_run_id"] == rid
        print(
            "PASS reload during polling, result persisted, next question used the right run"
        )

        rid, count = start_held("switch")
        page.locator(".new-chat").evaluate("e=>e.click()")
        send("another")
        assert "previous_run_id" not in sent[-1]
        docs[rid]["status"] = "completed"
        page.locator('button.history-link[title="switch"]').evaluate("e=>e.click()")
        page.wait_for_function(
            "document.querySelector('.message-user')?.innerText==='switch'"
        )
        finished(rid, count + 1)
        print("PASS resume after conversation switch with no duplicate job")

        rid, count = start_held("lost")
        request_id = sent[-1]["request_id"]
        docs[rid]["status"] = "completed"
        page.reload()
        finished(rid, count)
        assert looked_up == [request_id]
        print("PASS lost acknowledgement on reload recovered by receipt GET only")

        rid, count = start_held("expire")
        docs.pop(rid)
        page.reload()
        page.locator(".resume-run").wait_for()
        assert "未找到原任务" in page.locator(".message-assistant").last.inner_text()
        assert len(sent) == count
        print("PASS expired task did not resubmit")

        rid, count = start_held("blocked")
        page.locator(".stop-button").click()
        page.locator(".resume-run").wait_for()
        page.reload()
        page.locator(".resume-run").wait_for()
        assert not page.locator(".stop-button").count()
        docs[rid]["status"] = "completed"
        page.locator(".resume-run").click()
        finished(rid, count)
        print("PASS manual recovery after stopping and reloading")

        status.update(supports_request_id=False, supports_submission_lookup=False)
        rid, count = start_held("legacy")
        assert "request_id" not in sent[-1]
        docs[rid]["status"] = "completed"
        page.reload()
        finished(rid, count)
        assert looked_up == [request_id] and not errors, errors
        print("PASS acknowledged job on older service without submission lookup")
    finally:
        print("errors", errors)
        if os.environ.get("MINDSPEC_SCREENSHOT"):
            page.screenshot(path=os.environ["MINDSPEC_SCREENSHOT"])
        browser.close()
