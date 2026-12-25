import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

SYMBOL = "BTCUSDT"
HISTORY_FILE = "history.json"
SIGNALS_FILE = "signals.json"
TIMEFRAMES = ["15m", "30m", "1h", "4h"]


def fetch_klines(interval, limit=220):
    url = f"https://data-api.binance.vision/api/v3/klines?symbol={SYMBOL}&interval={interval}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [
        {
            "open_time": int(r[0]),
            "open": float(r[1]),
            "high": float(r[2]),
            "low": float(r[3]),
            "close": float(r[4]),
            "volume": float(r[5]),
            "close_time": int(r[6]),
        }
        for r in data
    ]


def ema_series(values, period):
    k = 2 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi_last(closes, period=14):
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        if d >= 0:
            gains += d
        else:
            losses -= d
    avg_g, avg_l = gains / period, losses / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
    return 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)


def macd_hist_last(closes):
    fast = ema_series(closes, 12)
    slow = ema_series(closes, 26)
    line = [f - s for f, s in zip(fast, slow)]
    sig = ema_series(line, 9)
    hist = [l - s for l, s in zip(line, sig)]
    return hist[-1], hist[-2]


def atr_adx_last(candles, period=14):
    trs, pdms, mdms = [0.0], [0.0], [0.0]
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        ph, pl = candles[i - 1]["high"], candles[i - 1]["low"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, down = h - ph, pl - l
        pdms.append(up if (up > down and up > 0) else 0.0)
        mdms.append(down if (down > up and down > 0) else 0.0)

    atr = sum(trs[1 : period + 1]) / period
    for i in range(period + 1, len(trs)):
        atr = (atr * (period - 1) + trs[i]) / period

    def smooth(arr):
        s = [0.0] * len(arr)
        s[period] = sum(arr[1 : period + 1])
        for i in range(period + 1, len(arr)):
            s[i] = s[i - 1] - s[i - 1] / period + arr[i]
        return s

    s_tr, s_p, s_m = smooth(trs), smooth(pdms), smooth(mdms)
    dxs = []
    for i in range(period, len(candles)):
        if not s_tr[i]:
            dxs.append(0.0)
        else:
            pdi, mdi = 100 * s_p[i] / s_tr[i], 100 * s_m[i] / s_tr[i]
            dxs.append(100 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0.0)

    adx = sum(dxs[:period]) / period
    for i in range(period, len(dxs)):
        adx = (adx * (period - 1) + dxs[i]) / period
    return atr, adx


def vwap_recent(candles, lookback=24):
    sl = candles[-lookback:]
    pv = sum(((c["high"] + c["low"] + c["close"]) / 3) * c["volume"] for c in sl)
    vol = sum(c["volume"] for c in sl)
    return pv / vol if vol else sl[-1]["close"]


def evaluate_signal(tf, closed_candles):
    closes = [c["close"] for c in closed_candles]
    price = closes[-1]
    atr, adx = atr_adx_last(closed_candles, 14)
    r = rsi_last(closes, 14)
    sig = None

    if tf == "15m":
        e9, e21 = ema_series(closes, 9)[-1], ema_series(closes, 21)[-1]
        vw = vwap_recent(closed_candles, 24)
        if e9 > e21 and price > vw and 50 <= r <= 72:
            sig = "CALL"
        elif e9 < e21 and price < vw and 28 <= r <= 50:
            sig = "PUT"
    elif tf == "30m":
        e21, e55 = ema_series(closes, 21)[-1], ema_series(closes, 55)[-1]
        if adx >= 18 and e21 > e55 and r >= 50:
            sig = "CALL"
        elif adx >= 18 and e21 < e55 and r <= 50:
            sig = "PUT"
    elif tf == "1h":
        e21 = ema_series(closes, 21)[-1]
        e55 = ema_series(closes, 55)[-1]
        e200 = ema_series(closes, 200)[-1]
        mh_now, mh_prev = macd_hist_last(closes)
        rng = closed_candles[-1]["high"] - closed_candles[-1]["low"]
        if rng <= 2 * atr and adx >= 20:
            if price > e200 and e21 > e55 and 50 <= r <= 68 and mh_now >= mh_prev:
                sig = "CALL"
            elif price < e200 and e21 < e55 and 32 <= r <= 50 and mh_now <= mh_prev:
                sig = "PUT"
    elif tf == "4h":
        e50, e200 = ema_series(closes, 50)[-1], ema_series(closes, 200)[-1]
        if price > e200 and e50 > e200:
            sig = "CALL"
        elif price < e200 and e50 < e200:
            sig = "PUT"

    if not sig or atr <= 0:
        return None

    sl = price - 1.5 * atr if sig == "CALL" else price + 1.5 * atr
    t1 = price + 2.0 * atr if sig == "CALL" else price - 2.0 * atr
    t2 = price + 3.0 * atr if sig == "CALL" else price - 3.0 * atr

    return {
        "timeframe": tf,
        "direction": sig,
        "entry": round(price, 2),
        "sl": round(sl, 2),
        "t1": round(t1, 2),
        "t2": round(t2, 2),
        "entry_candle_time": closed_candles[-1]["open_time"],
    }


def load_history():
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def update_history():
    history = load_history()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    candles_by_tf = {}
    for tf in TIMEFRAMES:
        candles_by_tf[tf] = fetch_klines(tf, 220)

    # 1. Check OPEN trades against recent candles since entry
    for trade in history:
        if trade.get("status") != "OPEN":
            continue
        tf = trade["timeframe"]
        candles = candles_by_tf[tf]
        is_call = trade["direction"] == "CALL"
        entry_t = trade.get("entry_candle_time", 0)

        for c in candles:
            if c["open_time"] <= entry_t:
                continue
            hit_sl = (c["low"] <= trade["sl"]) if is_call else (c["high"] >= trade["sl"])
            hit_t1 = (c["high"] >= trade["t1"]) if is_call else (c["low"] <= trade["t1"])
            hit_t2 = (c["high"] >= trade["t2"]) if is_call else (c["low"] <= trade["t2"])

            if hit_sl:
                trade["status"] = "SL_HIT"
                trade["exit_price"] = trade["sl"]
                trade["exit_date"] = now_str
                break
            elif hit_t2:
                trade["status"] = "T2_HIT"
                trade["exit_price"] = trade["t2"]
                trade["exit_date"] = now_str
                break
            elif hit_t1:
                trade["status"] = "T1_HIT"
                trade["exit_price"] = trade["t1"]
                trade["exit_date"] = now_str
                break

    # 2. Log new signal per timeframe (duplicate-guard: only if no OPEN trade exists for that TF)
    for tf in TIMEFRAMES:
        has_open = any(t["timeframe"] == tf and t["status"] == "OPEN" for t in history)
        if has_open:
            continue
        closed = candles_by_tf[tf][:-1]
        new_sig = evaluate_signal(tf, closed)
        if new_sig:
            # Also avoid re-logging exact same candle
            same_candle = any(
                t["timeframe"] == tf and t.get("entry_candle_time") == new_sig["entry_candle_time"]
                for t in history
            )
            if not same_candle:
                history.insert(
                    0,
                    {
                        "id": f"{tf}-{new_sig['entry_candle_time']}",
                        "timeframe": tf,
                        "direction": new_sig["direction"],
                        "status": "OPEN",
                        "entry_date": now_str,
                        "entry": new_sig["entry"],
                        "sl": new_sig["sl"],
                        "t1": new_sig["t1"],
                        "t2": new_sig["t2"],
                        "exit_date": None,
                        "exit_price": None,
                        "entry_candle_time": new_sig["entry_candle_time"],
                    },
                )

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history[:500], f, indent=2)


def fetch_news():
    news = []
    try:
        url = "https://news.google.com/rss/search?q=bitcoin+price+OR+crypto&hl=en-US&gl=US&ceid=US:en"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            root = ET.fromstring(resp.read())
        for item in root.findall(".//item")[:6]:
            title = item.findtext("title", "").strip()
            link = item.findtext("link", "").strip()
            pub_date = item.findtext("pubDate", "").strip()
            if title and link:
                news.append({"title": title, "link": link, "date": pub_date})
    except Exception:
        pass
    return news


def update_signals_json():
    existing = {}
    if os.path.exists(SIGNALS_FILE):
        try:
            with open(SIGNALS_FILE, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            existing = {}

    news = fetch_news()
    existing["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if news:
        existing["news"] = news

    with open(SIGNALS_FILE, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2)


if __name__ == "__main__":
    update_history()
    update_signals_json()
    print("Updated history.json and signals.json successfully.")
