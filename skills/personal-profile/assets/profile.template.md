# 个人画像 / Personal Profile

> 生成于 {{DATE}} · 语料 {{RECORDS}} 条 / {{CHARS}} 字 · 覆盖 {{SPAN}}
> 用途只有一个：让任何 agent 在 30 秒内知道**这个人怎么判断事情**。

## 〇、使用约定

- agent 每次会话开始先读本文件；与用户当次指令冲突时，**以当次指令为准**。
- 每条结论后面必须带证据（次数或日期）。没有证据的结论，宁可不写。
- 本文件只追加、不静默删除；删改要在 `profile.journal.jsonl` 留痕。
- 本文件不含任何密码、密钥、账号、金额；引用一律已脱敏。

## 一、事实层（他是谁）

<!-- FILL: 3-6 条。只写语料里能直接支撑的事实（做什么、跟谁打交道、常用什么工具），不猜、不评价。 -->

- （待填写）

## 二、判断层（他怎么验收）

<!-- FILL: 3-8 条。写「他会先问什么 / 什么算通过 / 什么会被打回」。
     每条格式：结论 —— 证据: n 次（见第五节）。 -->

{{JUDGE_LINES}}

## 三、禁区（不要碰）

<!-- FILL: 从否定句里提炼，只写「不要做什么」。不要写成「他喜欢什么」的反面清单。 -->

{{FORBID_LINES}}

## 四、表达偏好（怎么说他才听得进去）

<!-- FILL: 长度 / 术语 / 语气 / 格式。写可执行的要求，不写形容词。 -->

{{STYLE_LINES}}

## 五、证据索引

<!-- 自动生成，别手改。表中数字来自 harvest.py 的统计，不是估计值。 -->

{{EVIDENCE_TABLE}}

### 语境片段（已脱敏）

{{EVIDENCE_SAMPLES}}

## 六、维护

- 最近更新：{{DATE}}
- 追加一条：`python3 scripts/update.py --profile PROFILE.md --section 判断层 --event "他说过……"`
- 过期体检：`python3 scripts/update.py --profile PROFILE.md --check`
- 盲测：`python3 scripts/holdout.py --build build/ --n 8` —— 错得多，说明本文件有洞。
