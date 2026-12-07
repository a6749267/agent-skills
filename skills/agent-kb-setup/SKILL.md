---
name: agent-kb-setup
description: >
  Set up a shared-but-domain-separated knowledge base for multiple agents: two-tier memory
  (capped always-on layer + unlimited retrieval layer), per-agent exclude lists for domain
  isolation, memory tiering that never deletes, local embedding/rerank model selection, and a
  self-check that proves isolation and Chinese retrieval actually work.
  Triggers (EN): "agent memory is full", "memory keeps overflowing", "my agent forgets things",
  "user profile is full", "build a knowledge base for my agents", "share notes between agents",
  "keep agents from seeing each other's notes", "domain separation for agents",
  "which embedding model should I use", "local vector search for markdown notes",
  "Chinese search returns nothing", "notes exist but the agent never uses them",
  "multi-agent knowledge base", "verify my knowledge base setup".
  Triggers (中文):「记忆满了」「记忆动不动就满」「agent 越用越笨」「用户画像满了」
  「给 agent 搭知识库」「多个 agent 共用知识库」「agent 之间串域」「知识库分域」
  「笔记存着但 agent 用不上」「向量模型怎么选」「本地向量检索」「中文搜不到」
  「中文检索失效」「知识库自检」「笔记库怎么给 agent 用」「记忆分层」「记忆瘦身」
  「怎么让 agent 每轮自动查笔记」「agent 知识库方案对比」。
  Core assets: scripts/kb_selfcheck (isolation / capacity / exclude-syntax / plugin-placement /
  Chinese-retrieval probes / index stats, stdlib only, --selftest with positive+negative
  controls), scripts/agentenv (framework-agnostic runtime resolution: real home via
  pwd.getpwuid, env priority chain, interpreter probing), scripts/install.sh (dependency
  self-check that does not assume python3), assets/kb.config.template.json.
  Bundled references: references/seven-pitfalls.md (symptom → wrong guess → real cause → fix →
  lesson), references/memory-tiering.md, references/domain-isolation.md,
  references/cjk-retrieval-fix.md, references/vector-models.md, references/offline-models.md.
---

# 多 agent 知识库搭建（共用一个笔记库，但各看各的域）

把「几百篇笔记躺着没人用」变成「每个 agent 每轮自动查到它该知道的那部分」，
并且**多个 agent 共用一个笔记库而不串域**。

```
常驻层（有上限）   MEMORY / USER 之类，每轮整个塞进上下文 → 满了就得删旧的
检索层（无上限）   笔记库 + 本地检索，每轮开始前自动注入最相关的摘录
```

**核心结论（跟框架无关）**：常驻层只留「每轮都必须知道的硬规则」，其余全部搬进检索层。
只做一半必然出问题 —— 只堆常驻层会满，只建检索层但没人查等于没有。

> 本 skill 不绑定任何框架。凡是「有常驻记忆文件 + 能读 markdown 做检索」的 agent 框架都适用。
> 下文把具体实现标注为「可选实现」，换个框架思路一样。

---

## 什么时候用

- agent 越用越笨 / 记忆或画像文件写满，新事实写不进去
- 笔记攒了几百篇，agent 一句都用不上（存着 ≠ 有用）
- 多个 agent 共用一个笔记库，A 能看到 B 的东西
- 想开本地向量检索，但不知道选哪个模型、会不会踩联网的坑
- 中文关键词搜不到，英文能搜到

---

## 六步搭好

| 步 | 做什么 | 判据 |
|---|---|---|
| 1 装 | 让 agent 能读你的 markdown 笔记库（零迁移，笔记直接就是知识库） | 检索层能返回结果 |
| 2 每 agent 一份配置 | 各自的写入目录 / 后端 / 检索模式 / **排除名单**；索引各自独立但指向同一个笔记库 | 两个 agent 的索引库是不同文件 |
| 3 分域 | **不靠多个库，靠排除名单** | 见下节 + `scripts/kb_selfcheck.py` |
| 4 记忆分层 | 只搬不删：原文一字不改搬进归档页，常驻层只留一行指针；再把上限提上去 | 见 `references/memory-tiering.md` |
| 5 可选开向量 | 三个本地模型 + 三种模式，**默认选纯向量** | 见 `references/vector-models.md` |
| 6 验证 | 中文/英文都搜得到、跨 agent 泄漏为零 | `python scripts/kb_selfcheck.py` |

**可选实现**：如果你用 Hermes，`hermes memory setup` 选 hwiki、指向笔记库即可；
hwiki 本身是 Hermes 的插件，但**思路通用** —— 任何「markdown + 本地 FTS5/向量 + 每轮预取注入」
的检索层都能照搬。换成别的框架时，第 1 步换成你那一家的检索层，第 2–6 步完全一样。

---

## 分域：靠排除名单，不靠多个库

笔记库里每个域是**独立的顶层目录**（例：`项目A/`、`项目B/`、`归档对话/`）。
每个 agent 的配置里写一份排除名单，把不属于自己的顶层目录排掉。

三条硬规矩：

1. **漏排一项就漏一个域** —— 排错一个，索引会掉一半页，而且**不会报错**。
2. **排除名单是纯通配，不支持 `!` 例外** —— 想「排掉整个目录但保留其中几个文件」，
   只能把那几个文件**挪到正确的域**。
3. **动名单前先问清归属** —— 归属是人的决定，不是 agent 能猜的。

自检脚本会把上面三条全部查出来（泄漏 / 漏排 / 死名单 / `!` 语法 / 绝对路径）。

---

## 记忆分层四原则

1. **只搬不删** —— 搬走的原文进归档页，一字不改；常驻层只留一行指针。
2. **原文不改** —— 不压缩、不润色、不改写。改写过的记忆下次搜出来对不上。
3. **拿不准就留** —— 语义不明的条目留在常驻层，别自作主张判归属。
4. **搬完逐条验证** —— 每条都要能搜到；搜不到就说明分层没成功。

细节与「瘦身 + 提额」的长期方案：`references/memory-tiering.md`。

---

## 七个坑（按症状索引）

| 症状 | 真因 | 详见 |
|---|---|---|
| 中文关键词搜不到，英文正常 | 分词器把整串中文当一个 token；查询侧正则只认 ASCII | `references/cjk-retrieval-fix.md` |
| 「向量层漏域」的报告 | 多半是误报：正文里引用了被排除的路径字符串 | `references/seven-pitfalls.md` |
| 模型在本地却每次联网卡住 | 每次运行去取远端校验值，拿不到还会**删掉本地模型** | `references/offline-models.md` |
| 插件「装反」 | 装到了错的 agent 配置目录 | `references/seven-pitfalls.md` |
| 索引突然少了一半页 | 自作主张排错了域 | `references/domain-isolation.md` |
| 改了代码/配置却没生效 | 进程还在跑旧代码，旧代码配新索引会**静默返回空** | `references/seven-pitfalls.md` |
| 改完结构版本后一句话等很久 | 结构版本一变触发全量重建（含向量重算） | `references/seven-pitfalls.md` |

**通用教训**：这七个里有四个的共同点是「**没报错，但结果是错的**」。
所以本 skill 的核心资产是自检脚本 —— 不靠"我觉得配好了"，靠断言。

---

## 自检

```bash
bash scripts/install.sh                       # 依赖自检（探测解释器，不假设 python3）
python scripts/kb_selfcheck.py --selftest     # 先确认检测器本身可信
python scripts/kb_selfcheck.py --config kb.config.json
python scripts/kb_selfcheck.py --strict       # 把"跳过"也算失败
```

`--selftest` 会造合成样例跑四组断言：**阴性对照**（干净配置必须 0 问题）、
**阳性对照**（漏排一个域必须报泄漏）、**反向断言**（多排一个共享目录不许误报）、
**语法断言**（`!` 例外必须被拒）。检测器不可信时，它自己会先失败。

---

## 三张清单

**清单一 · 分域自检**
- [ ] 归属问了吗？
- [ ] 每个 agent 的排除名单覆盖了**所有**不属于自己的顶层目录？
- [ ] 排除名单不支持 `!` 例外 —— 该挪的文件挪了吗？
- [ ] 跨 agent 的记忆页互相排掉了吗？

**清单二 · 改插件/配置三步**
- [ ] 改代码 → [ ] 同步所有副本 → [ ] 重启所有相关进程

**清单三 · 记忆分层四原则**
- [ ] 只搬不删 / 原文不改 / 拿不准就留 / 搬完逐条验证

---

## 参考文件

| 文件 | 内容 |
|---|---|
| `references/seven-pitfalls.md` | 七个坑全文：现象 → 我误判 → 实测 → 真因 → 解法 → 教训 |
| `references/memory-tiering.md` | 两层记忆模型、瘦身 + 提额的长期方案、四原则 |
| `references/domain-isolation.md` | 排除名单机制、两个顶层目录、`!` 不支持、漏排的后果 |
| `references/cjk-retrieval-fix.md` | 中文检索失效的真因与「逐字切分副本 + 短语查询」解法 |
| `references/vector-models.md` | 三个本地模型（embedding / rerank / 查询扩展）与三种模式选型 |
| `references/offline-models.md` | 模型在本地却联网的坑、为什么会删本地模型、补丁思路 |
| `assets/kb.config.template.json` | 配置模板（复制成 `kb.config.json` 再改） |
| `scripts/kb_selfcheck.py` | 自检主脚本（只用标准库） |
| `scripts/agentenv.py` | 框架无关运行时解析（真实家目录 / 环境变量优先级链 / 解释器探测） |
| `scripts/install.sh` | 依赖自检 |

⭐ 如果这套方法帮你省了时间，欢迎给仓库点个 star。
