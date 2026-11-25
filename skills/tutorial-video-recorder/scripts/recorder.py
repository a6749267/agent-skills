#!/usr/bin/env python3
"""真录屏 —— Playwright 录制真实应用, 全程合成数据。

用法:
    python recorder.py --config project.json [--only 0,3] [--segments-dir raw]

每段独立录制(新 profile), 段首插**黑场标记**用于像素级音画对齐。
录制用的是**真前端 + 真路由 + 合成响应**, 不是拼图。

🚨 关键约束:
  1. **必须用完整 chromium**, 不是 headless_shell —— 后者不支持 record_video 的 screencast。
  2. **每段一个独立 context**: 段首状态干净, 不会互相污染。
  3. **登录态用 localStorage 注入 token**, 不要每段走登录表单 ——
     前端表单在无头环境下**偶发不提交**(连请求都不发, 静默失败)。
  4. **浏览器磁盘缓存会让拦截完全失效** → 加 --disable-http-cache。
  5. 拦截逻辑**只能有一份**, 录制和验收共用 → 见 interceptor.py。
  6. **app 相关的路径/缓存键全在 project.json 里** —— 本文件不含任何 app 专属信息。
"""
import argparse
import json
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from playwright.sync_api import sync_playwright  # noqa: E402

import synthetic  # noqa: E402
import agentenv  # noqa: E402
from interceptor import make_handler  # noqa: E402


def find_chromium():
    """找完整 chromium(带 chrome-mac*/Google Chrome for Testing.app)。

    🚨 关键: **必须排除 headless_shell** —— record_video 的 screencast
    在 headless_shell 上不支持。所以只认目录名以 `chromium-` 开头(不带
    _headless_shell 后缀)的那些。

    缓存位置随平台/框架而变, 所以**多处都找**:
      - $PLAYWRIGHT_BROWSERS_PATH
      - 真实家目录 ~/Library/Caches/ms-playwright (macOS) / ~/.cache/... (Linux)
      - $HOME (可能是 agent 沙箱 home, 装在那边)
      - $AGENT_HOME 下的沙箱布局
    """
    import os
    cands = []
    pb = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if pb:
        cands.append(pathlib.Path(pb))
    rh = pathlib.Path(agentenv.real_home())
    cands += [
        rh / "Library/Caches/ms-playwright",
        rh / ".cache/ms-playwright",
    ]
    # $HOME 可能是 agent 沙箱 home —— 装在那边也要能找到
    hijacked = os.environ.get("HOME")
    if hijacked:
        cands.append(pathlib.Path(hijacked) / "Library/Caches/ms-playwright")
        cands.append(pathlib.Path(hijacked) / ".cache/ms-playwright")
    for base in filter(None, [os.environ.get("AGENT_HOME"), os.environ.get("TUTORIAL_AGENT_HOME")]):
        cands.append(pathlib.Path(base) / "home/Library/Caches/ms-playwright")
        cands.append(pathlib.Path(base) / "Library/Caches/ms-playwright")
    seen = set()
    for base in cands:
        if str(base) in seen or not base.exists():
            continue
        seen.add(str(base))
        # 只要完整 chromium, 不要 headless_shell
        for d in sorted(base.glob("chromium-*")):
            if "headless" in d.name:
                continue
            for exe in d.glob("**/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"):
                return str(exe)
            for exe in d.glob("**/chrome"):
                return str(exe)
            for exe in d.glob("**/chrome-linux/chrome"):
                return str(exe)
    return None  # 交给 playwright 自己找


BLACK_JS = """() => {
  let d = document.getElementById('__blk');
  if (!d) {
    d = document.createElement('div');
    d.id = '__blk';
    d.style.cssText = 'position:fixed;left:0;top:0;width:100vw;height:100vh;background:#000;z-index:2147483647';
    document.body.appendChild(d);
  }
}"""
UNBLACK_JS = """() => { const d=document.getElementById('__blk'); if(d) d.remove(); }"""


def seg_duration(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def real_audio_dur(cfg, idx, seg, audio_dir=None):
    """取该段旁白的**真实时长**(秒)。

    🚨 不要用 seg["_dur"] —— 那是脚本里写死的旧文案估计值,
       文案改一版就对不上 → 录出来画面短于旁白(pitfalls I12)。
    读不到真实音频时退回 _dur(并保持 30s 默认余量)。
    """
    if audio_dir is None:
        work = pathlib.Path(cfg["paths"]["work_dir"])
        audio_dir = work / cfg["paths"].get("audio_dir", "audio")
    audio_dir = pathlib.Path(audio_dir)
    for ext in (".mp3", ".wav", ".m4a"):
        p = audio_dir / f"seg{idx:02d}{ext}"
        if not p.exists():
            p = audio_dir / f"seg{idx}{ext}"
        if p.exists():
            r = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "csv=p=0", str(p)],
                capture_output=True, text=True)
            try:
                d = float(r.stdout.strip())
                if d > 0:
                    return d + 1.0   # 多录 1s 余量
            except ValueError:
                pass
    return float(seg.get("_dur", 30.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--segments-dir", default=None)
    ap.add_argument("--only", default=None, help="只录这几段, 如 0,3,7")
    ap.add_argument("--headful", action="store_true")
    a = ap.parse_args()

    cfg = json.loads(pathlib.Path(a.config).read_text())
    work = pathlib.Path(cfg["paths"]["work_dir"])
    raw = pathlib.Path(a.segments_dir) if a.segments_dir else work / cfg["paths"].get("raw_dir", "raw")
    raw.mkdir(parents=True, exist_ok=True)

    # 录音时按**真实音频时长**决定录多久, 不按脚本里的旧 _dur
    _audio_dir = work / cfg["paths"].get("audio_dir", "audio")

    exe = find_chromium()
    if not exe:
        print("❌ 找不到完整 chromium —— 跑 playwright install chromium", file=sys.stderr)
        return 2
    print(f"chromium: {exe}")

    base = cfg["app"]["base_url"].rstrip("/")
    vw = cfg["video"]["width"]
    vh = cfg["video"]["height"]
    scfg = build_synthetic_config(cfg)
    # 数据层: 由 adapter 提供(见 adapters/README)
    adapter = load_adapter(cfg, work)

    segments = cfg["segments"]
    want = set(int(x) for x in a.only.split(",")) if a.only else None

    # 清旧产物 —— 避免陈旧文件污染下游(见 pitfalls §38)
    # 🚨🚨 清理顺序必须是「**先按 filter 算出要删的集合, 再动手**」。
    #    原来的写法是「先删光全部 .webm, 再按 --only 过滤」——
    #    结果 --only 重录某一段时, 把**所有段**的产物一起删了(白录)。
    #    正确做法: --only 存在时, 只删**本次要重录的那些段**的旧文件。
    if want is None:
        for f in raw.glob("*.webm"):
            f.unlink()
    else:
        for idx in want:
            stale = raw / f"seg{idx:02d}.webm"
            if stale.exists():
                stale.unlink()
        print(f"  (--only {sorted(want)}: 只清理这些段的旧产物)")

    tokens = load_tokens(work)
    log = []
    with sync_playwright() as p:
        for idx, seg in enumerate(segments):
            if want is not None and idx not in want:
                continue
            route = seg.get("route", "/")
            # 🚨 跨域页面支持: 段里可写 "url" 指向**外部站点**(如 GitHub 仓库页)。
            #    这类页面不是被录应用的 SPA → 不能注入 router.push、不能做 DOM 清洗、
            #    也不能套 localStorage token 注入。
            ext_url = seg.get("url")
            target = ext_url if ext_url else (base + route)
            is_ext = bool(ext_url) and not target.startswith(base)
            print(f"\n[{idx}] {seg.get('module','')} {seg.get('title','')} → {target}")

            ctx = p.chromium.launch_persistent_context(
                user_data_dir=f"/tmp/pw_rec_{idx}_{int(time.time())}",
                executable_path=exe,
                headless=not a.headful,
                viewport={"width": vw, "height": vh},
                record_video_dir=str(raw),
                record_video_size={"width": vw, "height": vh},
                args=["--enable-unsafe-swiftshader", "--force-color-profile=srgb",
                      "--hide-scrollbars", "--mute-audio",
                      "--disable-http-cache", "--disk-cache-size=1"]
                     # 🚨 本机装了系统代理(如 Clash 127.0.0.1:7897)时,
                     #    Chromium 会走代理而握手失败 → ERR_CONNECTION_CLOSED。
                     #    段里写 "no_proxy": true 就绕过系统代理直连。
                     + (["--no-proxy-server"] if seg.get("no_proxy") else []),
            )
            # 🚨 外部页面**完全不注册 route 拦截**。
            #    即使用了 continue_() 放行, Playwright 的 route 中转仍会让
            #    GitHub 的 TLS 连接失败(ERR_SOCKET_NOT_CONNECTED)。
            #    → 外部段直接用原生网络, 一个请求都不拦。
            if not is_ext:
                ctx.route("**/*", make_handler(cfg=cfg, scfg=scfg, adapter=adapter,
                                               work=work, base=base))
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()

            if tokens and not is_ext:
                pg.add_init_script("""
                try {
                  localStorage.setItem('access_token', %s);
                  localStorage.setItem('refresh_token', %s);
                } catch(e) {}
                """ % (json.dumps(tokens[0]), json.dumps(tokens[1])))
            # 屏蔽前端缓存键, 否则会命中上一轮的旧数据
            # 🚨 键名**不写死** —— 每个 app 的缓存键不一样, 写死 = 绑死某个 app。
            #    放在 project.json 的 `storage_keys_block`。
            blocked = json.dumps(cfg.get("storage_keys_block") or [])
            pg.add_init_script("""
            (() => {
              const BLOCKED = %s;
              const os_ = Storage.prototype.setItem, og_ = Storage.prototype.getItem;
              Storage.prototype.setItem = function(k,v){
                if(typeof k==='string' && BLOCKED.some(b => k===b || k.startsWith(b)))return;
                return os_.call(this,k,v);
              };
              Storage.prototype.getItem = function(k){
                if(typeof k==='string' && BLOCKED.some(b => k===b || k.startsWith(b)))return null;
                return og_.call(this,k);
              };
            })();
            """ % blocked)

            t0 = time.monotonic()
            # 外部页面加载慢(GitHub 首屏 3-8s) → 给更长 timeout
            nav_timeout = 120000 if is_ext else 60000
            pg.goto(target, wait_until="domcontentloaded", timeout=nav_timeout)
            pg.wait_for_timeout(5500 if not is_ext else 6000)

            if not is_ext and "/login" in pg.url:
                print(f"  [{idx}] 登录态失效 → 回退登录流程")
                do_login(pg, cfg)
                pg.evaluate("""(p)=>{
                    if(window.next&&window.next.router){window.next.router.push(p);return}
                    history.pushState({},'',p);window.dispatchEvent(new PopStateEvent('popstate'));
                }""", route)
                pg.wait_for_timeout(5000)

            # DOM 兜底清洗(bundle 层已处理大部分, 这里只做最后一道)
            # 🚨 这层必须有**真实作用** —— 历史上这里是空函数(注释说兜底但代码是空的),
            #    属于"看起来有兜底其实没有"。现在按配置里的真实名称表真做替换。
            # ⚠️ 外部页面(GitHub)**不做清洗** —— 那边的 "dreammis" 等名字是
            #    项目作者的真实信息, 正是视频要展示的证据, 不能替换成假名。
            if not is_ext:
                try:
                    names = json.dumps(list(scfg.real_names))
                    orgs = json.dumps(scfg.org_map)
                    pg.evaluate(DOM_SANITIZE, {"names": names, "orgs": orgs})
                except Exception:
                    pass
                pg.wait_for_timeout(600)

            # 黑场标记
            pg.evaluate(BLACK_JS)
            pg.wait_for_timeout(2000)
            pg.evaluate(UNBLACK_JS)
            pg.wait_for_timeout(400)

            act = seg.get("action", "hold")
            if act.startswith("scroll:"):
                y = int(act.split(":")[1])
                pg.evaluate(f"window.scrollTo({{top:{y},behavior:'smooth'}})")
                pg.wait_for_timeout(1800)

            # 保持到足够长(覆盖旁白)。旁白时长 = 该段 wav/mp3 **真实时长**
            # 🚨🚨 不要用 seg["_dur"] —— 那是脚本里的**旧文案估计值**,
            #    文案改一版就对不上了 → 录出来画面短于旁白,
            #    观众听到旁白在讲但画面已经播完(pitfalls I12)。
            #    优先读真实音频时长; 读不到才退回 _dur。
            need = real_audio_dur(cfg, idx, seg, _audio_dir)
            end = t0 + 12.0 + need
            # 🚨🚨 鼠标**不要来回乱抖** —— 观众看到的是「画面在晃」,
            #    而画面本来就该是稳的(推镜已经提供动感了)。
            #    原写法每 150ms 随机跳一下, 在录屏里非常明显地晃。
            #    → 鼠标保持不动, 让推镜和高亮框负责"动"。
            pg.mouse.move(vw // 2, vh // 2)
            pg.wait_for_timeout(min(300, max(50, int((end - time.monotonic()) * 1000))))
            while time.monotonic() < end:
                pg.wait_for_timeout(200)

            ctx.close()
            vids = sorted(raw.glob("*.webm"), key=lambda x: x.stat().st_mtime)
            vf = vids[-1] if vids else None
            if vf:
                dst = raw / f"seg{idx:02d}.webm"
                if dst.exists():
                    dst.unlink()
                vf.rename(dst)
                print(f"  → {dst.name} {dst.stat().st_size//1024}KB  {seg_duration(dst):.2f}s")
            else:
                print("  ❌ 没录到视频")
            log.append({"idx": idx, "module": seg.get("module"), "route": route,
                        "title": seg.get("title"), "file": vf.name if vf else None})

        (raw / "log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1))
    print("\n=== 录制完成 ===")
    for f in sorted(raw.glob("seg*.webm")):
        print(f"  {f.name} {f.stat().st_size//1024}KB {seg_duration(f):.2f}s")
    return 0


DOM_SANITIZE = """(arg) => {
  const NAMES = arg && arg.names ? JSON.parse(arg.names) : [];
  const ORGS  = arg && arg.orgs  ? JSON.parse(arg.orgs)  : {};
  if (!NAMES.length && !Object.keys(ORGS).length) return 0;
  let hits = 0;
  const walk = (n) => {
    if (n.nodeType === 3) {
      let t = n.nodeValue;
      if (t) {
        for (const nm of NAMES) {
          if (t.indexOf(nm) >= 0) { t = t.split(nm).join('合成对象'); hits++; }
        }
        for (const k of Object.keys(ORGS)) {
          if (t.indexOf(k) >= 0) { t = t.split(k).join(ORGS[k]); hits++; }
        }
        n.nodeValue = t;
      }
    }
    for (const c of (n.childNodes||[])) walk(c);
  };
  try { if (document.body) walk(document.body); } catch(e) {}
  return hits;
}"""


def resolve_login(app, env_path=None):
    """解析登录凭据 —— **优先从凭据文件读**, 其次才用 project.json 里的字面值。

    🚨 明文密码不该写进 project.json: 它会进模型上下文, 也会留在配置文件里。
    正确做法是在凭据文件里写这两个键(查找顺序: $TUTORIAL_ENV_FILE → $AGENT_ENV_FILE
    → $AGENT_HOME/.env → ~/.env):

        TUTORIAL_LOGIN_USER
        TUTORIAL_LOGIN_PASSWORD

    键名可用 project.json 的 login_username_env / login_password_env 覆盖。
    旧配置里的 login_username / login_password 仍然能用, 但会打印警告。
    """
    user_key = app.get("login_username_env", "TUTORIAL_LOGIN_USER")
    pw_key = app.get("login_password_env", "TUTORIAL_LOGIN_PASSWORD")
    env_user = agentenv.read_env_value(user_key, env_path)
    env_pw = agentenv.read_env_value(pw_key, env_path)
    user = env_user or app.get("login_username")
    pw = env_pw or app.get("login_password")
    literal = (app.get("login_password") or "").strip()
    placeholders = ("CHANGE_ME", "***", "your_password", "<password>", "TODO", "xxx")
    if literal and literal not in placeholders and not env_pw:
        print("  ⚠️  project.json 里写了明文登录密码 —— 它会进模型上下文并留在配置文件里。\n"
              f"      建议删掉 login_password, 改在凭据文件里写 {pw_key}", file=sys.stderr)
    return user, pw


def do_login(pg, cfg):
    app = cfg["app"]
    pg.goto(cfg["app"]["base_url"].rstrip("/") + app.get("login_path", "/login"),
            wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(2500)
    user, pw = resolve_login(app)
    if not user or not pw:
        print(f"  ⚠️  没有登录凭据 —— 在凭据文件里写 "
              f"{app.get('login_username_env', 'TUTORIAL_LOGIN_USER')} / "
              f"{app.get('login_password_env', 'TUTORIAL_LOGIN_PASSWORD')}"
              f"(或在 project.json 里填 login_username / login_password)")
        return
    try:
        pg.fill("#username", user)
        pg.fill("#password", pw)
    except Exception as e:
        print("  ⚠️  登录表单填失败:", e)
        return
    btn = app.get("login_mode_button")
    if btn:
        try:
            pg.get_by_role("button", name=btn, exact=True).first.click(timeout=4000)
        except Exception:
            pass
    pg.wait_for_timeout(300)
    try:
        pg.click("button[type=submit]")
    except Exception as e:
        print("  ⚠️  提交按钮点击失败:", e)
    pg.wait_for_timeout(5500)


def load_tokens(work):
    a = work / "token.txt"
    b = work / "token2.txt"
    if a.exists():
        t = a.read_text().strip()
        r = b.read_text().strip() if b.exists() else t
        return (t, r)
    return None


def build_synthetic_config(cfg):
    """从 project.json 构造合成配置。

    领域词表来自 `domain` 指定的 assets/domains/<name>.json;
    project.json 里的 `synthetic` 段可以覆盖合成侧参数(前缀/年份/模板)。
    """
    domain_cfg = synthetic.load_domain(name=cfg.get("domain"))
    scfg = synthetic.SyntheticConfig.from_domain(domain_cfg)
    over = cfg.get("synthetic") or {}
    if over.get("code_prefixes"):
        scfg.prefixes = list(over["code_prefixes"])
    if over.get("code_year") is not None:
        scfg.year = int(over["code_year"])
    if over.get("code_months"):
        scfg.months = list(over["code_months"])
    if over.get("name_template"):
        scfg.name_template = over["name_template"]
    # 覆盖后重新校验前缀冲突
    bad = [p for p in scfg.prefixes if p.lower() in scfg.real_prefixes]
    if bad:
        raise ValueError(f"合成前缀 {bad} 撞上真实前缀 → 见 pitfalls §5")
    return scfg


def load_adapter(cfg, work):
    """加载 adapter(可选)。没有就返回 None —— 只有行情接口需要。"""
    name = cfg.get("adapter")
    if not name:
        return None
    p = HERE / "adapters" / name
    if not p.exists():
        print(f"⚠️  adapter {name} 不存在, 跳过")
        return None
    sys.path.insert(0, str(p))
    import importlib
    return importlib.import_module("adapter").Adapter(cfg, work)


if __name__ == "__main__":
    raise SystemExit(main())
