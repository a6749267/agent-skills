#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""harvest.py — 把聊天记录 / 笔记抽成「可统计的行为证据」。

只用标准库。输入支持：
  *.jsonl   {"role": "user", "content": "...", "ts": 1730000000}
  *.json    [ {...}, ... ]  或  {"messages": [...]}
  *.md/*.txt  纯文本 → 按空行切段，每段当成一条「笔记」

输出（默认 build/）：
  corpus.jsonl   规范化记录（默认已脱敏，只留 user 侧）
  stats.json     体量 / 时间跨度 / 月度分布 / 去重统计
  evidence.json  行为词表命中 + 语境片段 + 否定对象候选

为什么先做统计再做画像：人是会自我美化的，统计不会。
"""
import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scrub import scrub  # noqa: E402
from lexicon import LEXICONS, find_all  # noqa: E402

USER_ROLES = {"user", "human", "me", "self", "owner", "我", "本人"}
MAX_LEN = 4000          # 超长多半是粘贴进来的整段文档，会淹没统计
SPLIT_PUNCT = re.compile(r"[，。！？；\n\r、,.!?;]")


def looks_pasted(text):
    """识别「粘贴进来的规范/表格/代码」，而不是自然对话。

    真实语料里这类内容占比很高（把自己写的 prompt、表格、报错整段贴进来），
    它们反映的是「他想要什么」，不是「他怎么反应」——
    混进行为统计会把「数字」这类词抬高几倍，画出来的画像会失真。
    """
    if len(text) > 1200:
        return True
    if re.search(r"(NUM>\s*\S|累计\s*[+-]?\d|^\s*-\s*\[[A-Za-z]\]|^[A-Z]{2,4}> )", text):
        return True          # 粘贴的行情表/清单，按行粘贴时每行都很短
    markers = ("```", "### ", "## ", "| ---", "|---|---", "第一步", "第二步", "- [")
    return sum(1 for m in markers if m in text) >= 3


def walk_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "build"]
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            yield os.path.join(dirpath, name)


def parse_ts(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        if v > 1e11:      # 毫秒
            v /= 1000.0
        return v
    s = str(value).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{9,14}", s):
        v = float(s)
        if v > 1e11:
            v /= 1000.0
        return v
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d",
                "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:len(fmt) + 2].strip(), fmt).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def read_jsonl(path):
    out = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("messages", "records", "conversations", "items"):
            if isinstance(data.get(key), list):
                return data[key]
    return []


def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            body = f.read()
    except OSError:
        return []
    parts = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    return [{"role": "user", "content": p, "ts": None, "note": True} for p in parts]


def normalize(rec):
    if not isinstance(rec, dict):
        return None
    role = str(rec.get("role") or rec.get("from") or rec.get("sender") or "").strip().lower()
    text = rec.get("content") or rec.get("text") or rec.get("message") or ""
    if isinstance(text, list):  # 多段 content
        text = " ".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in text)
    text = str(text).strip()
    if not text:
        return None
    ts = parse_ts(rec.get("ts") or rec.get("timestamp") or rec.get("time") or rec.get("date"))
    return {"role": role, "text": text, "ts": ts}


def clause_of(text, start, end, pad=18):
    left = max(0, start - pad)
    right = min(len(text), end + pad)
    seg = text[left:right]
    seg = SPLIT_PUNCT.split(seg)
    return max(seg, key=len).strip() if seg else text[start:end]


def harvest(input_dir, out_dir, keep_roles=None, extra=(), do_scrub=True):
    keep = keep_roles or USER_ROLES
    os.makedirs(out_dir, exist_ok=True)
    counts = Counter()
    corpus, seen = [], set()

    for path in walk_files(input_dir):
        ext = os.path.splitext(path)[1].lower()
        if ext == ".jsonl":
            recs = read_jsonl(path)
        elif ext == ".json":
            recs = read_json(path)
        elif ext in (".md", ".txt"):
            recs = read_text(path)
        else:
            counts["skipped_files"] += 1
            continue
        counts["files"] += 1
        rel = os.path.relpath(path, input_dir)
        for raw in recs:
            rec = normalize(raw)
            if not rec:
                counts["dropped_empty"] += 1
                continue
            if rec["role"] and rec["role"] not in keep:
                counts["dropped_role"] += 1
                continue
            if len(rec["text"]) > MAX_LEN:
                counts["dropped_toolong"] += 1
                continue
            if looks_pasted(rec["text"]):
                counts["dropped_paste"] += 1
                continue
            key = hashlib.sha1(re.sub(r"\s+", "", rec["text"]).encode("utf-8")).hexdigest()
            # 🚨 只对长文本去重：短句重复本身就是行为信号（"继续""好""做吧"重复 20 次
            #    说明他的确认习惯），去重会把最有信息量的那部分洗掉。
            if key in seen and len(rec["text"]) >= 30:
                counts["dropped_dup"] += 1
                continue
            seen.add(key)
            text = scrub(rec["text"], extra) if do_scrub else rec["text"]
            ids = key[:12]
            corpus.append({
                "id": ids,
                "ts": rec["ts"],
                "date": datetime.fromtimestamp(rec["ts"]).strftime("%Y-%m-%d") if rec["ts"] else None,
                "role": rec["role"],
                "text": text,
                "chars": len(text),
                "source": rel,
            })
            counts["kept"] += 1

    corpus.sort(key=lambda r: (r["ts"] is None, r["ts"] or 0, r["id"]))

    # ---------- stats ----------
    dated = [r["ts"] for r in corpus if r["ts"]]
    months = Counter(datetime.fromtimestamp(t).strftime("%Y-%m") for t in dated)
    stats = {
        "records": len(corpus),
        "chars": sum(r["chars"] for r in corpus),
        "first": datetime.fromtimestamp(min(dated)).strftime("%Y-%m-%d") if dated else None,
        "last": datetime.fromtimestamp(max(dated)).strftime("%Y-%m-%d") if dated else None,
        "undated": len(corpus) - len(dated),
        "by_month": dict(sorted(months.items())),
        "sources": len(set(r["source"] for r in corpus)),
        "counters": dict(counts),
        "scrubbed": bool(do_scrub),
    }

    # ---------- evidence ----------
    lex_stats, samples, objects = OrderedDict(), OrderedDict(), Counter()
    records_hit = Counter()
    seen_clause = set()
    for lex_id, (label, terms) in LEXICONS.items():
        total = 0
        for rec in corpus:
            hit_any = False
            for term in terms:
                for idx in find_all(rec["text"], term):
                    total += 1
                    hit_any = True
                    clause = clause_of(rec["text"], idx, idx + len(term))
                    clean = clause[:60]
                    if (len(samples.setdefault(lex_id, [])) < 8
                            and clean not in seen_clause):
                        seen_clause.add(clean)
                        samples[lex_id].append({"clause": clean, "date": rec["date"] or "?"})
                    if lex_id == "negation":
                        tail = rec["text"][idx + len(term):idx + len(term) + 14]
                        tail = SPLIT_PUNCT.split(tail)[0].strip(" 的了呢吧")
                        if 2 <= len(tail) <= 12:
                            objects[tail] += 1
            if hit_any:
                records_hit[lex_id] += 1
        lex_stats[lex_id] = {"label": label, "hits": total,
                             "records": records_hit.get(lex_id, 0)}

    evidence = {
        "generated_for": os.path.abspath(input_dir),
        "stats": stats,
        "lexicons": lex_stats,
        "samples": samples,
        "negation_objects": [{"term": t, "count": c} for t, c in objects.most_common(20) if c >= 2],
    }

    with open(os.path.join(out_dir, "corpus.jsonl"), "w", encoding="utf-8") as f:
        for rec in corpus:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(os.path.join(out_dir, "stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "evidence.json"), "w", encoding="utf-8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2)
    return stats, evidence


def main():
    ap = argparse.ArgumentParser(description="抽取可统计的行为证据")
    ap.add_argument("--input", required=True, help="聊天记录/笔记目录")
    ap.add_argument("--out", default="build", help="输出目录（默认 build/）")
    ap.add_argument("--roles", default="", help="额外视为「本人」的角色名，逗号分隔")
    ap.add_argument("--extra", default="", help="追加屏蔽词，逗号分隔（公司名/客户名等）")
    ap.add_argument("--no-scrub", action="store_true", help="关闭脱敏（不建议）")
    args = ap.parse_args()

    keep = set(USER_ROLES)
    for r in filter(None, (x.strip().lower() for x in args.roles.split(","))):
        keep.add(r)
    extra = [x.strip() for x in args.extra.split(",") if x.strip()]

    stats, ev = harvest(args.input, args.out, keep, extra, not args.no_scrub)
    print("记录 %d 条 / %d 字 / %s → %s" % (
        stats["records"], stats["chars"], stats["first"] or "无日期", stats["last"] or "无日期"))
    for lex_id, info in ev["lexicons"].items():
        if info["hits"]:
            print("  %-12s %s: %d 次 / %d 条" % (lex_id, info["label"], info["hits"], info["records"]))
    if ev["negation_objects"]:
        print("  禁区候选: " + ", ".join("%s(%d)" % (o["term"], o["count"]) for o in ev["negation_objects"][:6]))
    print("输出 → %s" % os.path.abspath(args.out))


if __name__ == "__main__":
    main()
