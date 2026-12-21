# -*- coding: utf-8 -*-
"""IM 持有期回撤分布（2026-12-22，回撤区间尾巴销账）。

问法：本策略（低分位入场/85% 平仓）实际持仓期要扛多深、多久 → 该备多少缓冲金。
口径：中证1000 指数代理（IM 2022-07 上市前无期货价格；基差/贴水收益不计入=保守侧），
      PE 10y 滚动分位驱动状态机：分位<50% 入场、>85% 平仓（真实规则还有 PB<50 与
      展期双段，此处单腿近似——略宽松=在市时间更多=回撤估计偏保守）。
"""
import sqlite3

import numpy as np
import pandas as pd

con = sqlite3.connect("csi1000_monitor.db")
df = pd.read_sql("SELECT date, close, pe_ttm FROM daily_valuation ORDER BY date", con)
df["date"] = pd.to_datetime(df["date"])
s = df.set_index("date")["close"]
pe = df.set_index("date")["pe_ttm"]
pct = pe.rolling(2500, min_periods=500).rank(pct=True) * 100

# ── 状态机：PE<50 入场 / PE>85 平仓 ──
pos, hold = [], False
for v in pct:
    if pd.isna(v):
        pos.append(False)
        continue
    if not hold and v < 50:
        hold = True
    elif hold and v > 85:
        hold = False
    pos.append(hold)
pos = pd.Series(pos, index=s.index).shift(1).fillna(False)  # 信号次日生效
ret = s.pct_change().fillna(0)
nav = (1 + ret * pos).cumprod()
nav[pos == False & (pos.shift(1) == False)] = np.nan  # 空仓段断开——回撤只在持仓期内部算
nav = nav.ffill()  # 重新入场从上一段末净值续（分段净值，跨空仓不算回撤）
dd = nav / nav.cummax() - 1

# ── 每轮持仓（entry→exit）的期况与期内最深回撤 ──
trades = []
in_pos = False
for d, p in pos.items():
    if p and not in_pos:
        e_d, e_px = d, s[d]
        peak, trough = e_px, e_px
        in_pos = True
    elif in_pos and p:
        peak, trough = max(peak, s[d]), min(trough, s[d])
    elif in_pos and not p:
        trades.append({"入场": e_d.date(), "出场": d.date(),
                       "入场PE分位": round(pct.asof(e_d), 0),
                       "期收益%": round((s[d] / e_px - 1) * 100, 1),
                       "期内最深%": round((trough / peak - 1) * 100, 1),
                       "入场点位": round(e_px), "出场点位": round(s[d])})
        in_pos = False
if in_pos:  # 尾部未平仓（当前持仓）
    trades.append({"入场": e_d.date(), "出场": "持仓中",
                   "入场PE分位": round(pct.asof(e_d), 0),
                   "期收益%": round((s.iloc[-1] / e_px - 1) * 100, 1),
                   "期内最深%": round((trough / peak - 1) * 100, 1),
                   "入场点位": round(e_px), "出场点位": round(s.iloc[-1])})
T = pd.DataFrame(trades)
print("== 每轮持仓期（PE 状态机，指数代理，贴水收益不计=保守）==")
print(T.to_string(index=False))

print("\n== 期内最深回撤分布 ==")
w = T["期内最深%"].astype(float)
print(f"最浅 {w.max():.1f}%｜中位 {w.median():.1f}%｜最深 {w.min():.1f}%")

# ── 持仓期日频回撤全分布（比逐轮最深更细）──
holding_dd = dd[pos]
print("\n== 持仓日回撤分位（在市所有日的 dd 分布）==")
q = holding_dd.quantile([.05, .25, .5, .75, 1.0]).round(3) * 100
print(q.to_string())
print(f"全窗最深 {holding_dd.min()*100:.1f}%（{holding_dd.idxmin().date()}）")

# ── 缓冲金换算（1 手 IM，保证金 15%，入场点位 6080 基准 12-22 持仓）──
print("\n== 缓冲金换算（1 手 IM @6080，保证金 18.2 万[15%]）==")
base = 6080 * 200
for label, d_ in (("中位持仓回撤", w.median()), ("最深持仓回撤", w.min())):
    loss = base * abs(d_) / 100
    print(f"{label} {d_:.0f}% → 浮亏 {loss/1e4:.1f} 万｜补足至风险度100% 需再备 {loss*0.85/1e4:.1f} 万"
          f"｜建议总资金 ≈ {(182400 + loss)/1e4:.0f} 万")
