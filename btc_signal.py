import json
import urllib.request
from datetime import datetime, timezone
import xml.etree.ElementTree as ET
import math

def fetch_binance_klines(symbol="BTCUSDT", interval="1h", limit=250):
    url = f"https://data-api.binance.vision/api/v3/klines?symbol={symbol}&interval={interval}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    candles = []
    for row in data:
        candles.append({
            "time": int(row[0]),
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
        })
    return candles

def ema_series(values, period):
    k = 2 / (period + 1)
    ema = [values[0]]
    for price in values[1:]:
        ema.append(price * k + ema[-1] * (1 - k))
    return ema

def rsi_series(closes, period=14):
    gains, losses = [0.0], [0.0]
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[1:period+1]) / period
    avg_loss = sum(losses[1:period+1]) / period
    rsis = [50.0] * period
    for i in range(period, len(closes)):
        if i > period:
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsis.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsis.append(100.0 - (100.0 / (1.0 + rs)))
    return rsis

def macd_series(closes, fast=12, slow=26, signal_p=9):
    ema_fast = ema_series(closes, fast)
    ema_slow = ema_series(closes, slow)
    macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_line = ema_series(macd_line, signal_p)
    hist = [m - s for m, s in zip(macd_line, signal_line)]
    return macd_line, signal_line, hist

def atr_adx_series(candles, period=14):
    trs, plus_dms, minus_dms = [0.0], [0.0], [0.0]
    for i in range(1, len(candles)):
        h = candles[i]["high"]
        l = candles[i]["low"]
        pc = candles[i - 1]["close"]
        ph = candles[i - 1]["high"]
        pl = candles[i - 1]["low"]

        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(tr)

        up_move = h - ph
        down_move = pl - l
        plus_dms.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dms.append(down_move if (down_move > up_move and down_move > 0) else 0.0)

    def wilder_smooth(arr, p):
        res = [0.0] * len(arr)
        res[p] = sum(arr[1:p+1])
        for i in range(p + 1, len(arr)):
            res[i] = res[i - 1] - (res[i - 1] / p) + arr[i]
        return res

    atr_vals = [sum(trs[1:period+1]) / period]
    for i in range(period + 1, len(trs)):
        atr_vals.append((atr_vals[-1] * (period - 1) + trs[i]) / period)
    current_atr = atr_vals[-1]

    s_tr = wilder_smooth(trs, period)
    s_pdm = wilder_smooth(plus_dms, period)
    s_mdm = wilder_smooth(minus_dms, period)

    dxs = []
    for i in range(period, len(candles)):
        if s_tr[i] == 0:
            dxs.append(0.0)
            continue
        pdi = 100 * (s_pdm[i] / s_tr[i])
        mdi = 100 * (s_mdm[i] / s_tr[i])
        denom = pdi + mdi
        dxs.append(100 * abs(pdi - mdi) / denom if denom != 0 else 0.0)

    if len(dxs) >= period:
        adx = sum(dxs[:period]) / period
        for dx in dxs[period:]:
            adx = (adx * (period - 1) + dx) / period
    else:
        adx = dxs[-1] if dxs else 0.0

    return current_atr, adx

def fetch_crypto_news(limit=6):
    url = "https://cointelegraph.com/rss/tag/bitcoin"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        items = []
        for item in root.findall(".//item")[:limit]:
            title = item.findtext("title", "").strip()
            link = item.findtext("link", "").strip()
            pub_date = item.findtext("pubDate", "").strip()
            if title:
                items.append({"title": title, "link": link, "date": pub_date})
        return items
    except Exception:
        return []

def main():
    candles = fetch_binance_klines("BTCUSDT", "1h", 250)
    closes = [c["close"] for c in candles]
    last_candle = candles[-1]
    price = last_candle["close"]
    candle_range = last_candle["high"] - last_candle["low"]

    ema21 = ema_series(closes, 21)[-1]
    ema55 = ema_series(closes, 55)[-1]
    ema200 = ema_series(closes, 200)[-1]
    rsi_vals = rsi_series(closes, 14)
    rsi = rsi_vals[-1]
    _, _, macd_hist = macd_series(closes)
    hist_now = macd_hist[-1]
    hist_prev = macd_hist[-2]
    atr, adx = atr_adx_series(candles, 14)

    # Delta Exchange Strike Rounding (nearest $200 or $500)
    strike_step = 500 if price >= 30000 else 200
    atm_strike = round(price / strike_step) * strike_step

    signal = "WAIT / CHOP"
    action = "NO TRADE"
    reason = "Market is moving sideways (low trend strength) or waiting for a clean pullback."
    sl = None
    t1 = None
    t2 = None
    recommended_contract = "Stay in Cash (Avoid Theta Decay)"

    # Filter 1: Overextended News/Spike Candle
    if candle_range > (2.0 * atr):
        signal = "WAIT - OVEREXTENDED"
        action = "NO TRADE"
        reason = f"Latest 1H candle range (${candle_range:,.0f}) exceeds 2x ATR (${2*atr:,.0f}). Wait for a pullback to the 21 EMA."
    # Filter 2: Sideways Chop Filter
    elif adx < 20:
        signal = "WAIT / CHOP"
        action = "NO TRADE"
        reason = f"ADX is {adx:.1f} (< 20). Sideways market eats option premiums on Delta Exchange."
    # Bullish / CALL Conditions
    elif price > ema200 and ema21 > ema55:
        if 50 <= rsi <= 68 and hist_now >= hist_prev:
            signal = "STRONG CALL"
            action = "BUY CALL (CE)"
            reason = "Price above 200 EMA, bullish 21/55 EMA stack, rising MACD, and healthy RSI."
            sl = round(price - 1.5 * atr, 1)
            t1 = round(price + 2.0 * atr, 1)
            t2 = round(price + 3.0 * atr, 1)
            recommended_contract = f"C-BTC-{int(atm_strike)} (ATM Daily/Weekly)"
        else:
            signal = "BULLISH BIAS (WAIT)"
            action = "WATCH FOR CALL"
            reason = "Trend is bullish, but wait for RSI (50-68) & MACD histogram alignment on pullback to 21 EMA."
    # Bearish / PUT Conditions
    elif price < ema200 and ema21 < ema55:
        if 32 <= rsi <= 50 and hist_now <= hist_prev:
            signal = "STRONG PUT"
            action = "BUY PUT (PE)"
            reason = "Price below 200 EMA, bearish 21/55 EMA stack, falling MACD, and healthy bearish RSI."
            sl = round(price + 1.5 * atr, 1)
            t1 = round(price - 2.0 * atr, 1)
            t2 = round(price - 3.0 * atr, 1)
            recommended_contract = f"P-BTC-{int(atm_strike)} (ATM Daily/Weekly)"
        else:
            signal = "BEARISH BIAS (WAIT)"
            action = "WATCH FOR PUT"
            reason = "Trend is bearish, but wait for RSI (32-50) & MACD histogram alignment on bounce to 21 EMA."
    else:
        signal = "NEUTRAL / TRANSITION"
        action = "NO TRADE"
        reason = "EMAs are tangled (mixed trend signals). Wait for clear direction above/below 200 EMA."

    news = fetch_crypto_news(6)

    output = {
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "symbol": "BTCUSDT (1H)",
        "price": round(price, 2),
        "signal": signal,
        "action": action,
        "reason": reason,
        "delta_contract": recommended_contract,
        "levels": {
            "entry": round(price, 2),
            "stop_loss": sl,
            "target_1": t1,
            "target_2": t2
        },
        "indicators": {
            "ema_21": round(ema21, 2),
            "ema_55": round(ema55, 2),
            "ema_200": round(ema200, 2),
            "rsi_14": round(rsi, 2),
            "adx_14": round(adx, 2),
            "atr_14": round(atr, 2),
            "macd_hist": round(hist_now, 2)
        },
        "news": news
    }

    with open("signals.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print("Updated signals.json:", signal, "@", price)

if __name__ == "__main__":
    main()
