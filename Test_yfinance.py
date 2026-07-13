import time
from pathlib import Path

import pandas as pd
import yfinance as yf

# 1. CHECK GLOBAL MARKET INFLUENCE

def get_global_cue():
    print("Checking global market sentiment...")
    candidates = ["^NSEI", "^GSPC"]

    for symbol in candidates:
        try:
            index_ticker = yf.Ticker(symbol)
            hist = index_ticker.history(period="2d")
            if len(hist) < 2:
                continue

            prev_close = hist["Close"].iloc[0]
            latest_close = hist["Close"].iloc[1]
            pct_change = ((latest_close - prev_close) / prev_close) * 100

            if pct_change > 0.4:
                return "BULLISH"
            if pct_change < -0.4:
                return "BEARISH"
            return "NEUTRAL"
        except Exception as exc:
            print(f"  Warning: unable to fetch {symbol}: {exc}")

    return "NEUTRAL"


# 2. BATCH DAILY SCREENING HELPERS

def chunked(sequence, chunk_size):
    for i in range(0, len(sequence), chunk_size):
        yield sequence[i : i + chunk_size]


def load_universe_from_csv(filepath, ticker_col="Ticker", name_col="Name"):
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Ticker list file not found: {filepath}")

    df = pd.read_csv(path)
    if ticker_col not in df.columns or name_col not in df.columns:
        raise ValueError(f"CSV must contain columns: {ticker_col}, {name_col}")

    return {
        str(row[ticker_col]).strip(): str(row[name_col]).strip()
        for _, row in df.iterrows()
        if str(row[ticker_col]).strip()
    }


def safe_download(tickers, period="3mo", interval="1d"):
    try:
        return yf.download(
            tickers,
            period=period,
            interval=interval,
            group_by="ticker",
            threads=True,
            progress=False,
        )
    except Exception as exc:
        print(f"  Warning: download failed for batch: {exc}")
        return pd.DataFrame()


def calculate_daily_rsi(close, periods=14):
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(window=periods, min_periods=periods).mean()
    avg_loss = loss.rolling(window=periods, min_periods=periods).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return float(rsi.iloc[-1]) if len(rsi.dropna()) else 50.0


def score_daily_chart(df):
    close = df["Close"].dropna()
    volume = df["Volume"].dropna()
    if len(close) < 30 or len(volume) < 30:
        return None

    ema20 = close.ewm(span=20, adjust=False).mean().iloc[-1]
    ema50 = close.ewm(span=50, adjust=False).mean().iloc[-1]
    latest_close = float(close.iloc[-1])
    prev_close = float(close.iloc[-2])
    trend = latest_close > ema50
    momentum = latest_close > ema20
    rsi = calculate_daily_rsi(close)
    volume_spike = float(volume.iloc[-1]) > float(volume.iloc[-20:].mean()) * 1.2
    daily_change = ((latest_close - prev_close) / prev_close) * 100
    breakout = latest_close > float(close.iloc[-20:].max())

    score = 0
    score += 1 if trend else 0
    score += 1 if momentum else 0
    score += 1 if 45 <= rsi <= 70 else 0
    score += 1 if volume_spike else 0
    score += 1 if daily_change > 0 else 0
    score += 1 if breakout else 0

    return {
        "daily_score": score,
        "trend": trend,
        "momentum": momentum,
        "rsi": round(rsi, 2),
        "volume_spike": volume_spike,
        "breakout": breakout,
        "daily_change": round(daily_change, 2),
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
    }


def daily_screen_universe(universe, max_candidates=100, batch_size=75):
    print(f"Screening {len(universe)} tickers with daily data...")
    scored = []
    tickers = list(universe.keys())

    for batch in chunked(tickers, batch_size):
        print(f"  Downloading batch {batch[0]} ... {batch[-1]}")
        raw = safe_download(batch, period="3mo", interval="1d")
        if raw.empty:
            continue

        for symbol in batch:
            try:
                if symbol not in raw.columns.get_level_values(0):
                    continue

                ticker_df = raw[symbol].dropna(how="all")
                if ticker_df.empty:
                    continue

                score_data = score_daily_chart(ticker_df)
                if not score_data:
                    continue

                if score_data["daily_score"] >= 3:
                    scored.append(
                        {
                            "Ticker": symbol,
                            "Name": universe[symbol],
                            "Daily Score": score_data["daily_score"],
                            "RSI": score_data["rsi"],
                            "Trend": "Bullish" if score_data["trend"] else "Bearish",
                            "Momentum": "Positive" if score_data["momentum"] else "Weak",
                            "Volume Spike": "Yes" if score_data["volume_spike"] else "No",
                            "Breakout": "Yes" if score_data["breakout"] else "No",
                            "Daily Change %": score_data["daily_change"],
                            "EMA20": score_data["ema20"],
                            "EMA50": score_data["ema50"],
                        }
                    )
            except Exception as exc:
                print(f"    Skipping {symbol}: {exc}")

        time.sleep(1)

    scored_df = pd.DataFrame(scored)
    if scored_df.empty:
        return {}, pd.DataFrame()

    scored_df = scored_df.sort_values("Daily Score", ascending=False)
    top_df = scored_df.head(max_candidates)
    return {row["Ticker"]: row["Name"] for _, row in top_df.iterrows()}, top_df


# 3. INTRADAY DATA FETCHER
def get_intraday_history(ticker_symbol, period="7d", interval="15m"):
    ticker = yf.Ticker(ticker_symbol)
    df = ticker.history(period=period, interval=interval, prepost=False)
    if df.empty:
        raise ValueError(f"No intraday data for {ticker_symbol}")
    return df


# 4. CALCULATE INTRADAY RSI
def calculate_rsi(ticker_symbol, periods=14, interval="15m"):
    df = get_intraday_history(ticker_symbol, period="7d", interval=interval)
    close = df["Close"].dropna()
    if len(close) < periods + 1:
        return 50.0

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(window=periods, min_periods=periods).mean()
    avg_loss = loss.rolling(window=periods, min_periods=periods).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return float(rsi.iloc[-1])


# 5. EMA AND MOMENTUM CHECKS
def calculate_intraday_signals(ticker_symbol, interval="15m"):
    df = get_intraday_history(ticker_symbol, period="7d", interval=interval)
    close = df["Close"].dropna()
    if len(close) < 20:
        return {
            "ema5": None,
            "ema20": None,
            "trend": False,
            "momentum": False,
            "breakout": False,
            "volume_spike": False,
            "latest_close": float(close.iloc[-1]) if len(close) else None,
        }

    ema5 = close.ewm(span=5, adjust=False).mean().iloc[-1]
    ema20 = close.ewm(span=20, adjust=False).mean().iloc[-1]
    latest_close = float(close.iloc[-1])
    previous_close = float(close.iloc[-2])
    trend = latest_close > ema20
    momentum = latest_close > ema5

    volume = df["Volume"].dropna()
    avg_volume = float(volume.iloc[-20:].mean()) if len(volume) >= 20 else float(volume.mean())
    volume_spike = avg_volume > 0 and float(volume.iloc[-1]) > avg_volume * 1.5

    today = df.loc[df.index.date == df.index[-1].date()]
    breakout = False
    if len(today) >= 4:
        open_range_high = float(today["High"].iloc[:4].max())
        breakout = latest_close > open_range_high and latest_close > previous_close

    return {
        "ema5": ema5,
        "ema20": ema20,
        "trend": trend,
        "momentum": momentum,
        "breakout": breakout,
        "volume_spike": volume_spike,
        "latest_close": latest_close,
    }


# 6. NEWS SENTIMENT USING YFINANCE NEWS FEED
def get_news_sentiment(ticker_symbol):
    try:
        ticker = yf.Ticker(ticker_symbol)
        news = ticker.news
    except Exception:
        return "NEUTRAL"

    if not news:
        return "NEUTRAL"

    positive_words = ["profit", "growth", "gain", "buy", "upgrade", "beat", "win", "surge"]
    negative_words = ["loss", "fall", "drop", "sell", "downgrade", "miss", "risk", "decline"]
    score = 0

    for item in news[:5]:
        text = " ".join([str(item.get("title", "")), str(item.get("summary", ""))]).lower()
        for word in positive_words:
            score += text.count(word)
        for word in negative_words:
            score -= text.count(word)

    if score > 0:
        return "POSITIVE"
    if score < 0:
        return "NEGATIVE"
    return "NEUTRAL"


# 7. MAIN INTRADAY SCORING ENGINE
def analyze_watchlist(stocks):
    global_sentiment = get_global_cue()
    print(f"\n--- Global Market Cue: {global_sentiment} ---")

    results = []
    total = len(stocks)
    for index, (symbol, name) in enumerate(stocks.items(), start=1):
        print(f"\nAnalyzing {index}/{total}: {name} ({symbol})...")
        try:
            rsi = calculate_rsi(symbol)
            signals = calculate_intraday_signals(symbol)
            news_sentiment = get_news_sentiment(symbol)
        except Exception as exc:
            print(f"  Failed for {symbol}: {exc}")
            continue

        score = 0
        score += 1 if global_sentiment == "BULLISH" else 0
        score += 1 if signals["trend"] else 0
        score += 1 if signals["momentum"] else 0
        score += 1 if 45 <= rsi <= 70 else 0
        score += 1 if signals["volume_spike"] else 0
        score += 1 if signals["breakout"] else 0
        score += 1 if news_sentiment == "POSITIVE" else 0

        if score >= 5:
            recommendation = "STRONG BUY"
        elif score >= 3:
            recommendation = "WATCH"
        else:
            recommendation = "NO TRADE"

        results.append({
            "Stock": name,
            "Ticker": symbol,
            "RSI": round(rsi, 2),
            "EMA5": round(signals["ema5"], 2) if signals["ema5"] is not None else None,
            "EMA20": round(signals["ema20"], 2) if signals["ema20"] is not None else None,
            "Trend": "Bullish" if signals["trend"] else "Bearish",
            "Momentum": "Positive" if signals["momentum"] else "Weak",
            "Volume Spike": "Yes" if signals["volume_spike"] else "No",
            "Breakout": "Yes" if signals["breakout"] else "No",
            "News": news_sentiment,
            "Score": score,
            "Recommendation": recommendation,
        })

    return pd.DataFrame(results)


if __name__ == "__main__":
    try:
        universe = load_universe_from_csv("nifty500_universe.csv")
    except FileNotFoundError:
        print("No universe CSV found. Falling back to a small sample watchlist.")
        universe = {
            "RELIANCE.NS": "Reliance Industries",
            "TCS.NS": "Tata Consultancy Services",
            "INFY.NS": "Infosys",
            "HDFCBANK.NS": "HDFC Bank",
            "ICICIBANK.NS": "ICICI Bank",
        }

    candidates, daily_prefilter = daily_screen_universe(universe, max_candidates=500)
    print(f"\nSelected {len(candidates)} candidates from daily prefilter.")

    if daily_prefilter.empty:
        print("No candidates found in the daily prefilter.")
    else:
        daily_prefilter.to_csv("daily_prefilter.csv", index=False)
        print("Saved daily prefilter to daily_prefilter.csv")

    if not candidates:
        print("No intraday candidates found. Exiting.")
    else:
        final_report = analyze_watchlist(candidates)
        final_report.to_csv("intraday_candidates.csv", index=False)
        print("\n===== FINAL INTRADAY WATCHLIST RECOMMENDATION =====")
        print(final_report.to_string(index=False))
        print("Saved intraday candidate output to intraday_candidates.csv")
