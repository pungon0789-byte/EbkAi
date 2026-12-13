import json, time, hmac, hashlib, asyncio, logging
from urllib.parse import parse_qsl
from aiohttp import web
from core import *
from market import ohlc, last_price, atr, TF
from ai import build_signal

def verify_init(init_data):
    """Telegram initData imzosini tekshiradi, foydalanuvchi id sini qaytaradi."""
    try:
        d = dict(parse_qsl(init_data, keep_blank_values=True))
        got = d.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(d.get("auth_date", 0)) > 86400:
            return None
        return int(json.loads(d["user"])["id"])
    except Exception:
        return None


def err(msg, status=400):
    return web.json_response({"error": msg}, status=status)


async def api_candles(request):
    if not verify_init(request.headers.get("X-Init-Data", "")):
        return err("Ruxsat yo'q", 401)
    coin, tf = request.query.get("coin", "BTC"), request.query.get("tf", "15m")
    try:
        limit = max(1, min(int(request.query.get("limit", "200")), 500))
    except ValueError:
        return err("limit xato")
    if coin not in COINS or tf not in TF:
        return err("coin yoki tf xato")
    try:
        return web.json_response(await asyncio.to_thread(ohlc, COINS[coin], tf, limit))
    except Exception as e:
        return err(f"Narx ma'lumoti olinmadi: {e}", 502)


async def api_state(request):
    uid = verify_init(request.headers.get("X-Init-Data", ""))
    if not uid:
        return err("Ruxsat yo'q", 401)
    bal = balance(uid)
    rows = db.execute("SELECT * FROM pos WHERE uid=? AND open=1", (uid,)).fetchall()
    prices = {}
    for coin in {r["coin"] for r in rows}:
        try:
            prices[coin] = await asyncio.to_thread(last_price, coin)
        except Exception:
            pass
    positions, open_pnl, in_margin = [], 0.0, 0.0
    for p in rows:
        price = prices.get(p["coin"], p["entry"])
        pnl = pnl_of(p, price)
        open_pnl += pnl
        in_margin += p["margin"]
        positions.append({"id": p["id"], "coin": p["coin"], "side": p["side"], "entry": p["entry"], "price": price,
                          "sl": p["sl"], "tp": p["tp"], "margin": p["margin"], "pnl": pnl})
    a = db.execute("SELECT auto_on FROM auto WHERE uid=?", (uid,)).fetchone()
    closed = db.execute("SELECT COALESCE(SUM(pnl),0) FROM pos WHERE uid=? AND open=0", (uid,)).fetchone()[0]
    n_closed, wins = db.execute("SELECT COUNT(*), COALESCE(SUM(pnl>0),0) FROM pos WHERE uid=? AND open=0", (uid,)).fetchone()
    analysis = {c: {k: sg.get(k) for k in ("action", "conf", "price", "reason", "sl", "tp")} for c, sg in ANALYSIS.items()}
    return web.json_response({"balance": bal, "equity": bal + in_margin + open_pnl, "open_pnl": open_pnl,
                              "closed_pnl": closed, "stats": {"n": n_closed, "wins": wins}, "auto": bool(a and a["auto_on"]),
                              "positions": positions, "analysis": analysis})


async def api_trade(request):
    uid = verify_init(request.headers.get("X-Init-Data", ""))
    if not uid:
        return err("Ruxsat yo'q", 401)
    b = await request.json()
    coin, side = b.get("coin"), b.get("side")
    if coin not in COINS or side not in ("BUY", "SELL"):
        return err("coin yoki side xato")

    def work():
        rows = ohlc(COINS[coin], "1h", 120)
        a = atr([x["high"] for x in rows], [x["low"] for x in rows], [x["close"] for x in rows])
        return rows[-1]["close"], 1.5 * a, 3 * a

    try:
        price, sl_d, tp_d = await asyncio.to_thread(work)
    except Exception as e:
        return err(f"Narx ma'lumoti olinmadi: {e}", 502)
    r = open_position(uid, coin, side, price, sl_d, tp_d, RISK_SHARE)
    if not r:
        return err("Balans yetarli emas")
    return web.json_response({"ok": True, "id": r[0]})


async def api_close(request):
    uid = verify_init(request.headers.get("X-Init-Data", ""))
    if not uid:
        return err("Ruxsat yo'q", 401)
    b = await request.json()
    p = db.execute("SELECT * FROM pos WHERE id=? AND uid=? AND open=1", (b.get("id"), uid)).fetchone()
    if not p:
        return err("Savdo topilmadi")
    try:
        price = await asyncio.to_thread(last_price, p["coin"])
    except Exception as e:
        return err(f"Narx ma'lumoti olinmadi: {e}", 502)
    return web.json_response({"ok": True, "pnl": close_pos(p, price)})


async def api_auto(request):
    uid = verify_init(request.headers.get("X-Init-Data", ""))
    if not uid:
        return err("Ruxsat yo'q", 401)
    on = 1 if (await request.json()).get("on") else 0
    balance(uid)
    db.execute("INSERT INTO auto(uid,auto_on) VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET auto_on=excluded.auto_on", (uid, on))
    db.commit()
    return web.json_response({"ok": True, "auto": bool(on)})


async def api_analyze(request):
    if not verify_init(request.headers.get("X-Init-Data", "")):
        return err("Ruxsat yo'q", 401)
    coin = (await request.json()).get("coin")
    if coin not in COINS:
        return err("coin xato")
    old = ANALYSIS.get(coin)
    if old and time.time() - old.get("ts", 0) < 120:
        return web.json_response({"ok": True, "cached": True})  # AI xarajatini cheklash
    try:
        ANALYSIS[coin] = await asyncio.to_thread(build_signal, coin)
    except Exception as e:
        logging.exception("analyze xato")
        return err(str(e)[:300], 502)
    return web.json_response({"ok": True})
                      
