"""Desktop checks for paired 1H and 13C. Never transmit desktop test requests to a deployed API."""

import json
from scripts.check_precision_agent import BASE, PROVIDER
from online_api.hc_service import version


async def verify(page, job, evidence, errors, posts):
    result = job["result"]
    direct = json.loads((BASE / "results/precision_worker_hc.json").read_text())
    assert direct["revision"] == version()
    assert job["status"] == "completed" and evidence["tasks"] == [
        "nmr.forward.1H",
        "nmr.forward.13C",
    ]
    assert evidence["results"] == ["hc2", "hc2"] and evidence["revisions"] == [
        version(),
        version(),
    ]
    assert (
        not errors
        and not result.get("provider_error")
        and evidence["served"]
        and set(evidence["served"]) == {PROVIDER}
    )
    evidence.update(
        answer=result["answer"],
        usage=[u["total_tokens"] for u in result["usage"]],
        mcp=any(
            e["type"] == "discovery" and e["data"]["transport"] == "MCP stdio"
            for e in job["events"]
        ),
        cards=[],
    )
    assert (
        min(evidence["usage"]) > 0
        and evidence["mcp"]
        and "SSE" in evidence["transport"]
    )
    assert "Simply2D" in result["answer"]
    for name, row, title, decimals in zip(
        ["ethanol", "acetone"],
        result["results"],
        ["氢谱与质子积分", "碳谱化学位移"],
        [3, 2],
        strict=True,
    ):
        rec = row["records"][0]
        fixture = direct["cases"][name]
        assert (
            rec["smiles"] == fixture["records"][0]["smiles"]
            and row["checkpoint_sha256"] == fixture["checkpoint_sha256"]
        )
        assert not row.get("prediction_fallback")
        assert len(rec["peaks"]) == len(fixture["records"][0]["peaks"])
        for pred, ref in zip(rec["peaks"], fixture["records"][0]["peaks"]):
            assert (
                pred["atom_indices"] == ref["atom_indices"]
                and abs(pred["shift_ppm"] - ref["shift_ppm"]) < 0.001
            )
        card = page.locator(".ms-result-card").filter(has_text=title).last
        await card.wait_for(timeout=10000)
        await card.evaluate(
            "node => node.scrollIntoView({block:'center',behavior:'instant'})"
        )
        shifts = [f"{p['shift_ppm']:.{decimals}f}" for p in rec["peaks"]]
        indices = [", ".join(str(v) for v in p["atom_indices"]) for p in rec["peaks"]]
        assert await card.locator("tbody tr strong").all_text_contents() == shifts
        assert await card.locator("tbody tr code").all_text_contents() == indices
        assert all(f"{s} ppm" in result["answer"] for s in shifts)
        if name == "ethanol":
            assert await card.locator(
                "tbody tr td:nth-child(2)"
            ).all_text_contents() == [p["integral_label"] for p in rec["peaks"]]
        await page.wait_for_timeout(400)
        await card.screenshot(path=BASE / f"results/precision_desktop_hc_{name}.png")
        async with page.expect_download() as pending:
            await card.locator("button").click()
        downloaded = json.loads((await (await pending.value).path()).read_text())
        assert (
            downloaded["records"] == row["records"]
            and downloaded["component_sha256"] == row["component_sha256"]
        )
        evidence["cards"].append(
            dict(title=title, shifts=shifts, indices=indices, download_matches=True)
        )
    await page.reload()
    for x in evidence["cards"]:
        card = page.locator(".ms-result-card").filter(has_text=x["title"]).last
        await card.wait_for(timeout=12000)
        assert await card.locator("tbody tr strong").all_text_contents() == x["shifts"]
    assert len(posts) == 1 and not errors
    evidence.update(reload_without_repeat=True, passed=True)
    (BASE / "results/precision_desktop_hc.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    )


def hsqc_fixture():
    path = (
        BASE
        / ".runtime/precision/hc2/hsqc_portable"
        / ("replay_" + version())
        / "val/GWHWJRWXBBOUAL.json"
    )
    item = json.loads(path.read_text())
    assert item["geminal_sites"] == 1 and item["solvent"] == "CDCl3"
    return item


async def geminal(page, job, evidence, errors, posts):
    fixture = hsqc_fixture()
    result = job.get("result") or {}
    evidence.update(
        answer=result.get("answer", ""),
        usage=[u["total_tokens"] for u in result.get("usage", [])],
        mcp=any(
            e["type"] == "discovery" and e["data"]["transport"] == "MCP stdio"
            for e in job["events"]
        ),
    )
    assert job["status"] == "completed" and evidence["tasks"] == [
        "nmr.hsqc.transpeaknet"
    ]
    assert (
        not errors
        and not result.get("provider_error")
        and evidence["served"]
        and set(evidence["served"]) == {PROVIDER}
    )
    assert (
        min(evidence["usage"]) > 0
        and evidence["mcp"]
        and "SSE" in evidence["transport"]
    )
    row = result["results"][0]
    for key in (
        "solvent",
        "smiles",
        "prediction_revision",
        "geminal_sha256",
        "geminal_sites",
        "prediction_profile",
        "calibration_sha256",
        "checkpoint_sha256",
    ):
        if row.get(key) != fixture[key]:
            raise ValueError("Mismatch " + key)
    assert not row.get("prediction_fallback")
    pred = row["hsqc_predicted"]
    assert len(pred) == 8
    assert fixture["smiles"] in evidence["answer"] and "CDCl3" in evidence["answer"]
    assert all(
        f"| {p['carbon_atom_index']} | {p['ppm'][0]:.2f} | {p['ppm'][1]:.3f} |"
        in evidence["answer"]
        for p in pred
    )
    assert "类似结构" not in evidence["answer"]
    for a, b in zip(pred, fixture["hsqc_predicted"], strict=True):
        assert a["carbon_atom_index"] == b["carbon_atom_index"]
        assert all(abs(v - w) < 0.0001 for v, w in zip(a["ppm"], b["ppm"]))
    card = page.locator(".ms-result-card").filter(has_text="2D HSQC 交叉峰预测").last
    await card.wait_for(timeout=15000)

    async def compare():
        for index, expected in enumerate(
            [
                [f"C{p['carbon_atom_index']}" for p in pred],
                [f"{p['ppm'][0]:.2f}" for p in pred],
                [f"{p['ppm'][1]:.3f}" for p in pred],
            ],
            1,
        ):
            assert (
                await card.locator(
                    f"tbody tr td:nth-child({index})"
                ).all_text_contents()
                == expected
            )

    await compare()
    await card.evaluate(
        "node => node.scrollIntoView({block:'center',behavior:'instant'})"
    )
    await page.wait_for_timeout(500)
    await card.screenshot(path=BASE / "results/precision_desktop_geminal.png")
    async with page.expect_download() as pending:
        await card.locator("button").click()
    download = json.loads((await (await pending.value).path()).read_text())
    assert (
        download["hsqc_predicted"] == pred
        and download["geminal_sha256"] == row["geminal_sha256"]
    )
    await page.reload()
    await card.wait_for(timeout=15000)
    await compare()
    assert len(posts) == 1 and not errors
    evidence.update(
        passed=True,
        predictions=pred,
        geminal_sha256=row["geminal_sha256"],
        geminal_sites=row["geminal_sites"],
        download_matches=True,
        reload_without_repeat=True,
    )
    (BASE / "results/precision_desktop_geminal.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + "\n"
    )
