#!/usr/bin/env bash
# agent-kb-setup 依赖自检 —— 逐项打印 ✅/❌，不假设 python3 就是那个环境。
set -u

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ok=0; bad=0
say_ok()   { printf '  ✅ %s\n' "$1"; ok=$((ok+1)); }
say_bad()  { printf '  ❌ %s\n' "$1"; bad=$((bad+1)); }
say_skip() { printf '  ⏭  %s\n' "$1"; }

echo "== 解释器探测 =="
PY=""
for c in "${KB_PYTHON:-}" "${AGENT_PYTHON:-}" "${TUTORIAL_PYTHON:-}" \
         "$HOME/venv/bin/python" "$HOME/.venv/bin/python" \
         "$HOME/agent/venv/bin/python" python3 python; do
  [ -n "$c" ] || continue
  command -v "$c" >/dev/null 2>&1 || [ -x "$c" ] || continue
  if "$c" -c "import json,fnmatch,pathlib" 2>/dev/null; then PY="$c"; break; fi
done
if [ -n "$PY" ]; then say_ok "解释器: ${PY}（标准库就够，不需要装包）"; else say_bad "找不到能跑标准库的 python"; fi

echo "== 核心脚本自检 =="
if [ -n "$PY" ]; then
  if "$PY" "$here/kb_selfcheck.py" --selftest >/dev/null 2>&1; then
    say_ok "kb_selfcheck --selftest 通过（检测器可信）"
  else
    say_bad "kb_selfcheck --selftest 失败 —— 先看 $PY $here/kb_selfcheck.py --selftest"
  fi
else
  say_skip "没有解释器，跳过自检"
fi

echo "== 配置 =="
found=""
for c in "${KB_CONFIG:-}" "${AGENT_KB_CONFIG:-}" "./kb.config.json" "$HOME/.config/agent-kb/kb.config.json"; do
  [ -n "$c" ] && [ -f "$c" ] && { found="$c"; break; }
done
if [ -n "$found" ]; then
  say_ok "配置: ${found}"
  if [ -n "$PY" ]; then
    "$PY" "$here/kb_selfcheck.py" --config "$found" || say_bad "自检报出问题（见上）"
  fi
else
  say_skip "还没建 kb.config.json —— 从 assets/kb.config.template.json 复制一份"
fi

echo
echo "通过 $ok 项 / 失败 $bad 项"
[ "$bad" -eq 0 ] || exit 1
