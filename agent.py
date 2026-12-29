"""Demo trading alerts only. Not investment advice. You decide."""
import json
import os
import urllib.parse
import urllib.request
import pandas as pd
import yfinance as yf

SYMBOLS = ["AAPL", "MSFT", "NVDA", "AMD", "TSLA", "AMZN", "META", "SPY", "QQQ"]
COST_PCT = 0.2      # assumed round-trip cost in percent
MIN_TRADES = 20     # minimum past trades

NEWDAY = "\u05e4\u05ea\u05d9\u05d7\u05ea \u05d9\u05d5\u05dd \u05d7\u05d3\u05e9"
STOP = "\u05e1\u05d8\u05d5\u05e4 \u05dc\u05d5\u05e1"
TP = "\u05d8\u05d9\u05d9\u05e7 \u05e4\u05e8\u05d5\u05e4\u05d9\u05d8"
EOD = "\u05e1\u05d5\u05e3 \u05d9\u05d5\u05dd"
TEST = "\u05d1\u05d3\u05d9\u05e7\u05d4: \u05d4\u05e1\u05d5\u05db\u05df \u05de\u05d7\u05d5\u05d1\u05e8"
BUY = "{}: \u05d0\u05d9\u05ea\u05d5\u05ea \u05e7\u05e0\u05d9\u05d9\u05d4"
PRICE = "\u05de\u05d7\u05d9\u05e8: {:.2f}"
SL = "\u05e1\u05d8\u05d5\u05e4 \u05dc\u05d5\u05e1: {:.2f}"
TAKE = "\u05d8\u05d9\u05d9\u05e7 \u05e4\u05e8\u05d5\u05e4\u05d9\u05d8: {:.2f}"
HIST = "\u05e2\u05e1\u05e7\u05d0\u05d5\u05ea: {}, \u05d4\u05e6\u05dc\u05d7\u05d4: {:.0f}%, \u05ea\u05d5\u05d7\u05dc\u05ea: {:.2f}R"
NEWS = "\u05d7\u05d3\u05e9\u05d5\u05ea: {}"
YOU = "\u05d0\u05ea\u05d4 \u05de\u05d7\u05dc\u05d9\u05d8"
EXIT = "{}: \u05d9\u05e6\u05d9\u05d0\u05d4"
NODATA = "\u05d0\u05d6\u05d4\u05e8\u05d4: \u05d0\u05d9\u05df \u05e0\u05ea\u05d5\u05e0\u05d9 \u05e9\u05d5\u05e7"


def prepare(df):
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.tz_convert("America/New_York").dropna().copy()
    c = df["Close"]
    h = df["High"]
    l = df["Low"]
    v = df["Volume"]
    df["e20"] = c.ewm(span=20).mean()
    df["e50"] = c.ewm(span=50).mean()
    prev = c.shift()
    tr = pd.concat([h - l, (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(14).mean()
    df["hh"] = h.rolling(20).max().shift()
    df["vol"] = v.rolling(20).mean().shift()
    return df


def simulate(df):
    """Same rules for backtest and live alerts. Long only."""
    events, results, pos, signal = [], [], None, None
    for t, b in df.iterrows():
        m = t.hour * 60 + t.minute
        if signal and signal["day"] == t.date():
            entry, risk = float(b["Open"]), signal["risk"]
            pos = dict(entry=entry, stop=entry - risk, tp=entry + 2 * risk, day=t.date())
            events.append((t, "IN", dict(pos)))
            signal = None
        if pos:
            price = why = None
            if t.date() != pos["day"]:
                price, why = float(b["Open"]), NEWDAY
            elif float(b["Low"]) <= pos["stop"]:
                price, why = min(float(b["Open"]), pos["stop"]), STOP
            elif float(b["High"]) >= pos["tp"]:
                price, why = max(float(b["Open"]), pos["tp"]), TP
            elif m >= 15 * 60 + 50:
                price, why = float(b["Close"]), EOD
            if why:
                r = (price - pos["entry"] - pos["entry"] * COST_PCT / 100) / (pos["entry"] - pos["stop"])
                results.append(r)
                events.append((t, "OUT", dict(price=price, why=why)))
                pos = None
        elif (
            10 * 60 <= m < 15 * 60
            and pd.notna(b["hh"])
            and pd.notna(b["vol"])
            and pd.notna(b["atr"])
            and float(b["Close"]) > float(b["hh"])
            and float(b["Close"]) > float(b["e20"]) > float(b["e50"])
            and float(b["Volume"]) > 1.5 * float(b["vol"])
            and float(b["atr"]) > 0
        ):
            risk = 1.5 * float(b["atr"])
            signal = dict(risk=risk, day=t.date())
            events.append(
                (t, "SIGNAL", dict(close=float(b["Close"]), stop=float(b["Close"]) - risk, tp=float(b["Close"]) + 3 * risk))
            )
    return events, results


def stats(results):
    n = len(results)
    if n == 0:
        return 0, 0, 0
    return n, 100 * sum(r > 0 for r in results) / n, sum(results) / n


def send(text):
    data = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT"], "text": text}).encode()
    url = f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage"
    urllib.request.urlopen(url, data, timeout=20)


def headline(sym):
    try:
        news = yf.Ticker(sym).news
        if not news:
            return ""
        n = news[0]
        return n.get("content", n).get("title", "")
    except Exception:
        return ""


def main():
    try:
        with open("state.json", "r") as f:
            state = json.load(f)
    except FileNotFoundError:
        state = {}

    now = pd.Timestamp.now(tz="America/New_York")
    if os.environ.get("TEST") == "true":
        send(TEST)

    failed = 0
    for sym in SYMBOLS:
        try:
            df = yf.Ticker(sym).history(period="60d", interval="5m")
            df = df[df.index + pd.Timedelta("5min") <= now]
            prep = prepare(df)
            if prep.empty:
                raise ValueError("empty dataframe")
            events, results = simulate(prep)
        except Exception as e:
            print(sym, e)
            failed += 1
            continue

        n, win, exp = stats(results)
        good = n >= MIN_TRADES and exp > 0

        for t, kind, d in events:
            key = f"{sym}:{kind}"
            fresh = (now - t) < pd.Timedelta("20min")
            if not fresh or state.get(key) == str(t):
                continue
            if kind == "SIGNAL" and good:
                lines = [
                    BUY.format(sym),
                    PRICE.format(d["close"]),
                    SL.format(d["stop"]),
                    TAKE.format(d["tp"]),
                    HIST.format(n, win, exp),
                    NEWS.format(headline(sym) or "-"),
                    YOU,
                ]
                send("\n".join(lines))
                state[sym + ":open"] = True
            elif kind == "OUT" and state.get(sym + ":open"):
                lines = [EXIT.format(sym), d["why"], PRICE.format(d["price"])]
                send("\n".join(lines))
                state[sym + ":open"] = False
            state[key] = str(t)

    with open("state.json", "w") as f:
        json.dump(state, f)

    if failed == len(SYMBOLS):
        send(NODATA)


if __name__ == "__main__":
    main()
