import asyncio, logging
from telegram import Update, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Kb, WebAppInfo
from telegram.ext import ContextTypes
from core import *
from market import candles
from ai import build_signal

def start_kb():
    rows = [[Btn(c, callback_data=f"sig:{c}") for c in COINS]]
    if WEBAPP_URL:
        rows.insert(0, [Btn("📊 Mini ilovani ochish", web_app=WebAppInfo(url=WEBAPP_URL))])
    return Kb(rows)


def coin_kb(prefix):
    return Kb([[Btn(c, callback_data=f"{prefix}:{c}") for c in COINS]])


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    balance(update.effective_user.id)
    await update.effective_message.reply_text(
        "Salom! Men AI signal va demo savdo botiman.\n\n"
        "/avto - avto rejim + jonli panel (AI o'zi savdo qiladi)\n/panel - jonli panel\n/avto off - avto rejimni o'chirish\n/signal - signal olish\n/pozitsiya - ochiq pozitsiyalar\n/balans - demo balans\n/reset - demo'ni boshidan boshlash\n\n"
        f"Demo balans: {START_BALANCE:.0f} USDT. Tanlang:\n\n{WARN}",
        reply_markup=start_kb())


async def signal_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.args and ctx.args[0].upper() in COINS:
        return await send_signal(update.effective_message, ctx, ctx.args[0].upper())
    await update.effective_message.reply_text("Qaysi aktiv?", reply_markup=coin_kb("sig"))


async def send_signal(msg, ctx, coin):
    wait = await msg.reply_text(f"⏳ {coin} tahlil qilinmoqda...")
    try:
        s = await asyncio.to_thread(build_signal, coin)
    except Exception as e:
        logging.exception("signal xato")
        return await wait.edit_text(f"Xatolik: {str(e)[:300]}")
    ctx.user_data.setdefault("sig", {})[coin] = s
    if s["action"] == "WAIT":
        text = f"{coin}: {s['price']:,.2f} USDT\n⏸ Hozircha kutish (WAIT)\n{s['reason']}\n\n{WARN}"
        return await wait.edit_text(text)
    em = "🟢" if s["action"] == "BUY" else "🔴"
    text = (f"{coin}: {s['price']:,.2f} USDT\n{em} {s['action']} (ishonch {s['conf']}%)\n"
            f"Stop loss: {s['sl']:,.2f}\nTake profit: {s['tp']:,.2f}\n\n{s['reason']}\n\n{WARN}")
    await wait.edit_text(text, reply_markup=Kb([[Btn("📈 Demo'da ochish", callback_data=f"open:{coin}")]]))


async def open_pos(q, ctx, coin):
    s = ctx.user_data.get("sig", {}).get(coin)
    if not s or s["action"] == "WAIT":
        return await q.message.reply_text("Signal eskirgan. /signal bilan yangisini oling.")
    price = (await asyncio.to_thread(candles, COINS[coin], "1m", 2))[-1][2]
    r = open_position(q.from_user.id, coin, s["action"], price, s["sl_d"], s["tp_d"], RISK_SHARE)
    if not r:
        return await q.message.reply_text("Balans yetarli emas. /reset")
    pid, margin, sl, tp = r
    await q.message.reply_text(
        f"✅ Demo pozitsiya #{pid} ochildi\n{coin} {s['action']} @ {price:,.2f}\n"
        f"Hajm: {margin:.2f} USDT\nSL: {sl:,.2f} | TP: {tp:,.2f}\nBot SL/TP'ni o'zi kuzatadi.")


async def positions(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    rows = db.execute("SELECT * FROM pos WHERE uid=? AND open=1", (uid,)).fetchall()
    if not rows:
        return await update.effective_message.reply_text("Ochiq pozitsiya yo'q.")
    for p in rows:
        try:
            price = (await asyncio.to_thread(candles, COINS[p["coin"]], "1m", 2))[-1][2]
            now = f"{pnl_of(p, price):+.2f} USDT"
        except Exception:
            now = "?"
        await update.effective_message.reply_text(
            f"#{p['id']} {p['coin']} {p['side']} @ {p['entry']:,.2f}\nSL {p['sl']:,.2f} | TP {p['tp']:,.2f}\nHozir: {now}",
            reply_markup=Kb([[Btn("❌ Yopish", callback_data=f"close:{p['id']}")]]))


async def close_btn(q, pid):
    p = db.execute("SELECT * FROM pos WHERE id=? AND uid=? AND open=1", (pid, q.from_user.id)).fetchone()
    if not p:
        return await q.message.reply_text("Pozitsiya topilmadi yoki yopilgan.")
    price = (await asyncio.to_thread(candles, COINS[p["coin"]], "1m", 2))[-1][2]
    pnl = close_pos(p, price)
    await q.message.reply_text(f"Pozitsiya #{pid} yopildi: {pnl:+.2f} USDT")


async def bal_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    b = balance(uid)
    inv = db.execute("SELECT COALESCE(SUM(margin),0) FROM pos WHERE uid=? AND open=1", (uid,)).fetchone()[0]
    total = db.execute("SELECT COALESCE(SUM(pnl),0) FROM pos WHERE uid=? AND open=0", (uid,)).fetchone()[0]
    await update.effective_message.reply_text(
        f"Bo'sh balans: {b:.2f} USDT\nPozitsiyalarda: {inv:.2f} USDT\nYopilgan savdolardan jami: {total:+.2f} USDT")


async def reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    db.execute("DELETE FROM pos WHERE uid=?", (uid,))
    db.execute("INSERT OR REPLACE INTO users VALUES(?,?)", (uid, START_BALANCE))
    db.commit()
    await update.effective_message.reply_text(f"Demo qayta boshlandi: {START_BALANCE:.0f} USDT.")


async def buttons(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    kind, val = q.data.split(":")
    if kind == "sig":
        await send_signal(q.message, ctx, val)
    elif kind == "open":
        await open_pos(q, ctx, val)
    elif kind == "close":
        await close_btn(q, int(val))
  
