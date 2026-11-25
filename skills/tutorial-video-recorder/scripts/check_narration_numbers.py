#!/usr/bin/env python3
"""从旁白文案里抠出所有数字，生成「待回源核对」清单。

背景(pitfalls I10): verify.py 只做像素 OCR，不判断数字对错。
旁白里的数字必须逐条回源核对 —— 往大了报 = 事实造假。

用法:
  python check_narration_numbers.py --script script_v3.json
  python check_narration_numbers.py --script script_v3.json --facts facts.json --strict

facts.json 格式: 语义标签 -> 真实值
  {"stars": 16952, "issues": 178, "lines": 20861, "days_ago": 2, "platforms": 9}

语义标签(从上下文关键词推断):
  stars / forks / issues / lines / days_ago / platforms / uploader_modules
  / http_status / contributors

退出码: 默认 0; 加 --strict 时, 有未核对项返回 1
"""
import argparse
import json
import re
import sys

CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
      "六": 6, "七": 7, "八": 8, "九": 9}

# 数字(含中文数字, 允许多/几表示约数) + 可选单位
NUM_RE = re.compile(
    r"([0-9]+(?:[.,][0-9]+)*|[零一二两三四五六七八九十百千万多几]+)"
    r"\s*(万|千|k|K)?\s*"
    r"(行|个|颗星|条|天前|天|次|块|元|倍|%|issues?|issue)?"
)

# 上下文关键词 -> 语义标签(按优先级从上到下)
SEMANTICS = [
    ("issue", "issues"),
    ("颗星", "stars"),
    ("星标", "stars"),
    ("star", "stars"),
    ("fork", "forks"),
    ("平台", "platforms"),
    ("上传模块", "uploader_modules"),
    ("模块", "uploader_modules"),
    ("代码", "lines"),
    ("行", "lines"),
    ("天前", "days_ago"),
    ("HTTP", "http_status"),
    ("贡献", "contributors"),
]


def cn_to_int(s):
    """中文数字 -> int。'一百多' -> 100, '几十' -> 10, '两万' -> 20000"""
    if not s:
        return None
    s = s.strip()
    if s.isdigit():
        return int(s.replace(",", ""))
    approx = ("多" in s) or ("几" in s)
    s = s.replace("多", "").replace("几", "")
    if not s:
        return None
    total, section, number = 0, 0, 0
    units = {"十": 10, "百": 100, "千": 1000, "万": 10000}
    for ch in s:
        if ch in CN:
            number = CN[ch]
        elif ch in units:
            section += (number or 1) * units[ch]
            number = 0
        else:
            return None
    total += section + number
    return total or None


def semantic_of(text, start, end, unit):
    """就近原则推断语义。

    优先级: 正则捕获的单位 > 数字紧跟其后的词 > 数字紧邻的前文。
    """
    after = text[end:end + 8]
    before = text[max(0, start - 8):start]

    # 0) 正则捕获的单位(最强)
    if unit == "颗星":
        return "stars"
    if unit in ("issues", "issue"):
        return "issues"
    if unit == "天前":
        return "days_ago"

    # 1) 数字紧跟其后的词组
    for kw, tag in AFTER_SEMANTICS:
        if after.startswith(kw) or kw in after[:4]:
            return tag
    # 2) 数字紧邻的前文
    for kw, tag in BEFORE_SEMANTICS:
        if kw in before[-5:]:
            return tag
    return ""


# 数字**之后**的词 → 语义(强信号)
AFTER_SEMANTICS = [
    ("颗星", "stars"),
    ("星标", "stars"),
    ("issue", "issues"),
    ("issues", "issues"),
    ("天前", "days_ago"),
    ("个平台", "platforms"),
    ("个上传模块", "uploader_modules"),
    ("个模块", "uploader_modules"),
    ("行Python", "lines"),
    ("行代码", None),      # '改一行代码' 是动作, 不是代码量 → 不算事实
    ("行Python代码", "lines"),
]

# 数字**之前**的词 → 语义(弱信号, 只在没有 AFTER 命中时用)
BEFORE_SEMANTICS = [
    ("HTTP", "http_status"),
    ("贡献", "contributors"),
]

# 数字前面最近的主体名 → 该主体的 star 数事实键
# 视频里常同时出现多个仓库, 数字归属于**前面最近提到的主体**
SUBJECT_FACTS = [
    ("omnipost", "omnipost_stars"),
    ("social-auto-upload", "stars"),
]


def subject_of(text, start, seg_override=None):
    """找数字**前面最近**的主体名(仓库/项目)。

    处理回指: 「刚才那个一万七千颗星的仓库」里的「那个」指代**前面提到过的**
    另一个主体(social-auto-upload), 而非最近的主体(omnipost)。
    跨段回指无法在段内解决 → 用段级覆盖(--segment-facts)指定事实键。
    返回 (名字, facts键) 或 (None, None)
    """
    before = text[max(0, start - 40):start]
    # 回指词: 出现在主体名和数字之间 → 该数字指向**前面提到过的**主体
    has_anaphora = any(w in before for w in ("刚才那个", "那个", "另一个", "上面那个"))
    if has_anaphora:
        # 段级覆盖最准(人工指定跨段回指的对象)
        if seg_override:
            return seg_override[0], seg_override[1]
        # 回指: 用**最靠前**(离数字最远)的主体
        cands = [(before.find(name), name, key)
                 for name, key in SUBJECT_FACTS if before.find(name) >= 0]
        if cands:
            cands.sort()
            return cands[0][1], cands[0][2]
        return None, None
    # 正常: 用**最近**的主体
    best = None
    for name, key in SUBJECT_FACTS:
        pos = before.rfind(name)
        if pos >= 0 and (best is None or pos > best[0]):
            best = (pos, name, key)
    if best:
        return best[1], best[2]
    # 没有就近主体, 但段级覆盖给了默认
    if seg_override:
        return seg_override[0], seg_override[1]
    return None, None


def extract_nums(text, seg_override=None):
    """返回 [(原文片段, 数值, 语义标签, 主体facts键)]，只保留有语义标签的断言型数字"""
    out = []
    for m in NUM_RE.finditer(text or ""):
        raw = m.group(0).strip()
        if not raw:
            continue
        val = None
        if m.group(1).isdigit() or re.match(r"^[0-9]+[.,][0-9]+$", m.group(1)):
            try:
                v = float(m.group(1).replace(",", ""))
                u = m.group(2)
                if u == "万":
                    v *= 10000
                elif u == "千":
                    v *= 1000
                elif u in ("k", "K"):
                    v *= 1000
                val = int(v) if v == int(v) else v
            except ValueError:
                pass
        else:
            val = cn_to_int(m.group(1))
        sem = semantic_of(text, m.start(), m.end(), m.group(3) or "")
        if not sem or val is None:
            continue
        # 主体归属: 只对 star 类数字生效
        subj_key = None
        if sem == "stars":
            _, subj_key = subject_of(text, m.start(), seg_override)
        out.append((raw, val, sem, subj_key))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True, help="script.json / project.json")
    ap.add_argument("--facts", help="可选: 真实值 JSON (语义标签 -> 真实值)")
    ap.add_argument("--segment-facts", help="可选: 段级覆盖 JSON, 形如 {\"7\": {\"stars\": \"stars\"}}")
    ap.add_argument("--strict", action="store_true", help="有未核对项时退出码 1")
    args = ap.parse_args()

    with open(args.script, encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict) and "segments" in data:
        segs = data["segments"]
    elif isinstance(data, dict):
        keys = [k for k in data.keys() if k.isdigit()]
        segs = [data[k] for k in sorted(keys, key=int)]
    else:
        segs = data

    facts = {}
    if args.facts:
        with open(args.facts, encoding="utf-8") as f:
            facts = json.load(f)

    seg_facts = {}
    if args.segment_facts:
        with open(args.segment_facts, encoding="utf-8") as f:
            seg_facts = json.load(f)

    print("=" * 74)
    print("旁白数字核对清单 —— 每个数字都要有源头(pitfalls I10)")
    print("=" * 74)

    bad = 0
    total = 0
    for i, seg in enumerate(segs):
        text = seg.get("text") or seg.get("narration") or ""
        title = seg.get("title") or f"seg{i}"
        seg_override = seg_facts.get(str(i), {}).get("stars")
        if seg_override and isinstance(seg_override, str):
            seg_override = (seg_override, seg_override)
        nums = extract_nums(text, seg_override)
        if not nums:
            continue
        print(f"\n【段{i}】{title}")
        for raw, val, sem, subj_key in nums:
            total += 1
            # 主体归属优先: 数字归属于前面最近提到的仓库
            fact_key = subj_key or sem
            real = facts.get(fact_key)
            if real is None:
                tag = f"  ❓ 无事实源({fact_key})"
                bad += 1
            else:
                diff = abs(val - real) / max(abs(real), 1)
                if diff <= 0.20:
                    who = f"[{subj_key}]" if subj_key else f"[{sem}]"
                    tag = f"  ✅ {who}={real} (偏差 {diff*100:.0f}%)"
                else:
                    tag = f"  ❌ 说 {val} / 实际 {real} (偏差 {diff*100:.0f}%)"
                    bad += 1
            print(f"   {raw!r:<18} = {val:<8} {tag}")

    print("\n" + "=" * 74)
    if facts:
        ok = total - bad
        print(f"共 {total} 个断言型数字: {ok} 个已对上源头, {bad} 个需处理")
        if bad:
            print("❌ 有数字与源头不符 —— 必须改文案或改 facts(不能靠'差不多就行'放过)")
    else:
        print(f"共 {total} 个断言型数字(未提供 facts, 全部需人工核对)")
        print("用法: --facts facts.json 提供真实值后自动比对")
    print("⚠️  方向自查: 若旁白数字系统性 > 真实值 → 全部重查(pitfalls I10)。")
    print("⚠️  verify.py 通过 ≠ 数字属实 —— 它只做像素 OCR。")
    print("=" * 74)
    return 1 if (args.strict and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
