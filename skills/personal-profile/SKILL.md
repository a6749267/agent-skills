---
name: personal-profile
description: >
  Turn your own chat exports and notes into a PROFILE.md that any agent reads before answering —
  built from behaviour statistics, not self-description; self-updating; and verified with a
  time-split holdout test so you know how accurate it actually is.
  Triggers (EN): "build my personal profile", "make an AI that knows me", "turn my chat history
  into a profile", "why does the AI keep giving me generic answers", "remember who I am",
  "personal context skill", "profile skill", "how accurate is my profile".
  Triggers (中文)：「做个个人画像」「让 AI 真正了解我」「把我的聊天记录变成画像」
  「每次都要重新自我介绍」「AI 给的答案太泛」「个人档案 skill」「画像准不准」
  「让 agent 记住我的偏好」「导出聊天记录分析我」。
  Core scripts: harvest (parse + count + redact) / render_draft (skeleton with real numbers) /
  update (append, dedupe, staleness check) / holdout (time-split blind test + baseline) /
  selfcheck (assertion-based QA). Stdlib only, no network, no API key.
---

# 个人画像 / personal-profile

把一个 agent 从「第一次见你」变成「知道你怎么判断事情」。

```
你的聊天记录 / 笔记
        │
        ├─ ① harvest.py        统计，不评价：多少条、跨度、否定了什么、要什么证据
        │                      顺手脱敏（邮箱/手机/路径/长数字）
        ├─ ② agent 按 method 写判断层   ← 唯一需要模型的一步
        ├─ ③ render_draft.py   先出骨架（数字全是真算的，不是估的）
        ├─ ④ update.py         以后每次被你纠正，追加一条
        └─ ⑤ holdout.py        留出法盲测：命中率 vs 基线
```

**这套东西和「让 AI 采访你 30 个问题」的区别只有一句：**
问答拿到的是**你希望自己是什么样**，聊天记录拿到的是**你实际怎么反应**。
所以第一步永远是统计，不是访谈。

---

## 五分钟跑通（用内置虚构语料）

```bash
# 装（任选一种）
npx skills add a6749267/agent-skills --skill personal-profile      # 只装这一个
npx skills add a6749267/agent-skills                              # 装全套四个
git clone git@github.com:a6749267/agent-skills.git                # 或者直接 clone

cd skills/personal-profile
python3 demo/make_demo.py --out demo/data          # 生成一份虚构语料
python3 scripts/harvest.py --input demo/data --out build
python3 scripts/render_draft.py --build build --out PROFILE.md
python3 scripts/selfcheck.py                        # 9 项断言，全绿才算装好
```

> 🚨 单装用 `--skill <名字>`；**`repo@skill` 这种写法只对 `skills use` 有效**，
> 用在 `add` 上会被当成仓库名（实测报 `not a valid repository name`）。
> `skills use` 是「不安装、直接把 skill 内容喂给 agent」，不是安装命令。
>
> **HTTPS 拉不下来是常态**（实测 `Error in the HTTP2 framing layer`，改 `http.version=HTTP/1.1` 也没用）——
> 换成 SSH 地址：`npx skills add git@github.com:a6749267/agent-skills.git --skill personal-profile`
> （前提是本机 GitHub 账号登记过 SSH key）。装不上先看 Network 错误码，不要怀疑 skill 本身。

跑自己的数据，只改一行：

```bash
python3 scripts/harvest.py --input ~/exports --out build --extra "你的公司名,客户名"
```

`--input` 目录里可以混放：

| 格式 | 期望结构 |
|---|---|
| `.jsonl` | 每行 `{"role":"user","content":"...","ts":1730000000}` |
| `.json` | 上面对象的数组，或 `{"messages":[...]}` |
| `.md` / `.txt` | 按空行切段，每段当一条笔记 |

导出工具五花八门，认不出就先转成这三种形状之一，别改脚本。

---

## ② 写判断层（唯一需要模型的一步）

`render_draft.py` 出来的是骨架，四段 `<!-- FILL -->` 要写成人话。
**读 `references/method.md` 再动笔**，三条硬规矩：

1. **只写有证据的结论。** 每条后面带 `证据: n 次`，n 来自 `build/evidence.json`。
2. **写「他会怎么验收」，不写「他是个什么样的人」。**
   ❌ 严谨、有品位、追求极致
   ✅ 给结论前先问「怎么验证」；不接受「应该没问题」；宁可少做也不做花活
3. **不许出现业务名词。** 画像是要贴进任何对话里的，带上业务就变成了隐私文件。

写完把 `（待填写）` 和 `<!-- FILL -->` 全部清掉 —— `update.py --check` 会盯着这两样。

---

## ③ 让它自己更新（这份东西和模板的根本差别）

```bash
python3 scripts/update.py --profile PROFILE.md --section 判断层 \
    --event "他说过：结论必须能回源核对，不能只说应该没问题"
python3 scripts/update.py --profile PROFILE.md --check
```

- 相似度 ≥ 0.85 自动跳过，不会越写越胖
- 每次写入都在 `PROFILE.md.journal.jsonl` 留痕，删不掉历史
- 超过 90 天没更新会警告 —— **画像过期比没有画像更危险**，它会让 agent 自信地猜错

接进 agent：

| 你的 agent | 怎么让它每次先读画像 |
|---|---|
| Claude Code / 兼容 Agent Skills | 本 skill 放 `~/.claude/skills/personal-profile/`，在 `CLAUDE.md` 加一行「回答前先读 PROFILE.md」 |
| 任意框架 | 把 `PROFILE.md` 内容拼进 system prompt，或在会话开始 `cat PROFILE.md` |
| 有 memory / 长期记忆的框架 | 只把「判断层 + 禁区」写进长期记忆，事实层留在文件里 |

---

## ④ 盲测：别用「感觉很准」验收

```bash
python3 scripts/holdout.py --build build --n 8      # 用后 20% 的记录出题
# 让一个**只读过 PROFILE.md** 的模型回答：每题从「否 / 要更严 / 要更简 / 同意」里选一个
python3 scripts/holdout.py --build build --score predictions.json
```

输出会同时给你**命中率**和**基线**（永远猜最常见那一类的准确率）。
差 20 个百分点以内 = 这份画像还没解释这个人，回去补判断层。
`--leak-check` 会确认考题没有出现在训练期语料里（否则分数是假的）。

---

## 隐私（这不是可选项）

- 默认**只留自己那侧**的发言，助手/工具输出一律丢掉
- 抽取时立刻脱敏：邮箱、手机号、URL、绝对路径、6 位以上连续数字
- `--extra "公司名,客户名"` 追加屏蔽；不确定就多写几个
- 全程本地，不联网，不需要任何 API key
- 🚨 画像文件本身别直接发出去 —— 先 `grep` 一遍你的业务词、项目名、客户名

## 目录

```
personal-profile/
├── SKILL.md                  本文件
├── assets/profile.template.md 画像模板（六段结构）
├── references/method.md      判断层怎么写 / 盲测口径 / 常见错法
├── scripts/
│   ├── harvest.py            解析 + 统计 + 脱敏
│   ├── render_draft.py       渲染骨架（数字真算）
│   ├── update.py             追加 / 去重 / 过期体检
│   ├── holdout.py            留出法盲测 + 打分 + 泄漏检查
│   ├── scrub.py              脱敏规则
│   └── selfcheck.py          9 项断言自检
└── demo/make_demo.py         虚构语料生成器（固定 seed，可复现）
```

## 已知边界（写清楚，免得你以为它能算命）

- 统计口径是**词表**，不是语义模型：它会数「不要」出现几次，不懂那句话在说什么。
  所以判断层的句子必须由人（或模型）写，脚本只提供数字和语境片段。
- **粘贴内容会被剔除**（整段规范、表格、行情清单、代码块）：它们反映「他想要什么」而不是
  「他怎么反应」，混进去会把「数字」类词抬高好几倍。剔除条数在 `stats.json → counters.dropped_paste`。
- **短句重复不去重**：同一句「继续」出现 20 次是行为信号；只有 ≥30 字的重复文本才去重。
- 盲测标签是**粗标注**（四类），它衡量的是「大致态度方向」对不对，
  不是「回复措辞像不像」。这个方法能证明画像有没有信息量，不能证明它像你。
- 语料太少的（< 100 条）别急着画：统计噪声会大过信号。
