import time, logging, requests
from core import COINS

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




TF = {"1m": ("1m", "1"), "15m": ("15m", "15"), "1h": ("1h", "60"), "4h": ("4h", "240")}
_cache = {}


def ohlc(symbol, tf="15m", limit=200):
    key, now = (symbol, tf, limit), time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < 3:
        return hit[1]
    bi, by = TF[tf]
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/klines",
                         params={"symbol": symbol, "interval": bi, "limit": limit}, timeout=10)
        r.raise_for_status()
        rows = r.json()
    except Exception as e:
        logging.warning("binance data xato: %s", e)
        r = requests.get("https://api.bybit.com/v5/market/kline",
                         params={"category": "spot", "symbol": symbol, "interval": by, "limit": limit}, timeout=10)
        r.raise_for_status()
        rows = r.json()["result"]["list"][::-1]
    out = [{"time": int(int(k[0]) / 1000), "open": float(k[1]), "high": float(k[2]),
            "low": float(k[3]), "close": float(k[4])} for k in rows]
    _cache[key] = (now, out)
    return out


def last_price(coin):
    return ohlc(COINS[coin], "1m", 2)[-1]["close"]
      
