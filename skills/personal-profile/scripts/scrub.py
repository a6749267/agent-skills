# -*- coding: utf-8 -*-
"""scrub.py — 语料脱敏（默认开启，无依赖）。

原则：画像里出现的每一句话都可能被贴进聊天窗口、截图、视频。
所以**在抽取阶段就脱敏**，不留到发布前再处理。

默认屏蔽：邮箱 / 手机号 / URL / 绝对路径 / 6 位以上连续数字。
可用 --extra 追加要屏蔽的词（比如公司名、客户名）。
"""
import re

_PATTERNS = [
    (re.compile(r"[\w.\-+]+@[\w\-]+\.[A-Za-z]{2,}"), "<EMAIL>"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "<PHONE>"),
    (re.compile(r"https?://[^\s，。；）)]+"), "<URL>"),
    (re.compile(r"(?<![\w/])/(?:Users|home|Volumes|mnt|opt|srv|data)/[^\s'\"，。；]*"), "<PATH>"),
    (re.compile(r"(?<!\d)\d{6,}(?!\d)"), "<NUM>"),
]


def scrub(text, extra=()):
    if not text:
        return ""
    out = text
    for pat, rep in _PATTERNS:
        out = pat.sub(rep, out)
    for term in extra:
        if term:
            out = out.replace(term, "<HIDDEN>")
    return out


def scrub_terms(text):
    """返回 text 里被脱敏命中的类型，用于自检。"""
    hits = []
    for pat, rep in _PATTERNS:
        if pat.search(text or ""):
            hits.append(rep.strip("<>"))
    return hits
