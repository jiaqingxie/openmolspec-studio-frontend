"""Build a two-page Chinese brief from the held-out evaluations and release receipts."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


def read(name):
    return json.loads((RESULTS / f"precision_{name}.json").read_text())


def bar(label, n, base, new, units, axis):
    def row(name, value, color):
        return f'<div class="row"><span>{name}</span><div><i style="width:{value / axis * 100:.2f}%;background:{color}"></i></div><b>{value:.3f}{units}</b></div>'

    return (
        f"<article><h3>{label}<small>{n:,} 条</small></h3>"
        + row("网页原版", base, "#9bb1c4")
        + row("高精度版", new, "#008470")
        + "</article>"
    )


def page(n, body):
    return f"<section><header><b>MindSpec</b>　／　模型评测<span>2026.12.13</span></header>{body}<footer>OpenMolSpec　·　高精度候选版　{read('release')['revision']}<span>{n} / 2</span></footer></section>"


STYLE = """
@page{size:A4;margin:0}*{box-sizing:border-box}body{margin:0;color:#152f46;font:16px/1.6 "DejaVu Sans","Droid Sans Fallback",sans-serif}
section{position:relative;width:210mm;height:297mm;padding:15mm 17mm;break-after:page}section:last-child{break-after:auto}
header,footer{color:#557080;font-size:14px;letter-spacing:.4px}header{padding-bottom:10px;border-bottom:2px solid #154960}header b{font-size:21px;color:#007868}
header span,footer span,small{float:right}footer{position:absolute;bottom:11mm;left:17mm;right:17mm;border-top:1px solid #bbcad4;padding-top:9px;font-size:12px}
h1{font-size:31px;line-height:1.35;margin:26px 0 12px}h2{font-size:20px;margin:21px 0 6px;color:#104e60}h3{font-size:16px;margin:0 0 6px}
p{margin:7px 0 14px}aside{padding:13px 17px;background:#edf7f5;border-left:4px solid #008470;margin:15px 0;font-size:15px}
article{padding:14px 0;border-bottom:1px solid #d8e2e8}small{color:#526f83;font-size:14px;font-weight:400}
.row{display:grid;grid-template-columns:77px 1fr 112px;align-items:center;font-size:14px;line-height:26px}
.row div{background:#f2f5f7;height:12px}.row i{display:block;height:100%}.row b{text-align:right;font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%;font-size:14px;margin:12px 0 17px}th{background:#16485e;color:white}td,th{padding:8px 9px;text-align:right;border-bottom:1px solid #d9e3ea}tr:nth-child(even){background:#f4f8fa}td:first-child,th:first-child{text-align:left}td:last-child{font-weight:700;color:#007264}
.note{font-size:13px;color:#496371;line-height:1.55}.small{font-size:15px;line-height:1.65}strong{color:#007464}
"""


def render(smoke=False):
    release = read("release")
    values = [read("confirm_" + key)["overall"] for key in ("rt", "j", "ir")]
    assert sum(x["n"] for x in values) == 66680
    plots = "".join(
        bar(label, d["n"], d["web"]["mean"], d["stage2"]["mean"], unit, axis)
        for d, (label, unit, axis) in zip(
            values,
            [
                ("液相色谱出峰时间 · 平均误差越小越好", " 分钟", 5),
                ("氢谱耦合常数分布 · 平均误差越小越好", " Hz", 2.3),
                ("实验红外峰位置 · F1 越高越好", "", 1),
            ],
        )
    )
    one = page(
        1,
        f"""
    <h1>网页预测在哪些地方更准了？</h1>
    <p>我们让新旧两版模型预测同一批分子，再核对实验记录。最明显的变化出现在液相色谱、氢谱耦合常数和红外光谱。</p>
    <aside>在这批样本中，液相色谱出峰时间平均少错了 <strong>2.46 分钟</strong>，氢谱耦合常数分布的平均误差降低约 <strong>33%</strong>。红外光谱同时考虑漏报和多报后，峰位匹配表现也有提高。</aside>
    <h2>另留 66,680 条实验记录，训练和调参都没用过</h2>
    {plots}
    <p class="note">三幅图的刻度各自独立，均从零开始。氢谱比较五个分位点，不能据此判断任意两个氢原子之间的耦合。红外允许峰位偏差 20 cm⁻¹。F1 综合考虑查准率与查全率，满分为 1。</p>
    <h2>这些结果能说明什么？</h2>
    <p class="small">这三批数据按分子骨架隔离，三项改善的 95% 区间都高于零。但实验条件、仪器和数据来源会影响结果。以色谱为例，在另一批 5,755 条记录上，平均误差从 3.689 分钟降到 2.980 分钟，改善幅度小一些。</p>
    <p class="small">在 980 个相同分子上，按化学环境合并信号后，NMRNet++ 的氢谱峰表误差为 0.404 ppm，我们的专项模型为 0.298 ppm。只看成功配对的峰位，两者差距不明确。现有结果还不能证明所有任务都达到国际最优。</p>""",
    )
    h = read("hsqc")
    c = read("carbon_replay")
    special = read("sites_fresh")["panels"]["second"]
    proton = {k: v["penalized_ppm"] for k, v in special["scores"].items()}
    ms = read("ms_consensus")["cosine"]
    uv = read("stage1_uv")["test"]
    rows = [
        ("碳谱峰表误差 ↓", c["n"], "ppm", c["web"], c["replay"]),
        (
            "氢谱专项峰表误差 ↓",
            special["n"],
            "ppm",
            proton["previous"],
            proton["sites"],
        ),
        (
            "实验紫外最长波长误差 ↓",
            uv["n"],
            "nm",
            uv["web"]["mean"],
            uv["selected"]["mean"],
        ),
        ("串联质谱余弦相似度 ↑", 864, "0–1", ms["web"], ms["selected"]),
    ]
    for name, key in [
        ("HSQC-Atlas 峰位 F1 ↑", "test"),
        ("2DNMRGym 峰位 F1 ↑", "external"),
    ]:
        t = h[key]
        rows.append((name, t["n"], "0–1", t["f1"]["web"], t["f1"]["selected"]))
    table = "".join(
        f"<tr><td>{a}</td><td>{n:,}</td><td>{u}</td><td>{x:.3f}</td><td>{y:.3f}</td></tr>"
        for a, n, u, x, y in rows
    )
    if smoke:
        verification = "桌面端正在复测。"
    else:
        checks = read("acceptance")
        assert checks["revision"] == release["revision"] and checks["passed"]
        verification = f"端砚 TokenPlan 的 Sage-A1.5 跑通 {checks['triples']} 组三任务、{checks['proton_requests']} 次氢谱切换和 {checks['ms_requests']} 次串联质谱请求。桌面端复核了三任务和峰表下载，刷新无重复提交。"
    two = page(
        2,
        f"""
    <h1>哪些任务仍需要谨慎使用？</h1>
    <table><thead><tr><th>任务与指标</th><th>样本数</th><th>单位或范围</th><th>原版</th><th>候选版</th></tr></thead><tbody>{table}</tbody></table>
    <p class="note">↓ 越小越好，↑ 越大越好。氢谱专项与上一版专项模型比较，其余与网页原版比较。峰表误差包含漏报、多报惩罚。不同数据集的分数不能直接相加或排名。</p>
    <h2>需要区分的三种情况</h2>
    <p class="small"><strong>换一批分子。</strong> 二维核磁 HSQC 在 HSQC-Atlas 上有提升。在另一组 324 个分子上，改善的 95% 区间为 −0.010 到 0.014，仍无法确定哪一版更好。</p>
    <p class="small"><strong>换一批数据。</strong> 在另两批各 1,200 个分子上，专项模型平均多报约 8 个峰。普通氢谱继续用通用模型并保留积分。只有点名 NMRGym 格式且未指定溶剂时才用专项模型。</p>
    <p class="small"><strong>硅谱仍用原版。</strong> 多峰试验在 35 个分子上把峰表误差从 6.93 降到 2.31 ppm。按原子归属的外部验证只有 1 例。单峰试验在另一个数据库的 38 个分子上出现退步。</p>
    <h2>网页和智能体是否能用？</h2>
    <aside>高精度版已在独立环境接入 {len(release["tasks"])} 项预测任务，另支持串联质谱的自动组合。{verification}</aside>
    <p class="small">公网仍使用原配置。新版本保留原来的操作方式，由智能体理解问题和安排计算，具体的光谱与性质由专业模型预测。接口跑通和预测准确度分别检验。</p>
    <p class="note">详见 precision_20261213.md。网页的 66 项功能含检索和反演，本轮未逐项重训。</p>""",
    )
    return f'<!doctype html><html lang="zh"><meta charset="utf-8"><title>MindSpec 网页预测复核</title><style>{STYLE}</style><body>{one}{two}</body></html>'


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--chromium", required=True)
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    dst = ROOT / ".runtime/precision" if args.smoke else RESULTS
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=args.chromium, args=["--disable-dev-shm-usage"]
        )
        page_obj = browser.new_page(viewport={"width": 794, "height": 2246})
        page_obj.set_content(render(args.smoke))
        page_obj.evaluate("document.fonts.ready")
        gaps = page_obj.evaluate(
            "Array.from(document.querySelectorAll('footer')).map(f=>f.getBoundingClientRect().top-f.previousElementSibling.getBoundingClientRect().bottom)"
        )
        print("footer gaps", gaps)
        page_obj.screenshot(path=ROOT / ".runtime/precision/brief.png", full_page=True)
        assert min(gaps) > 12
        page_obj.pdf(
            path=dst / "precision_brief_zh.pdf",
            print_background=True,
            prefer_css_page_size=True,
        )
        browser.close()
