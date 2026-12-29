"""Demo trading alerts only. Not investment advice. You decide."""
import json, os, urllib.parse, urllib.request
import pandas as pd
SYMBOLS = ["AAPL", "MSFT", "NVDA", "AMD", "TSLA", "AMZN", "META", "SPY", "QQQ"]
COST_PCT = 0.2      # assumed round-trip cost in percent
MIN_TRADES = 20     # minimum past trades
SENT = []
# Hebrew messages (unicode escapes)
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
    df = df.tz_convert("America/New_York").dropna().copy()
    c = df["Close"]
    df["e20"] = c.ewm(span=20).mean()
    df["e50"] = c.ewm(span=50).mean()
    prev = c.shift()
    tr = pd.concat([df.High - df.Low, (df.High - prev).abs(), (df.Low - prev).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(14).mean()
    df["hh"] = df.High.rolling(20).max().shift()
    df["vol"] = df.Volume.rolling(20).mean().shift()
    return df
def simulate(df):
    """Same rules for backtest and live alerts. Long only."""
    events, results, pos, signal = [], [], None, None
    for t, b in df.iterrows():
        m = t.hour * 60 + t.minute
        if signal and signal["day"] == t.date():
            entry, risk = b.Open, signal["risk"]
            pos = dict(entry=entry, stop=entry - risk, tp=entry + 2 * risk, day=t.date())
            events.append((t, "IN", dict(pos)))
        signal = None
        if pos:
            price = why = None
            if t.date() != pos["day"]: price, why = b.Open, NEWDAY
            elif b.Low <= pos["stop"]: price, why = min(b.Open, pos["stop"]), STOP
            elif b.High >= pos["tp"]: price, why = max(b.Open, pos["tp"]), TP
            elif m >= 15 * 60 + 50: price, why = b.Close, EOD
            if why:
                r = (price - pos["entry"] - pos["entry"] * COST_PCT / 100) / (pos["entry"] - pos["stop"])
                results.append(r)
                events.append((t, "OUT", dict(price=price, why=why)))
                pos = None
        elif (10 * 60 <= m < 15 * 60 and b.Close > b.hh and b.Close > b.e20 > b.e50
              and b.Volume > 1.5 * b.vol and b.atr > 0):
            signal = dict(risk=1.5 * b.atr, day=t.date())
            events.append((t, "SIGNAL", dict(close=b.Close, stop=b.Close - 1.5 * b.atr, tp=b.Close + 3 * b.atr)))
    return events, results
def stats(results):
    n = len(results)
    if n == 0: return 0, 0, 0
    return n, 100 * sum(r > 0 for r in results) / n, sum(results) / n
def send(text):
    SENT.append(text)
    data = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT"], "text": text}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", data, timeout=20)
def headline(sym):
    try:
        import yfinance as yf
        n = yf.Ticker(sym).news[0]
        return n.get("content", n).get("title", "")
    except Exception:
        return ""
def main():
    import yfinance as yf
    try: state = json.load(open("state.json"))
    except FileNotFoundError: state = {}
    now = pd.Timestamp.now(tz="America/New_York")
    if os.environ.get("TEST") == "true":
        send(TEST)
    failed = 0
    for sym in SYMBOLS:
        try:
            df = yf.Ticker(sym).history(period="60d", interval="5m")
            df = df[df.index + pd.Timedelta("5min") <= now]   # closed candles only
            events, results = simulate(prepare(df))
        except Exception as e:
            print(sym, e); failed += 1; continue
        n, win, exp = stats(results)
        good = n >= MIN_TRADES and exp > 0
        for t, kind, d in events:
            key = f"{sym}:{kind}"
            fresh = now - t < pd.Timedelta("20min")
            if not fresh or state.get(key) == str(t): continue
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
    if failed == len(SYMBOLS):
        send(NODATA)
    if SENT: state["last"] = SENT[-1]
    json.dump(state, open("state.json", "w"))
    status = {"time": str(now), "ok": len(SYMBOLS) - failed, "last": state.get("last", "")}
    json.dump(status, open("status.json", "w"))
if __name__ == "__main__":
    main()
