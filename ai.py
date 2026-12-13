import os, json, time, requests
from core import COINS
from market import candles, ema, rsi, atr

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
        if r.status_code != 200:
            raise RuntimeError(f"Ollama {r.status_code}: {r.text[:200]}")
        return r.json()["message"]["content"]
    if _claude is None:
        from anthropic import Anthropic
        _claude = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    r = _claude.messages.create(model=CLAUDE_MODEL, max_tokens=2000, system=system,
                                messages=[{"role": "user", "content": prompt}])
    return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")


def build_signal(coin):
    try:
        h, l, c = zip(*candles(COINS[coin]))
    except Exception as e:
        raise RuntimeError(f"Narx ma'lumoti olinmadi: {e}")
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
    sig = {"ts": time.time(), "coin": coin, "action": action, "price": price, "sl_d": sl_d, "tp_d": tp_d,
           "conf": j.get("confidence", 0), "reason": j.get("reason", "")}
    if action == "BUY":
        sig["sl"], sig["tp"] = price - sl_d, price + tp_d
    elif action == "SELL":
        sig["sl"], sig["tp"] = price + sl_d, price - tp_d
    return sig
  
