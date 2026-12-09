#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_draft.py — 把统计结果渲染成 PROFILE.md 草稿（带 FILL 标记）。

这一步不产出「最终画像」：它产出的是**骨架 + 数字**，
判断层的句子由 agent 按 references/method.md 的依据写进去。
好处是管线能端到端跑通、能被自检，不依赖任何模型在场。
"""
import argparse
import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "..", "assets", "profile.template.md")


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description="渲染画像草稿")
    ap.add_argument("--build", default="build", help="harvest.py 的输出目录")
    ap.add_argument("--out", default="PROFILE.md")
    ap.add_argument("--template", default=TEMPLATE)
    args = ap.parse_args()

    stats_p = os.path.join(args.build, "stats.json")
    evid_p = os.path.join(args.build, "evidence.json")
    if not (os.path.exists(stats_p) and os.path.exists(evid_p)):
        sys.exit("缺 %s 或 %s —— 先跑 scripts/harvest.py" % (stats_p, evid_p))
    stats, ev = load(stats_p), load(evid_p)
    lex = ev["lexicons"]

    def line(lex_id, hint):
        info = lex.get(lex_id) or {}
        if not info.get("hits"):
            return "> - （语料里没有这类信号，先别写）"
        return ("> - %s：%d 次 / %d 条（%s）—— %s"
                % (info["label"], info["hits"], info["records"], lex_id, hint))

    judge = "\n".join([
        "> 自动线索（**必须改写**成「他先问什么 / 什么算通过 / 什么会被打回」，数字照抄，句子别照抄）：",
        line("verification", "给定结论他会先要验证路径"),
        line("numbers", "他要求用数字说话"),
        line("correction", "他会直接打回重做"),
    ])
    forbid = "\n".join([
        "> 自动线索（**必须改写**成「不要做 X」，业务名词一律不要写进来）：",
        line("negation", "否定句式占主导，先划红线再谈方案"),
    ])
    if ev.get("negation_objects"):
        forbid += "\n> - 高频禁区对象（自动抽取，逐个确认真假后改写）：" + "、".join(
            "%s(%d)" % (o["term"], o["count"]) for o in ev["negation_objects"][:8])
    style = "\n".join([
        "> 自动线索（**必须改写**成可执行要求：长度 / 术语密度 / 格式）：",
        line("concision", "篇幅与废话容忍度"),
        line("taste", "版式与命名的硬约束"),
    ])

    rows = ["| 维度 | 命中次数 | 涉及记录数 |", "|---|---|---|"]
    for lex_id, info in lex.items():
        rows.append("| %s | %d | %d |" % (info["label"], info["hits"], info["records"]))
    table = "\n".join(rows)

    sample_lines = []
    for lex_id, items in (ev.get("samples") or {}).items():
        if not items:
            continue
        sample_lines.append("**%s**" % lex.get(lex_id, {}).get("label", lex_id))
        for s in items[:3]:
            sample_lines.append("- （%s）%s" % (s.get("date", "?"), s.get("clause", "")))
    samples = "\n".join(sample_lines) or "- （无）"

    span = "%s → %s" % (stats.get("first") or "?", stats.get("last") or "?")
    with open(args.template, "r", encoding="utf-8") as f:
        body = f.read()
    out = (body
           .replace("{{DATE}}", datetime.now().strftime("%Y-%m-%d"))
           .replace("{{RECORDS}}", str(stats.get("records", 0)))
           .replace("{{CHARS}}", str(stats.get("chars", 0)))
           .replace("{{SPAN}}", span)
           .replace("{{JUDGE_LINES}}", judge)
           .replace("{{FORBID_LINES}}", forbid)
           .replace("{{STYLE_LINES}}", style)
           .replace("{{EVIDENCE_TABLE}}", table)
           .replace("{{EVIDENCE_SAMPLES}}", samples))

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(out)
    print("草稿 → %s（%d 字）" % (os.path.abspath(args.out), len(out)))
    print("下一步：按 references/method.md 把 4 处 FILL 写成判断，别留「待填写」。")


if __name__ == "__main__":
    main()
