import asyncio, logging, time
from datetime import datetime
from telegram import Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes
from core import *
from market import candles, ohlc
from ai import build_signal

async def fetch_prices(coins):
    prices = {}
    for coin in coins:
        try:
            prices[coin] = (await asyncio.to_thread(candles, COINS[coin], "1m", 2))[-1][2]
        except Exception:
            pass
    return prices


def panel_text(uid, prices):
    a = db.execute("SELECT auto_on FROM auto WHERE uid=?", (uid,)).fetchone()
    on = bool(a and a["auto_on"])
    L = [f"📊 PANEL · {datetime.now(UZT):%H:%M:%S} · avto: {'YOQIQ' if on else 'ochiq emas'}", "", "🧠 AI TAHLIL"]
    for coin in COINS:
        sg = ANALYSIS.get(coin)
        if not sg:
            L.append(f"⏳ {coin}: tahlil kutilmoqda...")
            continue
        em = {"BUY": "🟢", "SELL": "🔴", "WAIT": "⏸"}[sg["action"]]
        L.append(f"{em} {coin} {sg['action']} {sg['conf']}% · {sg['price']:,.2f}")
        if sg["reason"]:
            L.append(f"   {sg['reason'][:90]}")
    L += ["", "💼 OCHIQ SAVDOLAR"]
    rows = db.execute("SELECT * FROM pos WHERE uid=? AND open=1", (uid,)).fetchall()
    total = 0.0
    if not rows:
        L.append("Hozircha yo'q.")
    for p in rows:
        price = prices.get(p["coin"])
        if price is None:
            L.append(f"#{p['id']} {p['coin']} {p['side']} @ {p['entry']:,.2f} | PnL: ?")
            continue
        pnl = pnl_of(p, price)
        total += pnl
        L.append(f"#{p['id']} {p['coin']} {p['side']} @ {p['entry']:,.2f}\n   SL {p['sl']:,.2f} | TP {p['tp']:,.2f} | {pnl:+.2f} USDT")
    L += ["", f"Balans: {balance(uid):.2f} USDT | Ochiq PnL: {total:+.2f}", WARN]
    return "\n".join(L)


async def panel_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    balance(uid)
    coins = {r["coin"] for r in db.execute("SELECT coin FROM pos WHERE uid=? AND open=1", (uid,))}
    m = await update.effective_message.reply_text(panel_text(uid, await fetch_prices(coins)))
    db.execute("INSERT INTO auto(uid,chat,msg) VALUES(?,?,?) ON CONFLICT(uid) DO UPDATE SET chat=excluded.chat, msg=excluded.msg",
               (uid, m.chat_id, m.message_id))
    db.commit()


async def auto_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    balance(uid)
    off = bool(ctx.args) and ctx.args[0].lower() == "off"
    db.execute("INSERT INTO auto(uid,auto_on) VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET auto_on=excluded.auto_on",
               (uid, 0 if off else 1))
    db.commit()
    if off:
        return await update.effective_message.reply_text("Avto rejim o'chirildi. Ochiq savdolar SL/TP bilan davom etadi.")
    await update.effective_message.reply_text(
        f"🤖 Avto rejim YOQILDI (demo). Bot har {AUTO_MIN} daqiqada BTC, ETH, SOL va OLTINni tahlil qiladi, "
        f"signal bo'lsa har biriga balansning {int(AUTO_SHARE * 100)}% i bilan savdo ochadi. Panel 30 soniyada yangilanadi.")
    await panel_cmd(update, ctx)


async def auto_cycle(ctx: ContextTypes.DEFAULT_TYPE):
    users = db.execute("SELECT uid FROM auto WHERE auto_on=1").fetchall()
    if not users:
        return  # avto rejim yoqilmagan bo'lsa AI so'rovlari behuda sarflanmaydi
    for coin in COINS:
        try:
            ANALYSIS[coin] = await asyncio.to_thread(build_signal, coin)
        except Exception:
            logging.exception("avto tahlil xato: %s", coin)
    for u in users:
        uid = u["uid"]
        for coin, sg in ANALYSIS.items():
            if sg["action"] == "WAIT":
                continue
            if db.execute("SELECT 1 FROM pos WHERE uid=? AND coin=? AND open=1", (uid, coin)).fetchone():
                continue
            last = db.execute("SELECT cts FROM pos WHERE uid=? AND coin=? AND open=0 AND pnl<0 ORDER BY cts DESC LIMIT 1",
                              (uid, coin)).fetchone()
            if last and time.time() - (last["cts"] or 0) < COOLDOWN_MIN * 60:
                continue  # zarardan keyin shu aktivda pauza
            r = open_position(uid, coin, sg["action"], sg["price"], sg["sl_d"], sg["tp_d"], AUTO_SHARE)
            if r:
                await ctx.bot.send_message(
                    uid, f"🤖 Avto: #{r[0]} {coin} {sg['action']} @ {sg['price']:,.2f} | SL {r[2]:,.2f} | TP {r[3]:,.2f}")


async def monitor(ctx: ContextTypes.DEFAULT_TYPE):
    rows = db.execute("SELECT * FROM pos WHERE open=1").fetchall()
    prices, bars = {}, {}
    for coin in {r["coin"] for r in rows}:
        try:
            bars[coin] = await asyncio.to_thread(ohlc, COINS[coin], "1m", 3)
            prices[coin] = bars[coin][-1]["close"]
        except Exception:
            pass
    for p in rows:
        recent = [x for x in bars.get(p["coin"], []) if x["time"] + 60 > (p["ts"] or 0)]
        if not recent:
            continue
        lo, hi = min(x["low"] for x in recent), max(x["high"] for x in recent)  # shamning soyasi (wick) ham hisobga olinadi
        if p["side"] == "BUY":
            sl_hit, tp_hit = lo <= p["sl"], hi >= p["tp"]
        else:
            sl_hit, tp_hit = hi >= p["sl"], lo <= p["tp"]
        hit = "SL" if sl_hit else "TP" if tp_hit else None  # ikkalasi bo'lsa, ehtiyotkorlik bilan SL
        if hit:
            level = p["sl"] if hit == "SL" else p["tp"]
            pnl = close_pos(p, level)
            em = "🎯" if hit == "TP" else "🛑"
            await ctx.bot.send_message(
                p["uid"], f"{em} #{p['id']} {p['coin']} {p['side']}: {hit} ishladi @ {level:,.2f}\nNatija: {pnl:+.2f} USDT (komissiya bilan)")
    # jonli panellarni yangilash
    for a in db.execute("SELECT * FROM auto WHERE msg IS NOT NULL").fetchall():
        try:
            await ctx.bot.edit_message_text(panel_text(a["uid"], prices), chat_id=a["chat"], message_id=a["msg"])
        except BadRequest:
            pass  # matn o'zgarmagan yoki xabar o'chirilgan
        except Exception:
            logging.exception("panel yangilash xato")
  
