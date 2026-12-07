#!/usr/bin/env python3
"""kb_selfcheck —— 多 agent 知识库自检（框架无关，只用标准库）。

回答一个问题：**这套知识库现在是不是真的按域分开了、真的搜得到、真的没写满？**

    python kb_selfcheck.py --config kb.config.json
    python kb_selfcheck.py --selftest        # 造合成样例跑断言（含阴性对照）
    python kb_selfcheck.py --strict          # 把"跳过"也算失败

检查项
  ① 笔记库      notes_root 存在、md 数量
  ② 记忆容量    每个 agent 的常驻层文件字数 vs 上限
  ③ 分域隔离    按 exclude 名单算每个 agent 看得见哪些顶层目录 → 泄漏 / 漏排 / 死名单
  ④ exclude 语法  不支持 `!` 例外、不写绝对路径
  ⑤ 插件分布    声明了 plugin_dirs 时，检查插件是不是装到了对的 agent
  ⑥ 检索可用    配了 retrieval.cli 时，跑中文探针，必须命中
  ⑦ 索引规模    配了 retrieval.stats_cmd 时，报告页数/块数

配置见 assets/kb.config.template.json。所有"会变的东西"都在配置里，脚本不写死任何
框架的目录布局 —— 路径靠 agentenv 的优先级链解析。
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import agentenv  # noqa: E402

OK, WARN, BAD, SKIP = "✅", "⚠️ ", "❌", "⏭ "


class Skip(Exception):
    """环境相关的检查：前置条件缺失时跳过（--strict 下算失败）。"""


def _match_top(pat: str, tops: set[str]) -> set[str]:
    """exclude 的**第一段**按 fnmatch 匹配顶层目录（与真实实现一致：纯通配，无 `!` 例外）。"""
    head = pat.split("/")[0]
    return {t for t in tops if fnmatch.fnmatch(t, head)}


def _visible_dirs(notes_root: pathlib.Path, excludes: list[str]) -> set[str]:
    """一个 agent 看得见的顶层目录 = 笔记库顶层目录 − exclude 命中的。"""
    tops = {p.name for p in notes_root.iterdir() if p.is_dir() and not p.name.startswith(".")}
    hidden: set[str] = set()
    for pat in excludes:
        hidden |= _match_top(pat, tops)
    return tops - hidden


def check_notes(cfg) -> None:
    root = agentenv.expand(cfg["notes_root"])
    if not root.is_dir():
        raise Skip(f"notes_root 不存在: {root}")
    n = sum(1 for _ in root.rglob("*.md"))
    print(f"{OK} ① 笔记库 {root} —— {n} 篇 md")
    if n == 0:
        print(f"{WARN} ① 笔记库是空的，检索层等于没有")


def check_memory(cfg) -> list[str]:
    problems = []
    limits = cfg.get("char_limits", {})
    for ag in cfg["agents"]:
        for key in ("memory_file", "user_file"):
            f = ag.get(key)
            if not f:
                continue
            p = agentenv.expand(f)
            if not p.is_file():
                print(f"{WARN} ② {ag['name']} 的 {key} 不存在: {p}")
                continue
            n = len(p.read_text(encoding="utf-8", errors="replace"))
            lim = ag.get("char_limits", {}).get(key) or limits.get(key)
            if lim and n >= lim:
                problems.append(f"{ag['name']}.{key} {n}/{lim} 已满")
                print(f"{BAD} ② {ag['name']} {key}: {n}/{lim} 字 —— 已满，新事实写不进去")
            else:
                print(f"{OK} ② {ag['name']} {key}: {n}/{lim or '?'} 字")
    return problems


def check_isolation(cfg) -> list[str]:
    """③ 分域：泄漏（看到别人的域）/ 漏排（自己的域被排掉）/ 死名单（排了不存在的东西）。"""
    problems = []
    root = agentenv.expand(cfg["notes_root"])
    if not root.is_dir():
        raise Skip(f"notes_root 不存在: {root}")
    domains: dict[str, str] = cfg.get("domains", {})
    tops = {p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")}
    for ag in cfg["agents"]:
        excl = ag.get("exclude", [])
        vis = _visible_dirs(root, excl)
        leaks = sorted(d for d in vis if domains.get(d) and domains[d] != ag["name"])
        missing = sorted(d for d, owner in domains.items()
                         if owner == ag["name"] and d in tops and d not in vis)
        for d in leaks:
            problems.append(f"{ag['name']} 能看到 {d}（属于 {domains[d]}）")
            print(f"{BAD} ③ {ag['name']} 泄漏: 看得见 {d}（属于 {domains[d]}）")
        for d in missing:
            problems.append(f"{ag['name']} 看不到自己的 {d}")
            print(f"{BAD} ③ {ag['name']} 漏排: 自己的 {d} 被排掉了")
        dead = []
        for pat in excl:
            if not _match_top(pat, tops):
                dead.append(pat)
        for pat in dead:
            print(f"{WARN} ③ {ag['name']} 死名单: {pat} 没匹配到任何顶层目录")
        if not leaks and not missing:
            print(f"{OK} ③ {ag['name']} 分域干净（可见 {len(vis)} 个顶层目录）")
    return problems


def check_exclude_syntax(cfg) -> list[str]:
    problems = []
    for ag in cfg["agents"]:
        for pat in ag.get("exclude", []):
            if pat.startswith("!"):
                problems.append(f"{ag['name']}: exclude 不支持 `!` 例外 ({pat})")
                print(f"{BAD} ④ {ag['name']}: `{pat}` —— exclude 是纯通配，**不支持 `!` 例外**；"
                      f"要么整目录排掉，要么把文件挪到正确的域")
            if pat.startswith("/") or re.match(r"^[A-Za-z]:\\", pat):
                problems.append(f"{ag['name']}: exclude 写了绝对路径 ({pat})")
                print(f"{BAD} ④ {ag['name']}: `{pat}` 是绝对路径，exclude 只吃相对笔记库的通配")
    if not problems:
        print(f"{OK} ④ exclude 语法没问题")
    return problems


def check_plugins(cfg) -> list[str]:
    problems = []
    decl = cfg.get("plugins")
    if not decl:
        raise Skip("配置里没声明 plugins")
    dirs = {ag["name"]: ag.get("plugin_dir") for ag in cfg["agents"]}
    existing = {n: agentenv.expand(d) for n, d in dirs.items() if d and agentenv.expand(d).is_dir()}
    if not existing:
        raise Skip("配置里的 plugin_dir 都不存在（还没部署）")
    for plugin, owners in decl.items():
        for name, d in dirs.items():
            if not d:
                continue
            p = agentenv.expand(d)
            has = (p / plugin).is_dir()
            should = name in owners
            if has and not should:
                problems.append(f"插件 {plugin} 装在 {name}，但它属于 {owners}")
                print(f"{BAD} ⑤ 插件装反: {plugin} 在 {name}，应该只在 {owners}")
            elif should and not has:
                problems.append(f"{name} 缺插件 {plugin}")
                print(f"{BAD} ⑤ {name} 缺插件 {plugin}")
    if not problems:
        print(f"{OK} ⑤ 插件分布正确")
    return problems


def check_retrieval(cfg, strict: bool) -> list[str]:
    r = cfg.get("retrieval") or {}
    cli = r.get("cli")
    probes = r.get("cjk_probe") or []
    if not cli or not probes:
        raise Skip("没配 retrieval.cli / cjk_probe")
    exe = str(agentenv.expand(cli))
    if not (shutil.which(exe) or pathlib.Path(exe).is_file()):
        raise Skip(f"检索 CLI 不可用: {exe}")
    problems = []
    for term in probes:
        try:
            out = subprocess.run([str(exe)] + r.get("args", ["search", "--limit", "5"]) + [term],
                                 capture_output=True, text=True, timeout=r.get("timeout", 60))
        except Exception as e:
            raise Skip(f"检索 CLI 跑不动: {e}")
        hit = bool(out.stdout.strip()) and "No matches" not in out.stdout
        if hit:
            print(f"{OK} ⑥ 中文探针「{term}」命中")
        else:
            problems.append(f"中文探针「{term}」零命中")
            print(f"{BAD} ⑥ 中文探针「{term}」零命中 —— 检索层对中文失效（见 references/cjk-retrieval-fix.md）")
    return problems


def check_index_stats(cfg) -> None:
    r = cfg.get("retrieval") or {}
    cmd = r.get("stats_cmd")
    if not cmd:
        raise Skip("没配 retrieval.stats_cmd")
    if not shutil.which(cmd[0]):
        raise Skip(f"{cmd[0]} 不在 PATH")
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    print(f"{OK} ⑦ 索引规模: {' | '.join(out.split()[:6])}")


def run(cfg, strict: bool) -> int:
    print("=" * 74)
    print("多 agent 知识库自检")
    print("=" * 74)
    problems: list[str] = []
    skips: list[str] = []
    for fn, args in ((check_notes, (cfg,)), (check_memory, (cfg,)), (check_isolation, (cfg,)),
                     (check_exclude_syntax, (cfg,)), (check_plugins, (cfg,)),
                     (check_retrieval, (cfg, strict)), (check_index_stats, (cfg,))):
        try:
            problems += fn(*args) or []
        except Skip as e:
            skips.append(f"{fn.__name__}: {e}")
            print(f"{SKIP} {fn.__name__} 跳过 —— {e}")
    print("-" * 74)
    print(f"问题 {len(problems)} 个 / 跳过 {len(skips)} 项")
    for p in problems:
        print(f"  ✗ {p}")
    for s in skips:
        print(f"  ⏭ {s}")
    if strict and skips:
        print("❌ --strict：不允许跳过")
        return 1
    return 1 if problems else 0


# --------------------------------------------------------------- selftest
def _fixture(tmp: pathlib.Path, leaky: bool) -> dict:
    """造一个合成知识库：A 管 项目A，B 管 项目B，另有一个共享目录。"""
    notes = tmp / "notes"
    for d in ("项目A", "项目B", "归档对话"):
        (notes / d).mkdir(parents=True)
        (notes / d / "note.md").write_text("口径 记录\n", encoding="utf-8")
    (tmp / "memA.md").write_text("x" * 100, encoding="utf-8")
    (tmp / "memB.md").write_text("y" * 100, encoding="utf-8")
    (tmp / "pluginsA" / "data-access").mkdir(parents=True)
    (tmp / "pluginsB").mkdir(parents=True)
    excl_a = ["项目B/**"] if not leaky else []          # leaky: A 没排 B → 泄漏
    excl_b = ["项目A/**", "归档对话/**"]
    return {
        "notes_root": str(notes),
        "char_limits": {"memory_file": 2600},
        "agents": [
            {"name": "agent-a", "memory_file": str(tmp / "memA.md"),
             "exclude": excl_a, "plugin_dir": str(tmp / "pluginsA")},
            {"name": "agent-b", "memory_file": str(tmp / "memB.md"),
             "exclude": excl_b, "plugin_dir": str(tmp / "pluginsB")},
        ],
        "domains": {"项目A": "agent-a", "项目B": "agent-b"},
        "plugins": {"data-access": ["agent-a"]},
        "retrieval": {},
    }


def selftest() -> int:
    print("=== kb_selfcheck 自测（阳性/阴性双对照）===")
    fails = []
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        clean = _fixture(tmp, leaky=False)
        leaky_root = tmp / "leaky"
        leaky_root.mkdir()
        leaky = _fixture(leaky_root, leaky=True)

        import contextlib
        import io

        def capture(cfg) -> tuple[int, str]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = run(cfg, strict=False)
            return rc, buf.getvalue()

        rc_clean, out_clean = capture(clean)
        rc_leak, out_leak = capture(leaky)

        if rc_clean == 0 and "泄漏" not in out_clean:
            print(f"  {OK} 阴性对照：干净配置 → 0 问题")
        else:
            fails.append("阴性对照失败（干净配置报了问题）")
            print(f"  {BAD} 阴性对照失败:\n{out_clean}")

        if rc_leak != 0 and "泄漏" in out_leak and "项目B" in out_leak:
            print(f"  {OK} 阳性对照：漏排一个域 → 报出泄漏")
        else:
            fails.append("阳性对照失败（漏排没被抓到）")
            print(f"  {BAD} 阳性对照失败:\n{out_leak}")

        # 反向断言：普通字符串不该被当成问题
        cfg = json.loads(json.dumps(clean))
        cfg["agents"][0]["exclude"] = ["项目B/**", "归档对话/**"]
        rc, out = capture(cfg)
        if rc == 0:
            print(f"  {OK} 反向断言：多排一个共享目录不误报")
        else:
            fails.append("反向断言失败")
            print(f"  {BAD} 反向断言失败:\n{out}")

        # `!` 例外必须被拒
        cfg = json.loads(json.dumps(clean))
        cfg["agents"][0]["exclude"] = ["项目B/**", "!项目B/公开.md"]
        rc, out = capture(cfg)
        if rc != 0 and "不支持" in out:
            print(f"  {OK} 语法断言：`!` 例外被拒")
        else:
            fails.append("`!` 例外没被拒")
            print(f"  {BAD} `!` 例外没被拒:\n{out}")

        # 插件装反必须被抓到（阳性）—— 干净配置里它是对的（阴性，已被上面覆盖）
        cfg = json.loads(json.dumps(clean))
        cfg["plugins"] = {"data-access": ["agent-b"]}   # 声明归 B，实际装在 A
        rc, out = capture(cfg)
        if rc != 0 and "装反" in out:
            print(f"  {OK} 插件断言：装反被抓到")
        else:
            fails.append("插件装反没被抓到")
            print(f"  {BAD} 插件装反没被抓到:\n{out}")

    print("-" * 60)
    if fails:
        print(f"❌ 自测失败 {len(fails)} 项 —— 脚本不可信，禁用")
        return 1
    print("✅ 自测通过 —— 检测器可信")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="多 agent 知识库自检")
    ap.add_argument("--config", default=None)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    for p in agentenv.candidate_config_paths(a.config):
        if p.is_file():
            cfg = json.loads(p.read_text(encoding="utf-8"))
            print(f"配置: {p}")
            return run(cfg, a.strict)
    print("❌ 找不到 kb.config.json —— 用 --config 指定，或从 assets/kb.config.template.json 复制")
    return 2


if __name__ == "__main__":
    sys.exit(main())
