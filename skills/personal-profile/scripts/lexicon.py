# -*- coding: utf-8 -*-
"""lexicon.py — 词表与匹配规则的**唯一来源**。

统计（harvest）和标注（holdout）必须用同一套匹配规则，
否则会出现「统计说有 30 次否定，盲测却按 24 次切分」这种两边打架的情况。
历史上这类管线最常见的 bug 就是两处各写一份正则。
"""
import re

# 中文里最容易误伤的几个词，必须加护栏：
#   别  → 区别 / 特别 / 别人 / 告别
#   不要 → 要不要（选择疑问，不是否定）
_SPECIAL = {
    "别": r"(?<![区别分告类个性派])别(?![人处墅])",
    "不要": r"(?<!要)不要",
    "不用": r"(?<!可)不用",
}

NEG = ["不要", "别", "不许", "不行", "不能", "禁止", "千万别", "不用", "没必要", "不准"]
STRICT = ["验证", "复现", "回源", "实测", "证据", "对齐", "跑一遍", "对数", "核一下", "来源"]
SIMPLE = ["简洁", "简单点", "说人话", "别太长", "直接说", "少废话", "废话", "一句话"]
TASTE = ["花里胡哨", "难看", "太花", "土", "丑", "不够干净", "清爽", "干净"]
CORRECT = ["重做", "返工", "不对", "不是这样", "我说了", "又错", "改一下", "重新"]
NUMBERS = ["几个", "多少", "占比", "命中", "百分比", "%", "数据"]
AGREE = ["可以", "行", "好", "同意", "就这样", "没问题", "继续"]

LEXICONS = {
    "negation": ("否定/划红线", NEG),
    "verification": ("要证据", STRICT),
    "concision": ("要简短", SIMPLE),
    "taste": ("审美/口味", TASTE),
    "correction": ("纠错信号", CORRECT),
    "numbers": ("要数字", NUMBERS),
}

LABELS = ["否", "要更严", "要更简", "同意"]


def find_all(text, term):
    """返回 term 在 text 中的全部起点（对易误伤的词走正则护栏）。"""
    pat = _SPECIAL.get(term)
    if pat:
        return [m.start() for m in re.finditer(pat, text)]
    out, i = [], text.find(term)
    while i != -1:
        out.append(i)
        i = text.find(term, i + len(term))
    return out


def label_stance(text):
    """粗标注，四类；都不命中返回 None（不进考题）。优先级：否定 > 更严 > 更简 > 同意。"""
    if any(find_all(text, t) for t in NEG):
        return "否"
    if any(find_all(text, t) for t in STRICT):
        return "要更严"
    if any(find_all(text, t) for t in SIMPLE):
        return "要更简"
    if any(find_all(text, t) for t in AGREE):
        return "同意"
    return None
