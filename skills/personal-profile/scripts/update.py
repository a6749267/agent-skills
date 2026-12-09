#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""update.py — 画像的「更新层」：追加、去重、过期体检。

画像一次性写完必然过期。这个脚本负责三件事：
  1) 追加一条观察（带日期、带来源、写入 journal 留痕）
  2) 去重（相似度 ≥0.85 视为已有，不再重复写）
  3) 体检：多久没更新 / 哪些段还是空的

用法：
  python3 scripts/update.py --profile PROFILE.md --section 判断层 \
      --event "他说过：结论必须能回源核对，不能只说'应该没问题'"
  python3 scripts/update.py --profile PROFILE.md --check
"""
import argparse
import difflib
import json
import os
import re
import sys
from datetime import datetime

SECTIONS = {
    "事实层": ("事实层", "一、事实层"),
    "判断层": ("判断层", "二、判断层"),
    "禁区": ("禁区", "三、禁区"),
    "表达偏好": ("表达偏好", "四、表达偏好"),
}
PLACEHOLDER = "（待填写）"
STALE_DAYS = 90


def find_section_bounds(lines, title_keyword):
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith("## ") and title_keyword in ln:
            start = i
            break
    if start is None:
        return None, None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    return start, end


def existing_bullets(lines, start, end):
    out = []
    for ln in lines[start:end]:
        m = re.match(r"^\s*[-*]\s+(.+)$", ln)
        if m:
            out.append(m.group(1).strip())
    return out


def similarity(a, b):
    a = re.sub(r"^[（(]\d{4}-\d{2}-\d{2}[）)]\s*", "", a)
    b = re.sub(r"^[（(]\d{4}-\d{2}-\d{2}[）)]\s*", "", b)
    return difflib.SequenceMatcher(None, a, b).ratio()


def main():
    ap = argparse.ArgumentParser(description="追加 / 体检")
    ap.add_argument("--profile", default="PROFILE.md")
    ap.add_argument("--section", help="事实层 / 判断层 / 禁区 / 表达偏好")
    ap.add_argument("--event", help="要记下来的一句话")
    ap.add_argument("--journal", help="留痕文件（默认 <profile>.journal.jsonl）")
    ap.add_argument("--check", action="store_true", help="只做体检，不写入")
    args = ap.parse_args()

    if not os.path.exists(args.profile):
        sys.exit("找不到 %s" % args.profile)
    with open(args.profile, "r", encoding="utf-8") as f:
        text = f.read()
    lines = text.split("\n")

    if args.check or not (args.section and args.event):
        report = []
        m = re.search(r"最近更新：(\d{4}-\d{2}-\d{2})", text)
        if m:
            days = (datetime.now() - datetime.strptime(m.group(1), "%Y-%m-%d")).days
            report.append("最近更新：%s（%d 天前）" % (m.group(1), days))
            if days > STALE_DAYS:
                report.append("⚠ 超过 %d 天没更新 —— 画像可能已经在描述一个旧的人" % STALE_DAYS)
        else:
            report.append("⚠ 找不到「最近更新」行")
        report.append("空段落（还是「（待填写）」）：%d 处" % text.count(PLACEHOLDER))
        report.append("未完成的 FILL 标记：%d 处" % text.count("<!-- FILL"))
        for key, (_, title) in SECTIONS.items():
            s, e = find_section_bounds(lines, title)
            n = len(existing_bullets(lines, s, e)) if s is not None else 0
            report.append("  %-6s %d 条" % (key, n))
        print("\n".join(report))
        return

    if args.section not in SECTIONS:
        sys.exit("--section 只能是：%s" % " / ".join(SECTIONS))

    _, title = SECTIONS[args.section]
    start, end = find_section_bounds(lines, title)
    if start is None or end is None:
        sys.exit("画像里找不到段落「%s」，模板被改坏了？" % title)

    bullets = existing_bullets(lines, start, end)
    for b in bullets:
        if similarity(b, args.event) >= 0.85:
            print("已存在相似条目，跳过：%s" % b)
            return

    entry = "（%s）%s" % (datetime.now().strftime("%Y-%m-%d"), args.event.strip())
    insert_at = start + 1
    for i in range(end - 1, start, -1):
        if lines[i].strip():
            insert_at = i + 1
            break
    lines.insert(insert_at, "- " + entry)
    if insert_at + 1 <= len(lines) and PLACEHOLDER in "\n".join(lines[start:end]):
        while insert_at < len(lines) and lines[insert_at].strip().startswith("- " + PLACEHOLDER[:2]):
            lines.pop(insert_at)
            break

    out = "\n".join(lines)
    out = re.sub(r"最近更新：\d{4}-\d{2}-\d{2}",
                 "最近更新：" + datetime.now().strftime("%Y-%m-%d"), out)
    with open(args.profile, "w", encoding="utf-8") as f:
        f.write(out)

    journal = args.journal or (args.profile + ".journal.jsonl")
    with open(journal, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                            "section": args.section, "event": args.event.strip()},
                           ensure_ascii=False) + "\n")
    print("已追加到「%s」：%s" % (args.section, entry))


if __name__ == "__main__":
    main()
