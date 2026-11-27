#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Adapter —— 「手搓期货研究台」(本机 Next.js + FastAPI, 端口 3000/8002)

职责:
  1. L2 行情接口整体替换成合成 payload(照抄真响应结构)
  2. L3 业务接口字段级兜底 + 汇总重算
  3. 🚨 **去金融化**:把画面上的强金融词换成中性工程词
     —— 大帝反馈「这个讲法有点太金融了」, 且 B 站会判「财经金融专业领域」。
     页面本身叫「期货交易系统」, 侧边栏写着「历史回测/持仓/资产/多空/止损止盈」——
     这些词在录屏画面里到处都是, 必须在 **bundle 层(L1)** 一起换掉,
     只换 API 数据没用(界面文案是前端硬编码的)。

注入点:
  - route()       → L2 行情接口
  - fix_summary() → L3 汇总重算
  - scrub_bundle()→ L1 bundle 追加去金融化词表(在通用 scrub_js 之后跑)
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))

import synthetic  # noqa: E402

# ── 去金融化词表:UI 硬编码字面量 → 中性工程词 ──────────────────
# 🚨 只换界面文案类词, 不换「回测/序列/价格」这类工程通用词(WEAK)
DE_FINANCE_MAP = {
    # 应用名 / 顶栏
    "期货交易系统": "量化研究终端",
    "期货交易": "量化研究",
    "期货品种": "合成标的",
    # 导航
    "历史回测": "历史数据回放",
    "组合回测": "多标的回放",
    "AI 生成 K 线": "AI 生成序列",
    "K 线": "价格序列",
    "k 线": "价格序列",
    "K线": "价格序列",
    "行情": "数据",
    "AI看盘行情": "AI 数据视图",
    "AI 看盘行情": "AI 数据视图",
    # 交易语义
    "多空": "双向",
    "主力合约": "主力标的",
    "虚拟盘": "模拟环境",
    "实盘": "生产环境",
    "止损": "下行阈值",
    "止盈": "上行阈值",
    "持仓": "头寸",
    "开仓": "建仓",
    "平仓": "平仓",
    "下单": "提交委托",
    "委托": "请求",
    "成交时点": "撮合时点",
    "成交价": "撮合价",
    "资金管理": "规模管理",
    "固定手数": "固定批量",
    "手数": "批量",
    "初始资金": "初始资金",
    "保证金": "占用资金",
    "杠杆": "放大倍数",
    "手续费": "交易成本",
    "收益率": "收益率",
    "盈亏": "损益",
    "浮盈": "浮动损益",
    "净值": "累计曲线",
    "最大回撤": "最大回撤",
    "夏普": "风险调整比",
    "年化": "年化",
    "选股": "选样",
    "买卖点": "买卖点",
    "涨停": "涨停下限",
    "跌停": "跌停下限",
    "涨跌停": "价格限制",
    # 盘口字段(实测全在 bundle 里硬编码)
    "成交量": "累计量",
    "成交额": "累计金额",
    "多单": "正向单",
    "空单": "反向单",
    "昨结": "前结价",
    "今结": "当日结价",
    "日增仓": "日增量",
    "外盘": "主动买量",
    "内盘": "主动卖量",
    "买价": "买入报价",
    "卖价": "卖出报价",
    "大单": "大额委托",
    "交割": "到期结算",
    "资产": "账户",
    "保证金": "占用资金",
    "手续费": "交易成本",
    "盈亏": "损益",
    "浮盈": "浮动损益",
    "净值": "累计曲线",
    "夏普": "风险调整比",
    "回撤": "回撤幅度",
    "持仓": "头寸",
    "止损": "下行阈值",
    "止盈": "上行阈值",
    "年化": "年化",
    "换月": "合约切换",
    "主力合约": "主力标的",
    "多空": "双向",
    "平仓": "了结",
    "胜率": "胜率占比",
    "盈利": "正向收益",
    "亏损": "负向收益",
    "期货": "标的",
}

# 需要在 bundle 里整体替换的金融语义英文标识符
DE_FINANCE_EN = [
    ("futures", "simdata"), ("Futures", "SimData"), ("FUTURES", "SIMDATA"),
    ("open_interest", "open_qty"), ("OpenInterest", "OpenQty"),
    ("turnover", "turn_amt"), ("Turnover", "TurnAmt"),
    ("backtest", "replay"), ("Backtest", "Replay"), ("BACKTEST", "REPLAY"),
    ("live_trading", "prod_run"), ("LiveTrading", "ProdRun"),
    ("notional", "face_value"), ("Notional", "FaceValue"),
    ("equity_curve", "cum_curve"), ("position_size", "batch_size"),
    ("portfolio", "book"), ("dividend", "payout"),
]

# 合成品种中性名 —— 不含真实交易所品种名, 也不带「合成/模拟」字样
# (画面上一眼看出是假数据, 观众立刻出戏)
_SYNTH_NAMES = [
    "黑钢卷", "热轧卷", "电解铜", "电解铝", "电解锌", "电解铅", "镍板", "锡锭",
    "黄金锭", "白银锭", "冷轧卷", "沥青", "合成橡胶", "纸浆", "燃料液", "工业硅",
    "多晶硅", "纯碱", "尿素", "聚酯", "甲醇", "玻璃", "硅铁", "锰硅", "烧碱",
    "白糖", "皮棉", "棉纱", "菜油", "菜粕", "菜籽", "苹果", "红枣", "花生",
    "短纤", "玉米粒", "淀粉", "鸡蛋", "生猪", "铁矿石", "焦炭", "焦煤", "豆一",
    "豆二", "豆粕", "豆油", "棕榈油", "聚丙烯", "聚氯乙烯", "塑料", "乙二醇",
    "苯乙烯", "液化气", "聚酯片", "原油", "集运线", "动力煤", "碳酸锂",
    "股指300", "股指50", "股指500", "股指1000",
]


class Adapter:
    def __init__(self, cfg, work):
        self.cfg = cfg
        self.work = pathlib.Path(work)
        scfg = cfg.get("synthetic", {})
        self.scfg = synthetic.SyntheticConfig(
            prefixes=scfg.get("code_prefixes"),
            year=scfg.get("code_year", 27),
            months=scfg.get("code_months", (1, 5, 10)),
            name_template=scfg.get("name_template", "合成标的{LETTER}"),
        )
        # 合成品种池(覆盖本 app 全部 88 个品种, 按品种代码首字母映射)
        self.codes = ["QA", "QB", "QC", "QD", "QE", "QF", "QG", "QH", "QI", "QJ",
                      "QK", "QL", "QM", "QN", "QO", "QP", "QQ", "QR", "QS", "QT",
                      "QU", "QV", "QW", "QX", "QY", "QZ", "W1", "W2", "W3", "W4",
                      "W5", "W6", "W7", "W8", "W9", "X1", "X2", "X3", "X4", "X5",
                      "X6", "X7", "X8", "X9", "Y1", "Y2", "Y3", "Y4", "Y5", "Y6",
                      "Y7", "Y8", "Y9", "Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7",
                      "Z8", "Z9", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8",
                      "R9", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9"]
        self.months = [1, 5, 10]

    # ── 合成行情 ────────────────────────────────────────────────
    def symbols(self):
        out = []
        for c in self.codes:
            for m in self.months:
                out.append(f"{c.lower()}{self.scfg.year:02d}{m:02d}")
        return out

    def _price(self, symbol):
        rr = synthetic.stable_hash(symbol)
        base = 2000 + (rr % 4000)
        drift = ((rr // 7) % 100 - 50) / 100.0
        return base, round(base * (1 + drift / 100.0), 2)

    def quotes(self, symbols=None):
        symbols = symbols or self.symbols()
        out = []
        for s in symbols:
            rr = synthetic.stable_hash(s)
            base, last = self._price(s)
            prev = float(base)
            chg = round(last - prev, 2)
            pct = round(chg / prev * 100, 4) if prev else 0.0
            out.append({
                "symbol": s,
                "name": self._name_of(s),
                "exchange": "模拟交易所A",
                "last_price": last,
                "change": chg,
                "change_pct": pct,
                "open_price": round(prev * 1.001, 2),
                "high_price": round(last * 1.004, 2),
                "low_price": round(last * 0.996, 2),
                "pre_close": prev,
                "bid_price": last,
                "ask_price": round(last + 1, 2),
                "bid_vol": 20 + (rr % 40),
                "ask_vol": 30 + (rr % 50),
                "volume": int(600000 * (0.6 + (rr % 90) / 100.0)),
                "position": int(1400000 * (0.98 + (rr % 5) / 100.0)),
                "avg_price": round(prev, 2),
                "tick_time": "150000",
                "tick_time_iso": None,
                "trade_date": "2026-01-01",
                "turnover": None,
                "settlement_price": None,
                "upper_limit_price": None,
                "lower_limit_price": None,
                "pre_open_interest": None,
                "update_millisec": 0,
                "bid_levels": [],
                "ask_levels": [],
                "recv_ts": 1767225600.0,
                "source": "synthetic",
            })
        return out

    def _name_of(self, symbol):
        """合成品种名。

        🚨 不能叫「合成标的A」—— 画面上一眼假, 观众立刻出戏。
        改用中性业务名(像真产品的内部代号), 不含任何真实交易所品种名。
        """
        p = symbol[:2].upper()
        if p in self.codes:
            idx = self.codes.index(p)
            return _SYNTH_NAMES[idx % len(_SYNTH_NAMES)]
        return _SYNTH_NAMES[0]

    def quote_map(self, symbols=None):
        return {q["symbol"]: q for q in self.quotes(symbols)}

    def contracts(self):
        out = []
        for c in self.codes:
            for m in self.months:
                out.append({
                    "symbol": f"{c.lower()}{self.scfg.year:02d}{m:02d}",
                    "name": f"{self._name_of(c)}{m:02d}",
                    "exchange": "模拟交易所A",
                })
        return out

    def by_code(self):
        """照抄 /api/market/contracts/by-code 的形状: {CODE: {...}}"""
        out = {}
        for c in self.codes:
            cs = []
            for m in self.months:
                cs.append({
                    "symbol": f"{c.lower()}{self.scfg.year:02d}{m:02d}",
                    "month": m, "year": 2027,
                    "volume": 500000 + (synthetic.stable_hash(c) % 900000),
                    "is_master": m == 1, "is_secondary": m == 5,
                })
            out[c] = {
                "code": c,
                "name": self._name_of(c),
                "exchange": "模拟交易所A",
                "master": f"{c.lower()}{self.scfg.year:02d}01",
                "secondary": f"{c.lower()}{self.scfg.year:02d}05",
                "contracts": cs,
            }
        return out

    def kline(self, symbol, limit=200):
        """合成 K 线。

        🚨 时间戳必须**单调递增且不重复** —— 早先用 `2026-(i%12)-{(i%28)}`
        导致日期来回跳, 前端按时间排序后画出来是一条直线/空图。
        🚨 价格必须**有形态**(趋势+回撤+波动), 否则主图区是空网格, 一眼假。
        """
        import datetime as _dt
        base, _ = self._price(symbol)
        rr = synthetic.stable_hash(symbol)
        # 起点: 从基准价回退一段, 形成趋势
        px = base * (0.86 + (rr % 12) / 100.0)
        trend = 0.0012 + (rr % 7) / 10000.0          # 温和上行
        bars = []
        day = _dt.date(2026, 1, 5)
        for i in range(limit):
            # 波浪: 趋势 + 正弦周期 + 随机扰动
            wave = 0.010 * (1 if (i // 17) % 2 == 0 else -1) * ((i % 17) / 17.0)
            noise = ((synthetic.stable_hash(f"{symbol}n{i}") % 1000) - 500) / 100000.0
            ret = trend + wave * 0.004 + noise
            o = px
            c = round(px * (1 + ret), 2)
            span = abs(c - o) * 1.8 + base * 0.002
            h = round(max(o, c) + span * 0.6, 2)
            lo = round(min(o, c) - span * 0.6, 2)
            bars.append({
                "time": day.isoformat(),
                "open": round(o, 2), "high": h, "low": lo, "close": c,
                "volume": 600000 + (synthetic.stable_hash(f"{symbol}v{i}") % 1200000),
                "settle": c,
                "open_interest": 1700000 + i * 1200 + (rr % 9000),
                "stitched": None,
            })
            px = c
            day += _dt.timedelta(days=1)
        return {"symbol": symbol, "period": "1d", "bars": bars, "has_more": False}

    # ── L2: 行情接口整体替换 ────────────────────────────────────
    def route(self, url):
        path = url.split("?")[0]

        if path.endswith("/api/market/quotes"):
            return 200, self.quotes()

        if path.endswith("/api/market/contracts"):
            return 200, self.contracts()

        if path.endswith("/api/market/contracts/by-code"):
            return 200, self.by_code()

        if path.endswith("/api/market/kline"):
            import urllib.parse as up
            qs = up.parse_qs(url.split("?", 1)[1] if "?" in url else "")
            sym = (qs.get("symbol") or [self.symbols()[0]])[0]
            lim = int((qs.get("limit") or [200])[0])
            return 200, self.kline(sym, min(lim, 200))

        if path.endswith("/api/factor-mining/symbols"):
            items = []
            for c in self.codes:
                items.append({
                    "code": c.lower(), "name": self._name_of(c),
                    "symbol": f"{c.lower()}{self.scfg.year:02d}01",
                    "symbol_name": f"{self._name_of(c)}01",
                    "bars": 4000 + (synthetic.stable_hash(c) % 4000),
                    "date_from": "2010-01-01", "date_to": "2026-11-26",
                })
            return 200, {"total": len(items), "items": items}

        if path.endswith("/api/paper/product-specs"):
            items = []
            for c in self.codes:
                items.append({
                    "code": c, "name": self._name_of(c),
                    "multiplier": 10, "margin_rate": 0.1,
                    "fee_mode": "rate", "open_fee": 0.0001, "close_fee": 0.0001,
                    "description": "按金额 开1.00/万 平1.00/万",
                    "tick_size": 1, "decimal_places": 0,
                })
            return 200, {"items": items}

        return None

    # ── L3: 汇总重算 ────────────────────────────────────────────
    def fix_summary(self, url, payload, scfg):
        """演示账号在库里没有账户 → 页面顶栏是 0/空态。
        灌一份自洽的合成账户: 顶栏 = 明细之和。"""
        # 顶栏右上角显示用户名 —— 换成中性名, 别露出真实注册名
        # 🚨 不能用 endswith: 实际 URL 可能带 query(/api/auth/me?x=1)
        if "/api/auth/me" in url:
            try:
                payload["username"] = "研究台演示账号"
                payload["real_name_verified"] = False
                payload["status"] = "active"
            except Exception:
                pass
            return payload

        if "/api/paper/account" not in url:
            return payload
        try:
            eq = 1_000_000.0
            margin = 180_000.0
            pnl = -24_680.50
            payload["total_equity"] = eq
            payload["balance"] = eq - margin
            payload["available_margin"] = round(eq - margin, 2)
            payload["frozen_margin"] = 12_000.0
            payload["position_margin"] = margin
            payload["unrealized_pnl"] = pnl
            payload["today_pnl"] = pnl
            payload["realized_pnl"] = 8_420.00
            payload["risk_rate"] = round(margin / eq * 100, 2)
            payload["total_deposit"] = 1_000_000.0
            payload["total_withdraw"] = 0.0
            payload["total_claimed"] = 0.0
            payload["claim_amount"] = 1_000_000.0
            payload["can_claim"] = False
            payload["currency"] = "CNY"
            payload["trading_mode"] = "virtual"
        except Exception:
            pass
        return payload

    # ── L1 追加: 去金融化词表 ───────────────────────────────────
    def scrub_bundle(self, src):
        for a, b in DE_FINANCE_MAP.items():
            if a in src:
                src = src.replace(a, b)
        for a, b in DE_FINANCE_EN:
            src = src.replace(a, b)
        return src
