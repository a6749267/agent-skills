# agent-kb-setup

给多个 agent 搭一个**共用但分域**的知识库：常驻层只留硬规则，其余搬进检索层；
分域靠排除名单；配完有自检脚本证明「真的分开了、真的搜得到」。

框架无关 —— 任何「有常驻记忆文件 + 能读 markdown 做检索」的 agent 框架都能用。

---

## 给 agent 用：把这段话发给你的 agent

> 我要给我的多个 agent 搭一个共用但分域的知识库。请你去读这个 skill 并照着做：
> <https://github.com/a6749267/agent-skills/tree/main/skills/agent-kb-setup>
>
> 要求：
> 1. 先读 `SKILL.md`，再按需读 `references/` 里的文件；
> 2. **先问清归属**（哪个目录归哪个 agent）再动任何排除名单；
> 3. 配完必须跑 `python scripts/kb_selfcheck.py --config kb.config.json`，
>    把输出贴给我，问题清零才算完成；
> 4. 不许删我的笔记，只搬不删、原文不改。

（也可以直接 `npx skills add a6749267/agent-skills`，或手动复制这个目录到你的 skills 目录。）

---

## 给人用：五步

```bash
# 0. 装（任选其一）
npx skills add a6749267/agent-skills                     # 一条命令装全部
cp -r skills/agent-kb-setup <你的-skills-目录>/          # 或手动复制

# 1. 依赖自检（会探测解释器，不假设 python3）
bash scripts/install.sh

# 2. 确认检测器本身可信
python scripts/kb_selfcheck.py --selftest

# 3. 写配置（从模板复制，按你的环境改）
cp assets/kb.config.template.json kb.config.json

# 4. 跑自检，问题清零
python scripts/kb_selfcheck.py --config kb.config.json
```

配置里最关键的两块：

| 字段 | 干什么 |
|---|---|
| `domains` | 声明**哪个顶层目录归哪个 agent** —— 脚本据此判断泄漏/漏排 |
| `agents[].exclude` | 这个 agent **看不见**哪些顶层目录（纯通配，不支持 `!` 例外） |

---

## 自检查什么

| # | 检查 | 抓什么 |
|---|---|---|
| ① | 笔记库存在、md 数量 | 检索层是不是空的 |
| ② | 常驻层字数 vs 上限 | 记忆/画像是不是又满了 |
| ③ | 分域隔离 | **泄漏 / 漏排 / 死名单** |
| ④ | exclude 语法 | `!` 例外（不支持）、绝对路径 |
| ⑤ | 插件分布 | 插件装反了 |
| ⑥ | 中文检索探针 | 中文搜不到 |
| ⑦ | 索引规模 | 页数/块数是否异常 |

`--strict` 会把「跳过」也算失败 —— 想断言「一项都没跳过」时用它。

---

## 目录

```
agent-kb-setup/
├── SKILL.md                          # 给 agent：什么时候用 + 核心判断
├── README.md                         # 给人：怎么装怎么跑（本文件）
├── assets/kb.config.template.json    # 配置模板
├── scripts/
│   ├── kb_selfcheck.py               # 自检主脚本（只用标准库）
│   ├── agentenv.py                   # 框架无关运行时解析
│   └── install.sh                    # 依赖自检
└── references/
    ├── seven-pitfalls.md             # 七个坑：症状 → 误判 → 真因 → 解法 → 教训
    ├── memory-tiering.md             # 两层记忆 + 分层四原则
    ├── domain-isolation.md           # 排除名单机制
    ├── cjk-retrieval-fix.md          # 中文搜不到的真因与解法
    ├── vector-models.md              # 三个本地模型 + 三种模式选型
    └── offline-models.md             # 模型在本地却联网的坑
```

---

⭐ 觉得有用就点个 star —— 仓库：<https://github.com/a6749267/agent-skills>
