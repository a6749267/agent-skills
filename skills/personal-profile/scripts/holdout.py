#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""holdout.py — 留出法盲测：这份画像到底准不准。

做法（关键：不许偷看答案）：
  1. 按时间切：早的记录 = 训练（用来做画像），晚的记录 = 考题
  2. 从考题期里挑 N 条「有明确态度」的发言，把内容给出，**不给结论**
  3. 被测模型只拿 PROFILE.md + 题目，预测他会怎么回（五选一）
  4. 对答案，算命中率，并和「永远猜最常见那一类」的基线比

基线是这套设计的良心：命中率 60% 而基线 55% = 等于没读懂，
只有明显高于基线才算真有用。

用法：
  python3 scripts/holdout.py --build build --n 8 --out build/holdout.json
  python3 scripts/holdout.py --build build --score predictions.json
  python3 scripts/holdout.py --build build --leak-check
"""
import argparse
import json
import os
import random
import re
import sys
from collections import Counter
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lexicon import LABELS, label_stance  # noqa: E402


def load_jsonl(path):
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def build(build_dir, n, split, seed):
    corpus = load_jsonl(os.path.join(build_dir, "corpus.jsonl"))
    dated = [r for r in corpus if r.get("ts")]
    if len(dated) < 20:
        sys.exit("有日期的记录太少（%d 条），盲测没有意义" % len(dated))
    dated.sort(key=lambda r: r["ts"])
    if split:
        cut = datetime.strptime(split, "%Y-%m-%d").timestamp()
    else:
        cut = dated[int(len(dated) * 0.8)]["ts"]
    train = [r for r in dated if r["ts"] < cut]
    test = [r for r in dated if r["ts"] >= cut]
    pool, seen_text = [], set()
    for r in test:
        lab = label_stance(r["text"])
        if not lab or not (6 <= len(r["text"]) <= 240):
            continue
        if "<URL>" in r["text"] or "<PATH>" in r["text"]:
            continue                      # 粘贴的链接/路径，不是他的判断
        key = re.sub(r"\s+", "", r["text"])
        if key in seen_text:
            continue                      # 同一句话重复出现，只当一道题
        seen_text.add(key)
        pool.append({"id": r["id"], "date": r["date"], "text": r["text"], "label": lab})
    if len(pool) < n:
        n = len(pool)
    random.Random(seed).shuffle(pool)
    questions = pool[:n]
    payload = {
        "split": datetime.fromtimestamp(cut).strftime("%Y-%m-%d"),
        "n_train": len(train),
        "n_test": len(test),
        "labels": LABELS,
        "questions": questions,
        "instruction": ("只依据 PROFILE.md 判断这个人会怎么回应。每题从 %s 中选一个，"
                        "输出 JSON: {\"id\": \"标签\"}" % " / ".join(LABELS)),
    }
    out = os.path.join(build_dir, "holdout.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("考题 %d 道（split=%s，训练 %d / 测试 %d）→ %s"
          % (len(questions), payload["split"], len(train), len(test), out))
    for q in questions:
        print("  [%s] %s" % (q["date"], q["text"][:60]))
    return payload


def score(build_dir, pred_path):
    with open(os.path.join(build_dir, "holdout.json"), "r", encoding="utf-8") as f:
        h = json.load(f)
    with open(pred_path, "r", encoding="utf-8") as f:
        pred = json.load(f)
    if isinstance(pred, dict) and "predictions" in pred:
        pred = pred["predictions"]
    key = {q["id"]: q["label"] for q in h["questions"]}

    hit = 0
    rows = []
    for q in h["questions"]:
        p = str(pred.get(q["id"], "")).strip()
        ok = (p == q["label"])
        hit += 1 if ok else 0
        rows.append((q["id"], q["label"], p or "(未答)", "O" if ok else "X"))
    n = max(1, len(h["questions"]))
    majority = Counter(key.values()).most_common(1)[0]
    base = majority[1] / n

    print("| 题目 | 真实 | 预测 | |")
    print("|---|---|---|---|")
    for r in rows:
        print("| %s | %s | %s | %s |" % r)
    print("\n命中 %d/%d = %.0f%%" % (hit, n, hit / n * 100))
    print("基线（永远猜「%s」）= %.0f%%" % (majority[0], base * 100))
    lift = hit / n - base
    verdict = "高于基线，画像有信息量" if lift >= 0.2 else (
        "约等于基线 —— 这份画像还没解释这个人" if abs(lift) < 0.2 else "低于基线，画像有误导")
    print("差值 %+.0f 个百分点 —— %s" % (lift * 100, verdict))
    return hit, n, base


def leak_check(build_dir):
    with open(os.path.join(build_dir, "holdout.json"), "r", encoding="utf-8") as f:
        h = json.load(f)
    corpus = load_jsonl(os.path.join(build_dir, "corpus.jsonl"))
    train_text = " ".join(r["text"] for r in corpus
                          if r.get("ts") and r.get("date") and r["date"] < h["split"])
    bad = 0
    for q in h["questions"]:
        grams = {q["text"][i:i + 8] for i in range(0, max(1, len(q["text"]) - 7))}
        hits = [g for g in grams if g in train_text]
        if hits:
            bad += 1
            print("⚠ 考题 %s 与训练集有重叠片段：%s" % (q["id"], hits[:3]))
    print("切分泄漏检查：%d/%d 道题有重叠" % (bad, len(h["questions"])))
    return bad


def main():
    ap = argparse.ArgumentParser(description="留出法盲测")
    ap.add_argument("--build", default="build")
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--split", help="切分日期 YYYY-MM-DD（默认后 20%%）")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", help="（兼容参数，实际写到 build/holdout.json）")
    ap.add_argument("--score", help="用 predictions.json 打分")
    ap.add_argument("--leak-check", action="store_true")
    args = ap.parse_args()
    if args.score:
        score(args.build, args.score)
    elif args.leak_check:
        sys.exit(1 if leak_check(args.build) else 0)
    else:
        build(args.build, args.n, args.split, args.seed)


if __name__ == "__main__":
    main()
