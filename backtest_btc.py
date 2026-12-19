import json
import urllib.request

def fetch_klines(symbol="BTCUSDT", interval="1h", limit=1000):
    url = f"https://data-api.binance.vision/api/v3/klines?symbol={symbol}&interval={interval}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [
        {
            "open": float(r[1]),
            "high": float(r[2]),
            "low": float(r[3]),
            "close": float(r[4]),
            "volume": float(r[5]),
        }
        for r in data
    ]

def ema_series(values, period):
    k = 2 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out

def rsi_series(closes, period=14):
    gains, losses = [0.0], [0.0]
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains[1:period+1]) / period
    avg_l = sum(losses[1:period+1]) / period
    out = [50.0] * period
    for i in range(period, len(closes)):
        if i > period:
            avg_g = (avg_g * (period - 1) + gains[i]) / period
            avg_l = (avg_l * (period - 1) + losses[i]) / period
        out.append(100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l))
    return out

def macd_hist_series(closes):
    fast = ema_series(closes, 12)
    slow = ema_series(closes, 26)
    line = [f - s for f, s in zip(fast, slow)]
    sig = ema_series(line, 9)
    return [l - s for l, s in zip(line, sig)]

def atr_adx_series(candles, period=14):
    trs, pdms, mdms = [0.0], [0.0], [0.0]
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i-1]["close"]
        ph, pl = candles[i-1]["high"], candles[i-1]["low"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, down = h - ph, pl - l
        pdms.append(up if (up > down and up > 0) else 0.0)
        mdms.append(down if (down > up and down > 0) else 0.0)

    def smooth(arr):
        s = [0.0] * len(arr)
        s[period] = sum(arr[1:period+1])
        for i in range(period + 1, len(arr)):
            s[i] = s[i-1] - s[i-1] / period + arr[i]
        return s

    atrs = [0.0] * period
    atrs.append(sum(trs[1:period+1]) / period)
    for i in range(period + 1, len(trs)):
        atrs.append((atrs[-1] * (period - 1) + trs[i]) / period)

    s_tr, s_p, s_m = smooth(trs), smooth(pdms), smooth(mdms)
    dxs = [0.0] * period
    for i in range(period, len(candles)):
        if s_tr[i] == 0:
            dxs.append(0.0)
        else:
            pdi, mdi = 100 * s_p[i] / s_tr[i], 100 * s_m[i] / s_tr[i]
            dxs.append(100 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0.0)

    adxs = [0.0] * (2 * period - 1)
    if len(dxs) >= 2 * period:
        adxs.append(sum(dxs[period:2*period]) / period)
        for i in range(2 * period, len(dxs)):
            adxs.append((adxs[-1] * (period - 1) + dxs[i]) / period)
    return atrs, adxs

def vwap_at(candles, idx, lookback=24):
    sl = candles[max(0, idx - lookback + 1):idx + 1]
    pv = sum(((c["high"] + c["low"] + c["close"]) / 3) * c["volume"] for c in sl)
    vol = sum(c["volume"] for c in sl)
    return pv / vol if vol else candles[idx]["close"]

def backtest_tf(interval):
    candles = fetch_klines("BTCUSDT", interval, 1000)
    closes = [c["close"] for c in candles]
    e9 = ema_series(closes, 9)
    e21 = ema_series(closes, 21)
    e50 = ema_series(closes, 50)
    e55 = ema_series(closes, 55)
    e200 = ema_series(closes, 200)
    rsis = rsi_series(closes, 14)
    mhist = macd_hist_series(closes)
    atrs, adxs = atr_adx_series(candles, 14)

    wins_t1 = losses_t1 = wins_t2 = losses_t2 = 0
    in_trade_until = 0

    for i in range(205, len(candles) - 2):
        if i <= in_trade_until:
            continue
        price = closes[i]
        atr = atrs[i]
        adx = adxs[i]
        r = rsis[i]
        if atr <= 0:
            continue

        sig = None
        if interval == "15m":
            vw = vwap_at(candles, i, 24)
            if e9[i] > e21[i] and price > vw and 50 <= r <= 72:
                sig = "CALL"
            elif e9[i] < e21[i] and price < vw and 28 <= r <= 50:
                sig = "PUT"
        elif interval == "30m":
            if adx >= 18 and e21[i] > e55[i] and r >= 50:
                sig = "CALL"
            elif adx >= 18 and e21[i] < e55[i] and r <= 50:
                sig = "PUT"
        elif interval == "1h":
            rng = candles[i]["high"] - candles[i]["low"]
            if rng <= 2 * atr and adx >= 20:
                if price > e200[i] and e21[i] > e55[i] and 50 <= r <= 68 and mhist[i] >= mhist[i-1]:
                    sig = "CALL"
                elif price < e200[i] and e21[i] < e55[i] and 32 <= r <= 50 and mhist[i] <= mhist[i-1]:
                    sig = "PUT"
        elif interval == "4h":
            if price > e200[i] and e50[i] > e200[i]:
                sig = "CALL"
            elif price < e200[i] and e50[i] < e200[i]:
                sig = "PUT"

        if not sig:
            continue

        sl = price - 1.5 * atr if sig == "CALL" else price + 1.5 * atr
        t1 = price + 2.0 * atr if sig == "CALL" else price - 2.0 * atr
        t2 = price + 3.0 * atr if sig == "CALL" else price - 3.0 * atr

        res_t1 = res_t2 = None
        exit_idx = i + 1
        for j in range(i + 1, len(candles)):
            h, l = candles[j]["high"], candles[j]["low"]
            hit_sl = (l <= sl) if sig == "CALL" else (h >= sl)
            hit_t1 = (h >= t1) if sig == "CALL" else (l <= t1)
            hit_t2 = (h >= t2) if sig == "CALL" else (l <= t2)

            if res_t1 is None:
                if hit_sl: res_t1 = "L"
                elif hit_t1: res_t1 = "W"
            if res_t2 is None:
                if hit_sl: res_t2 = "L"
                elif hit_t2: res_t2 = "W"
            if res_t1 is not None and res_t2 is not None:
                exit_idx = j
                break

        if res_t1 == "W": wins_t1 += 1
        elif res_t1 == "L": losses_t1 += 1
        if res_t2 == "W": wins_t2 += 1
        elif res_t2 == "L": losses_t2 += 1
        in_trade_until = exit_idx

    tot1 = wins_t1 + losses_t1
    tot2 = wins_t2 + losses_t2
    wr1 = (wins_t1 / tot1 * 100) if tot1 else 0
    wr2 = (wins_t2 / tot2 * 100) if tot2 else 0
    print(f"{interval:>3} | Trades: {tot1:>3} | T1 (2x ATR) Win%: {wr1:5.1f}% | T2 (3x ATR) Win%: {wr2:5.1f}%")

if __name__ == "__main__":
    print("Backtesting last 1,000 BTCUSDT candles (Binance Vision, conservative SL-first)...")
    for tf in ["15m", "30m", "1h", "4h"]:
        backtest_tf(tf)
