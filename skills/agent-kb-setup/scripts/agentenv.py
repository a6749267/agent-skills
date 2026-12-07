#!/usr/bin/env python3
"""agentenv —— 框架无关的运行时解析（所有脚本只调它）。

为什么需要它：别的 agent 框架没有你的环境变量、目录布局也不同；沙箱还会把
`$HOME` 劫持成沙箱 home，`Path.home()` 会静默拿到错路径。

铁律：
  1. 真实家目录用 `pwd.getpwuid()`，不要用 `Path.home()` / `os.path.expanduser("~")`。
  2. 一切靠优先级链，不靠单一路径。
  3. 环境变量用**通用前缀**，不要用某家框架的专有名。
"""
from __future__ import annotations

import os
import pathlib

try:  # POSIX
    import pwd
except ImportError:  # Windows
    pwd = None  # type: ignore


def real_home() -> str:
    """真实家目录 —— 不受 $HOME 劫持影响。"""
    if pwd is not None:
        try:
            pw = pwd.getpwuid(os.getuid())
            if pw and pw.pw_dir and os.path.isdir(pw.pw_dir):
                return pw.pw_dir
        except Exception:
            pass
    return os.path.expanduser("~")


def expand(path: str) -> pathlib.Path:
    """展开 `~` 与环境变量；`~` 一律按 real_home() 展开。"""
    if not path:
        return pathlib.Path("")
    p = os.path.expandvars(path)
    if p.startswith("~"):
        p = real_home() + p[1:]
    return pathlib.Path(p)


def env_chain(*names: str) -> list[str]:
    """按顺序取第一个非空的环境变量值。"""
    out = []
    for n in names:
        v = os.environ.get(n)
        if v:
            out.append(v)
    return out


def candidate_config_paths(explicit: str | None = None) -> list[pathlib.Path]:
    """配置文件候选链：显式参数 → 通用环境变量 → 当前目录 → 真实家目录。"""
    cands: list[str] = []
    if explicit:
        cands.append(explicit)
    cands += env_chain("KB_CONFIG", "AGENT_KB_CONFIG")
    cands += [
        "kb.config.json",
        str(pathlib.Path.cwd() / "kb.config.json"),
        str(pathlib.Path(real_home()) / ".config" / "agent-kb" / "kb.config.json"),
    ]
    seen, out = set(), []
    for c in cands:
        p = expand(c)
        if str(p) not in seen:
            seen.add(str(p))
            out.append(p)
    return out


def pick_python(*probe_modules: str) -> str | None:
    """探测能 import 指定模块的解释器（不假设 `python3` 就是那个环境）。

    候选链：显式变量 → 常见 venv 布局 → PATH 上的 python3/python。
    """
    cands: list[str] = []
    cands += env_chain("KB_PYTHON", "AGENT_PYTHON", "TUTORIAL_PYTHON")
    home = real_home()
    for rel in ("venv/bin/python", ".venv/bin/python", "agent/venv/bin/python"):
        cands.append(os.path.join(home, rel))
    cands += ["python3", "python"]
    for c in cands:
        import shutil
        import subprocess

        exe = c if os.path.isabs(c) else shutil.which(c)
        if not exe:
            continue
        if not probe_modules:
            return exe
        code = "import " + ",".join(probe_modules)
        if subprocess.run([exe, "-c", code], capture_output=True).returncode == 0:
            return exe
    return None
