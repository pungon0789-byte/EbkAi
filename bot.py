import os, json, sqlite3, asyncio, logging
import requests
from telegram import Update, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Kb
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.environ["BOT_TOKEN"]
# AI provayder: OLLAMA_API_KEY bo'lsa Ollama, aks holda Claude (ANTHROPIC_API_KEY)
AI_PROVIDER = os.getenv("AI_PROVIDER", "ollama" if os.getenv("OLLAMA_API_KEY") else "claude")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gpt-oss:120b")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-5-5")
_claude = None


def ask_ai(system, prompt):
    global _claude
    if AI_PROVIDER == "ollama":
        r = requests.post(
            "https://ollama.com/api/chat",
            headers={"Authorization": f"Bearer {os.environ['OLLAMA_API_KEY']}"},
            json={"model": OLLAMA_MODEL, "stream": False,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": prompt}]},
            timeout=90)
        r.raise_for_status()
        return r.json()["message"]["content"]
    if _claude is None:
        from anthropic import Anthropic
        _claude = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    r = _claude.messages.create(model=CLAUDE_MODEL, max_tokens=300, system=system,
                                messages=[{"role": "user", "content": prompt}])
    return r.content[0].text

START_BALANCE = 10000.0   # demo balans (USDT)
RISK_SHARE = 0.10        # har bir pozitsiyaga balansning 10% i
COINS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT", "OLTIN": "PAXGUSDT"}  # OLTIN = PAXG (oltin tokeni)
WARN = "⚠️ Bu DEMO. Signal moliyaviy maslahat emas, AI xato qilishi mumkin."

# ---------- DB ----------
db = sqlite3.connect(os.getenv("DB_PATH", "bot.db"), check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, balance REAL);
CREATE TABLE IF NOT EXISTS pos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, coin TEXT, side TEXT,
  entry REAL, qty REAL, margin REAL, sl REAL, tp REAL, open INTEGER DEFAULT 1, pnl REAL DEFAULT 0);
""")


def balance(uid):
    db.execute("INSERT OR IGNORE INTO users VALUES(?,?)", (uid, START_BALANCE))
    db.commit()
    return db.execute("SELECT balance FROM users WHERE id=?", (uid,)).fetchone()[0]


def set_balance(uid, v):
    db.execute("UPDATE users SET balance=? WHERE id=?", (v, uid))
    db.commit()


def pnl_of(p, price):
    d = price - p["entry"] if p["side"] == "BUY" else p["entry"] - price
    return d * p["qty"]


def close_pos(p, price):
    pnl = pnl_of(p, price)
    db.execute("UPDATE pos SET open=0, pnl=? WHERE id=?", (pnl, p["id"]))
    set_balance(p["uid"], balance(p["uid"]) + p["margin"] + pnl)
    return pnl


# ---------- Bozor ma'lumoti (ochiq API, hisob kerak emas) ----------
def candles(symbol, interval="1h", limit=120):
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/klines",
                         params={"symbol": symbol, "interval": interval, "limit": limit}, timeout=10)
        r.raise_for_status()
        return [(float(k[2]), float(k[3]), float(k[4])) for k in r.json()]  # high, low, close
    except Exception as e:
        logging.warning("binance data xato: %s", e)
    iv = {"1h": "60", "1m": "1"}[interval]
    r = requests.get("https://api.bybit.com/v5/market/kline",
                     params={"category": "spot", "symbol": symbol, "interval": iv, "limit": limit}, timeout=10)
    r.raise_for_status()
    rows = r.json()["result"]["list"][::-1]
    return [(float(k[2]), float(k[3]), float(k[4])) for k in rows]


def ema(v, n):
    k = 2 / (n + 1)
    e = v[0]
    for x in v[1:]:
        e = x * k + e * (1 - k)
    return e


def rsi(c, n=14):
    g = l = 0
    for i in range(-n, 0):
        d = c[i] - c[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    return 100 if l == 0 else 100 - 100 / (1 + g / l)


def atr(h, l, c, n=14):
    tr = [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(-n, 0)]
    return sum(tr) / n


# ---------- AI signal ----------
def build_signal(coin):
    h, l, c = zip(*candles(COINS[coin]))
    price = c[-1]
    ind = {
        "price": round(price, 4), "ema20": round(ema(c, 20), 4), "ema50": round(ema(c, 50), 4),
        "rsi14": round(rsi(c), 1), "atr14": round(atr(h, l, c), 4),
        "change_24h_pct": round((price / c[-24] - 1) * 100, 2),
    }
    prompt = (f"{coin} 1 soatlik shamlar bo'yicha indikatorlar:\n{json.dumps(ind)}\n\n"
              'Faqat JSON qaytar: {"action":"BUY|SELL|WAIT","confidence":0-100,"reason":"1-2 qisqa gap, o\'zbekcha"}. '
              "Aniq trend bo'lmasa WAIT de. Ishonchni oshirib yuborma.")
    txt = ask_ai("Sen ehtiyotkor texnik tahlilchisan. Faqat JSON javob ber.", prompt)
    j = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    action = str(j.get("action", "WAIT")).upper()
    if action not in ("BUY", "SELL"):
        action = "WAIT"
    a = ind["atr14"]
    sl_d, tp_d = 1.5 * a, 3 * a  # risk:foyda = 1:2
    sig = {"coin": coin, "action": action, "price": price, "sl_d": sl_d, "tp_d": tp_d,
           "conf": j.get("confidence", 0), "reason": j.get("reason", "")}
    if action == "BUY":
        sig["sl"], sig["tp"] = price - sl_d, price + tp_d
    elif action == "SELL":
        sig["sl"], sig["tp"] = price + sl_d, price - tp_d
    return sig


# ---------- Handlers ----------
def coin_kb(prefix):
    return Kb([[Btn(c, callback_data=f"{prefix}:{c}") for c in COINS]])


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    balance(update.effective_user.id)
    await update.effective_message.reply_text(
        "Salom! Men AI signal va demo savdo botiman.\n\n"
        "/signal - signal olish\n/pozitsiya - ochiq pozitsiyalar\n/balans - demo balans\n/reset - demo'ni boshidan boshlash\n\n"
        f"Demo balans: {START_BALANCE:.0f} USDT. Tanlang:\n\n{WARN}",
        reply_markup=coin_kb("sig"))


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
        return await wait.edit_text("Xatolik: ma'lumot yoki AI javob bermadi. Birozdan keyin urinib ko'ring.")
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
    uid = q.from_user.id
    bal = balance(uid)
    margin = bal * RISK_SHARE
    if margin < 5:
        return await q.message.reply_text("Balans yetarli emas. /reset")
    price = (await asyncio.to_thread(candles, COINS[coin], "1m", 2))[-1][2]
    sign = 1 if s["action"] == "BUY" else -1
    sl, tp = price - sign * s["sl_d"], price + sign * s["tp_d"]
    cur = db.execute("INSERT INTO pos(uid,coin,side,entry,qty,margin,sl,tp) VALUES(?,?,?,?,?,?,?,?)",
                     (uid, coin, s["action"], price, margin / price, margin, sl, tp))
    db.commit()
    set_balance(uid, bal - margin)
    await q.message.reply_text(
        f"✅ Demo pozitsiya #{cur.lastrowid} ochildi\n{coin} {s['action']} @ {price:,.2f}\n"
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


# ---------- SL/TP kuzatuvchi ----------
async def monitor(ctx: ContextTypes.DEFAULT_TYPE):
    rows = db.execute("SELECT * FROM pos WHERE open=1").fetchall()
    prices = {}
    for coin in {r["coin"] for r in rows}:
        try:
            prices[coin] = (await asyncio.to_thread(candles, COINS[coin], "1m", 2))[-1][2]
        except Exception:
            pass
    for p in rows:
        price = prices.get(p["coin"])
        if price is None:
            continue
        if p["side"] == "BUY":
            hit = "SL" if price <= p["sl"] else "TP" if price >= p["tp"] else None
        else:
            hit = "SL" if price >= p["sl"] else "TP" if price <= p["tp"] else None
        if hit:
            pnl = close_pos(p, price)
            em = "🎯" if hit == "TP" else "🛑"
            await ctx.bot.send_message(
                p["uid"], f"{em} #{p['id']} {p['coin']} {p['side']}: {hit} ishladi @ {price:,.2f}\nNatija: {pnl:+.2f} USDT")


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("signal", signal_cmd))
    app.add_handler(CommandHandler("pozitsiya", positions))
    app.add_handler(CommandHandler("balans", bal_cmd))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CallbackQueryHandler(buttons))
    app.job_queue.run_repeating(monitor, interval=30, first=15)
    app.run_polling()


if __name__ == "__main__":
    main()
          
