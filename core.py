import os, time, sqlite3, logging
from datetime import timezone, timedelta

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.environ["BOT_TOKEN"]

START_BALANCE = 1000.0   # demo balans (USDT)
RISK_SHARE = 0.10        # har bir pozitsiyaga balansning 10% i
COINS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT", "OLTIN": "PAXGUSDT"}  # OLTIN = PAXG (oltin tokeni)
AUTO_MIN = int(os.getenv("AUTO_MIN", "30"))   # avto tahlil oralig'i (daqiqa)
AUTO_SHARE = 0.05                             # avto savdoda har bir aktivga balansning 5% i
UZT = timezone(timedelta(hours=5))
WEBAPP_URL = os.getenv("WEBAPP_URL", "").rstrip("/")   # Railway domeni, masalan https://xxx.up.railway.app
PORT = int(os.getenv("PORT", "8080"))
FEE = 0.001                                   # birja komissiyasi: har tomonga 0.1%
COOLDOWN_MIN = 60                             # zarar bilan yopilgach, shu aktivga avto savdo pauzasi (daqiqa)
ANALYSIS = {}                                 # coin -> oxirgi AI signal (hamma uchun umumiy)
WARN = "⚠️ Bu DEMO. Signal moliyaviy maslahat emas, AI xato qilishi mumkin."

# ---------- DB ----------
db = sqlite3.connect(os.getenv("DB_PATH", "bot.db"), check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, balance REAL);
CREATE TABLE IF NOT EXISTS pos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, coin TEXT, side TEXT,
  entry REAL, qty REAL, margin REAL, sl REAL, tp REAL, open INTEGER DEFAULT 1, pnl REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS auto(uid INTEGER PRIMARY KEY, auto_on INTEGER DEFAULT 0, chat INTEGER, msg INTEGER);
""")
for _col in ("ts", "cts"):  # ochilgan va yopilgan vaqt (eski bazaga ham qo'shiladi)
    try:
        db.execute(f"ALTER TABLE pos ADD COLUMN {_col} REAL DEFAULT 0")
    except sqlite3.OperationalError:
        pass
db.commit()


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
    fee = FEE * (p["margin"] + p["qty"] * price)   # kirish va chiqish komissiyasi
    pnl = pnl_of(p, price) - fee
    db.execute("UPDATE pos SET open=0, pnl=?, cts=? WHERE id=?", (pnl, time.time(), p["id"]))
    set_balance(p["uid"], balance(p["uid"]) + p["margin"] + pnl)
    return pnl


def open_position(uid, coin, side, price, sl_d, tp_d, share):
    bal = balance(uid)
    margin = bal * share
    if margin < 5:
        return None
    sign = 1 if side == "BUY" else -1
    sl, tp = price - sign * sl_d, price + sign * tp_d
    cur = db.execute("INSERT INTO pos(uid,coin,side,entry,qty,margin,sl,tp,ts) VALUES(?,?,?,?,?,?,?,?,?)",
                     (uid, coin, side, price, margin / price, margin, sl, tp, time.time()))
    db.commit()
    set_balance(uid, bal - margin)
    return cur.lastrowid, margin, sl, tp
  
