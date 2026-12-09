#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_demo.py — 生成一份**完全虚构**的语料，用来把管线跑通。

人设（纯属虚构，与真实用户无关）：一个接单做品牌设计的自由职业者，
半年里跟客户来回改稿，说话短、要求具体。

    python3 demo/make_demo.py --out demo/data

产出 demo/data/messages.jsonl。数字全部由固定 seed 生成，可复现。
"""
import argparse
import json
import os
import random
from datetime import datetime, timedelta

PROJECTS = ["茶饮店包装", "露营地视觉", "咖啡店菜单", "母婴品牌详情页", "工作室官网",
            "民宿门头", "健身房海报", "烘焙店logo", "书店活动物料", "宠物店招牌"]
PLAIN = ["这个版太花了，简单点", "别加那么多装饰，直接说重点", "字号再大一点，信息要一眼看到",
         "颜色收敛成两个，别整那么多", "这版可以，就这样", "先给一版看看", "客户说没问题，继续"]
NEG = ["不要用这个字体", "别改我的文案", "不要渐变，土", "墙上不要挂海报，难看",
       "别给我发一堆参考图，没必要", "不要三个方案，选一个就行", "别用那种花里胡哨的标题"]
STRICT = ["这个尺寸跟印刷厂对齐一下", "颜色差值几号你有实测吗", "先跑一遍打样再定",
          "报价给我拆开，几个部分多少", "这版和上一版的区别列个表"]
SIMPLE = ["说人话，别整术语", "简介一句话就够", "别太长，三行以内", "直接说结论"]
CORRECT = ["不对，我说了要留白", "重做一版，这个方向错了", "又错了，是左对齐不是居中",
           "改一下，logo 再小一圈", "返工，客户要的是横版"]
AGREE = ["行，按这个来", "可以，继续", "没问题，就这样"]

MONTHS = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="demo/data")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    os.makedirs(args.out, exist_ok=True)

    rows = []

    def add(day, text, role="user"):
        rows.append({"role": role, "content": text,
                     "ts": day.strftime("%Y-%m-%d %H:%M:%S")})

    base = datetime(2026, 6, 1, 10, 0, 0)
    # 六个月里稳定的沟通习惯：每个项目都来一轮
    for mi, month in enumerate(MONTHS):
        year, mm = [int(x) for x in month.split("-")]
        for pi, project in enumerate(PROJECTS[: 6 + mi % 4]):
            day = datetime(year, mm, 2 + (pi * 3 + mi) % 24, 9 + pi % 8, 15)
            pool = PLAIN + NEG + STRICT + SIMPLE + CORRECT
            text = project + "：" + rng.choice(pool)
            add(day, text)
            if pi % 3 == 0:
                add(day + timedelta(minutes=12), "收到，我改完发你。", role="assistant")
            if pi % 4 == 1:
                add(day + timedelta(days=1, hours=3), project + "：" + rng.choice(STRICT + CORRECT))

    # 12 月：留出期的真实判断（考题来源）
    dec = [
        ("12-01", "这个方案要不要上？先给我算一下几个版本的成本，别拍脑袋"),
        ("12-02", "不要做三个方案让我选，选一个你自己确认能落地的"),
        ("12-02", "报价拆开，哪部分多少钱，我要能对上"),
        ("12-03", "这版太花了，简单点，客户看不懂"),
        ("12-03", "可以，就这样，别再改了"),
        ("12-04", "先跑一遍打样再定，颜色差多少你有实测吗"),
        ("12-05", "别用花里胡哨的标题，土"),
        ("12-06", "重做，方向错了，我要的是竖版"),
        ("12-07", "说人话，别整术语，客户不是设计师"),
        ("12-08", "这个尺寸跟印刷厂对齐一下再给我"),
    ]
    for d, text in dec:
        mm, dd = [int(x) for x in d.split("-")]
        add(datetime(2026, mm, dd, 11, 30), text)

    # 故意放三条「脏数据」验证脱敏
    add(datetime(2026, 11, 20, 15, 0), "资料发我邮箱 lin.xiaoman@example.com，电话 13800001111")
    add(datetime(2026, 11, 21, 9, 0), "源文件在 /Users/<your-name>/Desktop/brand/ 里，自己拿")
    add(datetime(2026, 11, 22, 9, 0), "客户单号 202611220001，备注一下")

    rows.sort(key=lambda r: r["ts"])
    path = os.path.join(args.out, "messages.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("生成 %d 条 → %s" % (len(rows), os.path.abspath(path)))


if __name__ == "__main__":
    main()
