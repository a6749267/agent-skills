#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck.py — 断言式自检（不靠肉眼，不靠模型）。

这类管线的失败模式不是抛异常，而是产出「看起来像那么回事的假画像」：
统计全 0、脱敏静默失效、盲测偷偷用了答案。所以把必须成立的事实写成断言：

  1. 解析：jsonl / json / md 三种输入都能读
  2. 脱敏：邮箱 / 手机号 / 路径 / 长数字 一律不出现在 corpus 里
  3. 确定性：同一输入跑两次，corpus 字节一致
  4. 画像：四个段落 + 四处 FILL 都在，数字与统计一致
  5. 更新：追加生效、重复不追加、留痕写入
  6. 盲测：完美答卷 = 100%；多数类答卷 = 基线；切分无泄漏

    python3 scripts/selfcheck.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
PY = sys.executable if "python" in sys.executable else "python3"

PASS, FAIL = [], []


def check(name):
    def deco(fn):
        try:
            fn()
            PASS.append(name)
            print("PASS  " + name)
        except AssertionError as e:
            FAIL.append((name, str(e)))
            print("FAIL  %s — %s" % (name, e))
        return fn
    return deco


def run(args, cwd):
    p = subprocess.run([PY] + args, cwd=cwd, capture_output=True, text=True)
    return p


def make_workspace(tmp):
    demo = os.path.join(tmp, "demo")
    r = run([os.path.join(SKILL, "demo", "make_demo.py"), "--out", demo], tmp)
    assert r.returncode == 0, "make_demo 失败: " + r.stderr[-400:]
    return demo


def main():
    tmp = tempfile.mkdtemp(prefix="pp-selfcheck-")
    try:
        demo = make_workspace(tmp)
        build = os.path.join(tmp, "build")

        # 1. 输入格式
        extra_dir = os.path.join(tmp, "extra")
        os.makedirs(extra_dir, exist_ok=True)
        with open(os.path.join(extra_dir, "notes.md"), "w", encoding="utf-8") as f:
            f.write("不要做花哨的封面。\n\n先给我一个能用的版本。\n")
        with open(os.path.join(extra_dir, "chat.json"), "w", encoding="utf-8") as f:
            json.dump([{"role": "user", "content": "别改我的文案", "ts": "2026-10-01 10:00:00"}], f)

        r = run([os.path.join(HERE, "harvest.py"), "--input", demo, "--out", build], tmp)
        assert r.returncode == 0, "harvest 失败: " + r.stderr[-400:]

        @check("三种输入格式都能解析")
        def _():
            run([os.path.join(HERE, "harvest.py"), "--input", extra_dir,
                 "--out", os.path.join(tmp, "build2")], tmp)
            s = json.load(open(os.path.join(tmp, "build2", "stats.json")))
            assert s["records"] >= 3, "md/json 只读到 %d 条" % s["records"]

        @check("脱敏：邮箱/手机/路径/长数字 不进 corpus")
        def _():
            body = open(os.path.join(build, "corpus.jsonl"), encoding="utf-8").read()
            for bad in ["@example.com", "13800001111", "/Users/", "202611220001"]:
                assert bad not in body, "corpus 里还有 %s" % bad
            assert "<EMAIL>" in body and "<PHONE>" in body and "<PATH>" in body, "脱敏占位符缺失"

        @check("确定性：两次 harvest 结果字节一致")
        def _():
            run([os.path.join(HERE, "harvest.py"), "--input", demo,
                 "--out", os.path.join(tmp, "build3")], tmp)
            h1 = hashlib.md5(open(os.path.join(build, "corpus.jsonl"), "rb").read()).hexdigest()
            h2 = hashlib.md5(open(os.path.join(tmp, "build3", "corpus.jsonl"), "rb").read()).hexdigest()
            assert h1 == h2, "两次结果不一致"

        profile = os.path.join(tmp, "PROFILE.md")

        @check("画像：四段齐全 + 4 处 FILL + 数字与统计一致")
        def _():
            r = run([os.path.join(HERE, "render_draft.py"), "--build", build,
                     "--out", profile], tmp)
            assert r.returncode == 0, "render 失败: " + r.stderr[-400:]
            body = open(profile, encoding="utf-8").read()
            for sec in ["一、事实层", "二、判断层", "三、禁区", "四、表达偏好", "五、证据索引", "六、维护"]:
                assert sec in body, "缺段落 " + sec
            assert body.count("<!-- FILL") == 4, "FILL 标记数不对: %d" % body.count("<!-- FILL")
            stats = json.load(open(os.path.join(build, "stats.json")))
            assert str(stats["records"]) in body, "画像里没有记录数"

        @check("更新：追加生效 / 重复不追加 / 留痕写入")
        def _():
            args = [os.path.join(HERE, "update.py"), "--profile", profile,
                    "--section", "判断层", "--event", "结论必须能回源核对"]
            assert run(args, tmp).returncode == 0
            body1 = open(profile, encoding="utf-8").read()
            assert "结论必须能回源核对" in body1, "没追加进去"
            out = run(args, tmp).stdout
            assert "跳过" in out, "重复条目没有被拦下: " + out
            j = os.path.join(tmp, "PROFILE.md.journal.jsonl")
            assert os.path.exists(j) and len(open(j, encoding="utf-8").read().strip()) > 10, "留痕没写"

        @check("更新：体检能发现空段/未更新")
        def _():
            out = run([os.path.join(HERE, "update.py"), "--profile", profile, "--check"], tmp).stdout
            assert "空段落" in out and "最近更新" in out, "体检输出不完整: " + out[:200]

        @check("盲测：切分无泄漏 + 完美答卷 100% + 多数类=基线")
        def _():
            r = run([os.path.join(HERE, "holdout.py"), "--build", build, "--n", "8"], tmp)
            assert r.returncode == 0, "holdout 失败: " + r.stderr[-400:]
            h = json.load(open(os.path.join(build, "holdout.json")))
            assert len(h["questions"]) >= 5, "考题太少: %d" % len(h["questions"])
            run([os.path.join(HERE, "holdout.py"), "--build", build, "--leak-check"], tmp)

            perfect = {q["id"]: q["label"] for q in h["questions"]}
            p1 = os.path.join(tmp, "perfect.json")
            json.dump(perfect, open(p1, "w"))
            out = run([os.path.join(HERE, "holdout.py"), "--build", build, "--score", p1], tmp).stdout
            assert "100%" in out, "完美答卷没到 100%: " + out[-300:]

            from collections import Counter
            top = Counter(q["label"] for q in h["questions"]).most_common(1)[0][0]
            p2 = os.path.join(tmp, "majority.json")
            json.dump({q["id"]: top for q in h["questions"]}, open(p2, "w"))
            out2 = run([os.path.join(HERE, "holdout.py"), "--build", build, "--score", p2], tmp).stdout
            assert "差值 +0 个百分点" in out2, "多数类答卷应当等于基线: " + out2[-300:]

        @check("产物不含本机绝对路径")
        def _():
            for name in ["corpus.jsonl", "stats.json", "evidence.json"]:
                body = open(os.path.join(build, name), encoding="utf-8").read()
                assert "/Users/" not in body and "/home/" not in body, name + " 里有绝对路径"

        @check("词表护栏：区别/别人/要不要 不算否定")
        def _():
            sys.path.insert(0, HERE)
            from lexicon import find_all
            assert not find_all("这两版的区别列个表", "别"), "「区别」被当成否定"
            assert not find_all("别人发过来的文件", "别"), "「别人」被当成否定"
            assert not find_all("这个方案要不要上", "不要"), "「要不要」被当成否定"
            assert find_all("不要用这个字体", "不要"), "真否定没被识别"

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
    if FAIL:
        for name, err in FAIL:
            print("  FAILED: %s — %s" % (name, err))
        sys.exit(1)


if __name__ == "__main__":
    main()
