import pandas as pd
import yfinance as yf
import argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

MAX_WORKERS = 10
YAHOO_TIMEOUT_SECONDS = 20
HISTORICAL_DATA_FILE = "intraday_9_15_to_10_30d.csv"
BACKTEST_RESULTS_FILE = "intraday_backtest_results.csv"
ENTRY_EXIT_RESULTS_FILE = "intraday_entry_exit_backtest.csv"
ENTRY_EXIT_SUMMARY_FILE = "intraday_entry_exit_summary.csv"
MARKET_TIMEZONE = "Asia/Kolkata"
WINDOW_START = "09:15"
WINDOW_END = "10:00"
ENTRY_TIME = "09:25"
EXIT_TIMES = ("09:45", "09:50", "10:00")

def get_nifty500_symbols():
    # Note: The URL below may change. If it fails, the function returns an empty list.
    url = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
    
    try:
        df = pd.read_csv(url)
        # Ensure 'Symbol' column exists and handle potential NaNs
        if 'Symbol' not in df.columns:
            print("CSV format changed: 'Symbol' column not found.")
            return []
            
        symbols = [
            f"{symbol}.NS"
            for symbol in df["Symbol"].dropna().astype(str)
        ]
        
        print(f"Loaded {len(symbols)} symbols")
        return symbols
    
    except Exception as ex:
        local_file = Path("nifty500_universe.csv")
        if local_file.exists():
            try:
                local_df = pd.read_csv(local_file)
                symbols = local_df["Ticker"].dropna().astype(str).str.strip().tolist()
                print(f"Loaded {len(symbols)} symbols from {local_file}")
                return symbols
            except Exception as local_ex:
                print(f"Failed to load local NIFTY500 list: {local_ex}")

        print(f"Failed to load NIFTY500 list: {ex}")
        return []
        
def get_nifty_return():
    try:
        nifty = yf.Ticker("^NSEI")
        
        intraday = nifty.history(
            period="1d",
            interval="5m",
            auto_adjust=True
        )
        
        if len(intraday) < 2:
            return 0
        
        open_price = intraday.iloc[0]["Open"]
        current_price = intraday.iloc[-1]["Close"]
        
        return ((current_price - open_price) / open_price) * 100
        
    except Exception as ex:
        print(f"NIFTY error: {ex}")
        return 0
            
def calculate_intraday_metrics(daily, intraday, nifty_return):
    try:
        if len(daily) < 2:
            return None
            
        previous_day = daily.iloc[-2]
        prev_close = previous_day["Close"]
        prev_high = previous_day["High"]
        
        avg_daily_volume = daily["Volume"].tail(10).mean()
        
        day_open = intraday.iloc[0]["Open"]
        current_price = intraday.iloc[-1]["Close"]
        
        gap_pct = ((day_open - prev_close) / prev_close) * 100
        
        # Opening Range Breakout (ORB) - First 15 mins (3 x 5m candles)
        if len(intraday) >= 3:
            opening_range_high = intraday.iloc[:3]["High"].max()
        else:
            opening_range_high = intraday["High"].max()
            
        orb_breakout = current_price > opening_range_high
        
        # Previous Day High Breakout
        breakout_prev_high = current_price > prev_high
        
        # VWAP Calculation
        intraday = intraday.copy()
        intraday["PV"] = intraday["Close"] * intraday["Volume"]
        intraday["CumPV"] = intraday["PV"].cumsum()
        intraday["CumVol"] = intraday["Volume"].cumsum()
        intraday["VWAP"] = intraday["CumPV"] / intraday["CumVol"]
        
        vwap = intraday["VWAP"].iloc[-1]
        above_vwap = current_price > vwap
        
        # Relative Strength
        stock_return = ((current_price - day_open) / day_open) * 100
        relative_strength = stock_return - nifty_return
        
        # Intraday RVOL
        current_volume = intraday["Volume"].sum()
        # Approximate 5m intervals in a full day is ~75 (6.5 hours * 12)
        expected_volume = (avg_daily_volume / 75) * len(intraday) 
        
        rvol = (current_volume / expected_volume) if expected_volume > 0 else 0
        
        # Scoring
        score = 0
        score += max(gap_pct, 0) * 10
        score += min(rvol, 100) * 5
        
        if breakout_prev_high:
            score += 20
        if orb_breakout:
            score += 20
        if above_vwap:
            score += 15
        if relative_strength > 1:
            score += 15
        if relative_strength > 2:
            score += 15
            
        buy_signal = (gap_pct >= 1 and rvol >= 1 and above_vwap)
        
        return {
            "Gap%": round(gap_pct, 2),
            "RVOL": round(rvol, 2),
            "RS": round(relative_strength, 2),
            "VWAP": round(vwap, 2),
            "AboveVWAP": above_vwap,
            "ORB": orb_breakout,
            "PrevHighBreakout": breakout_prev_high,
            "Score": round(score, 2),
            "BuySignal": buy_signal
        }
        
    except Exception as ex:
        print(f"Metric Error: {ex}")
        return None


def _localize_index(index):
    index = pd.DatetimeIndex(index)
    if index.tz is None:
        return index.tz_localize(MARKET_TIMEZONE)
    return index.tz_convert(MARKET_TIMEZONE)


def _opening_window(data):
    if data.empty:
        return data

    result = data.copy()
    result.index = _localize_index(result.index)
    result = result.between_time(WINDOW_START, WINDOW_END, inclusive="both")
    result["Date"] = result.index.date.astype(str)
    return result.reset_index(names="Timestamp")


def _download_symbol_history(symbol):
    try:
        ticker = yf.Ticker(symbol)
        intraday = ticker.history(
            period="30d",
            interval="5m",
            auto_adjust=True,
            prepost=False,
            timeout=YAHOO_TIMEOUT_SECONDS,
        )
        daily = ticker.history(
            period="3mo",
            interval="1d",
            auto_adjust=True,
            prepost=False,
            timeout=YAHOO_TIMEOUT_SECONDS,
        )

        intraday = _opening_window(intraday)
        if intraday.empty or daily.empty:
            return None

        intraday = intraday[["Timestamp", "Date", "Open", "High", "Low", "Close", "Volume"]]
        daily.index = _localize_index(daily.index)
        daily = daily.reset_index(names="Date")
        daily["Date"] = daily["Date"].dt.date.astype(str)
        daily = daily[["Date", "Close", "High", "Volume"]]
        intraday.insert(0, "Symbol", symbol)
        daily.insert(0, "Symbol", symbol)
        return intraday, daily
    except Exception as ex:
        print(f"Download failed for {symbol}: {ex}")
        return None


def download_historical_data(output_file=HISTORICAL_DATA_FILE):
    symbols = get_nifty500_symbols()
    if not symbols:
        raise RuntimeError("No NIFTY500 symbols available")

    all_symbols = symbols + ["^NSEI"]
    intraday_parts = []
    daily_parts = []
    print(f"Downloading 5-minute data for {len(all_symbols)} symbols...")
    completed = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(_download_symbol_history, symbol): symbol
            for symbol in all_symbols
        }
        for future in as_completed(futures):
            result = future.result()
            completed += 1
            if completed % 25 == 0 or completed == len(all_symbols):
                print(f"Downloaded {completed}/{len(all_symbols)} symbols", flush=True)
            if result is not None:
                intraday, daily = result
                intraday_parts.append(intraday)
                daily_parts.append(daily)

    if not intraday_parts:
        raise RuntimeError("Yahoo Finance returned no historical intraday data")

    intraday_data = pd.concat(intraday_parts, ignore_index=True)
    daily_data = pd.concat(daily_parts, ignore_index=True)
    intraday_data.to_csv(output_file, index=False)
    daily_file = Path(output_file).with_name("daily_context_30d.csv")
    daily_data.to_csv(daily_file, index=False)
    print(f"Saved {len(intraday_data):,} candles to {output_file}")
    print(f"Saved daily context to {daily_file}")
    return intraday_data, daily_data


def _as_intraday_frame(rows):
    frame = rows.copy()
    frame["Timestamp"] = pd.to_datetime(frame["Timestamp"])
    frame = frame.set_index("Timestamp").sort_index()
    return frame[["Open", "High", "Low", "Close", "Volume"]]


def backtest_historical_data(
    data_file=HISTORICAL_DATA_FILE,
    results_file=BACKTEST_RESULTS_FILE,
):
    data_path = Path(data_file)
    daily_path = data_path.with_name("daily_context_30d.csv")
    if not data_path.exists() or not daily_path.exists():
        raise FileNotFoundError(
            f"Missing cache files. Run download first: {data_path} and {daily_path}"
        )

    intraday_data = pd.read_csv(data_path)
    daily_data = pd.read_csv(daily_path)
    benchmark = intraday_data[intraday_data["Symbol"] == "^NSEI"]
    stock_data = intraday_data[intraday_data["Symbol"] != "^NSEI"]
    benchmark_by_date = {}
    for date, rows in benchmark.groupby("Date"):
        window = _as_intraday_frame(rows)
        if not window.empty:
            benchmark_by_date[date] = ((window["Close"].iloc[-1] - window["Open"].iloc[0]) / window["Open"].iloc[0]) * 100

    results = []
    for symbol, symbol_rows in stock_data.groupby("Symbol"):
        symbol_daily = daily_data[daily_data["Symbol"] == symbol].copy()
        symbol_daily["Date"] = pd.to_datetime(symbol_daily["Date"])
        symbol_daily = symbol_daily.sort_values("Date").set_index("Date")
        dates = sorted(symbol_rows["Date"].unique())
        for date in dates:
            prior_daily = symbol_daily[symbol_daily.index < pd.Timestamp(date)].tail(20)
            if len(prior_daily) < 10:
                continue
            day_rows = symbol_rows[symbol_rows["Date"] == date]
            window = _as_intraday_frame(day_rows)
            nifty_return = benchmark_by_date.get(date, 0)
            metrics = calculate_intraday_metrics(prior_daily, window, nifty_return)
            if metrics is None:
                continue

            future_daily = symbol_daily[symbol_daily.index > pd.Timestamp(date)]
            if future_daily.empty:
                continue
            next_close = float(future_daily["Close"].iloc[0])
            entry_price = float(window["Close"].iloc[-1])
            forward_return = ((next_close - entry_price) / entry_price) * 100
            strict_signal = (
                metrics["Gap%"] >= 2
                and metrics["RVOL"] >= 2
                and metrics["AboveVWAP"]
                and metrics["ORB"]
            )
            results.append(
                {
                    "Date": date,
                    "Symbol": symbol,
                    **metrics,
                    "Signal": strict_signal,
                    "Entry": round(entry_price, 2),
                    "NextClose": round(next_close, 2),
                    "ForwardReturn%": round(forward_return, 2),
                    "Won": forward_return > 0,
                }
            )

    result_df = pd.DataFrame(results)
    result_df.to_csv(results_file, index=False)
    signals = result_df[result_df["Signal"]] if not result_df.empty else result_df
    if signals.empty:
        print("No historical signals matched the live scanner filters.")
    else:
        wins = signals["Won"].mean() * 100
        print(f"Signals: {len(signals)} | Win rate: {wins:.2f}%")
        print(f"Average next-day return: {signals['ForwardReturn%'].mean():.2f}%")
        print(f"Median next-day return: {signals['ForwardReturn%'].median():.2f}%")
    print(f"Saved backtest rows to {results_file}")
    return result_df


def backtest_entry_exit_data(
    data_file=HISTORICAL_DATA_FILE,
    results_file=ENTRY_EXIT_RESULTS_FILE,
    summary_file=ENTRY_EXIT_SUMMARY_FILE,
):
    data_path = Path(data_file)
    daily_path = data_path.with_name("daily_context_30d.csv")
    if not data_path.exists() or not daily_path.exists():
        raise FileNotFoundError(
            f"Missing cache files. Run download first: {data_path} and {daily_path}"
        )

    intraday_data = pd.read_csv(data_path)
    daily_data = pd.read_csv(daily_path)
    intraday_data["Timestamp"] = pd.to_datetime(intraday_data["Timestamp"])
    benchmark = intraday_data[intraday_data["Symbol"] == "^NSEI"]
    stock_data = intraday_data[intraday_data["Symbol"] != "^NSEI"]
    benchmark_by_date = {}
    for date, rows in benchmark.groupby("Date"):
        entry_rows = rows[rows["Timestamp"].dt.strftime("%H:%M") == ENTRY_TIME]
        if not entry_rows.empty:
            entry_price = float(entry_rows.iloc[0]["Close"])
            session_open = float(rows[rows["Timestamp"].dt.strftime("%H:%M") == WINDOW_START].iloc[0]["Open"])
            benchmark_by_date[date] = ((entry_price - session_open) / session_open) * 100

    results = []
    for symbol, symbol_rows in stock_data.groupby("Symbol"):
        symbol_daily = daily_data[daily_data["Symbol"] == symbol].copy()
        symbol_daily["Date"] = pd.to_datetime(symbol_daily["Date"])
        symbol_daily = symbol_daily.sort_values("Date").set_index("Date")
        for date in sorted(symbol_rows["Date"].unique()):
            day_rows = symbol_rows[symbol_rows["Date"] == date].copy()
            entry_rows = day_rows[day_rows["Timestamp"].dt.strftime("%H:%M") == ENTRY_TIME]
            if entry_rows.empty:
                continue

            exit_prices = {}
            missing_exit = False
            for exit_time in EXIT_TIMES:
                exit_rows = day_rows[day_rows["Timestamp"].dt.strftime("%H:%M") == exit_time]
                if exit_rows.empty:
                    missing_exit = True
                    break
                exit_prices[exit_time] = float(exit_rows.iloc[0]["Close"])
            if missing_exit:
                continue

            prior_daily = symbol_daily[symbol_daily.index < pd.Timestamp(date)].tail(20)
            if len(prior_daily) < 10:
                continue

            entry_timestamp = entry_rows.iloc[0]["Timestamp"]
            entry_price = float(entry_rows.iloc[0]["Close"])
            entry_window = _as_intraday_frame(
                day_rows[day_rows["Timestamp"] <= entry_timestamp]
            )
            metrics = calculate_intraday_metrics(
                prior_daily,
                entry_window,
                benchmark_by_date.get(date, 0),
            )
            if metrics is None:
                continue

            row = {
                "Date": date,
                "Symbol": symbol,
                "EntryTimestamp": entry_timestamp,
                **metrics,
                "EntryPrice": round(entry_price, 2),
            }
            for exit_time in EXIT_TIMES:
                exit_price = exit_prices[exit_time]
                exit_return = ((exit_price - entry_price) / entry_price) * 100
                label = exit_time.replace(":", "")
                row[f"Exit{label}Price"] = round(exit_price, 2)
                row[f"Exit{label}Return%"] = round(exit_return, 2)
                row[f"Exit{label}Profitable"] = exit_return > 0
            results.append(row)

    result_df = pd.DataFrame(results)
    result_df.to_csv(results_file, index=False)
    summary_rows = []
    signals = result_df[result_df["BuySignal"]] if not result_df.empty else result_df
    for exit_time in EXIT_TIMES:
        label = exit_time.replace(":", "")
        signal_returns = signals[f"Exit{label}Return%"] if not signals.empty else pd.Series(dtype=float)
        summary_rows.append(
            {
                "ExitTime": exit_time,
                "TotalStockDays": len(result_df),
                "BuySignalCount": len(signals),
                "ProfitableBuySignals": int(signals[f"Exit{label}Profitable"].sum()) if not signals.empty else 0,
                "LosingBuySignals": int((~signals[f"Exit{label}Profitable"]).sum()) if not signals.empty else 0,
                "WinRate%": round(signals[f"Exit{label}Profitable"].mean() * 100, 2) if not signals.empty else 0,
                "AverageReturn%": round(signal_returns.mean(), 2) if not signal_returns.empty else 0,
                "MedianReturn%": round(signal_returns.median(), 2) if not signal_returns.empty else 0,
                "TotalReturn%": round(signal_returns.sum(), 2) if not signal_returns.empty else 0,
            }
        )

    summary_df = pd.DataFrame(summary_rows)
    summary_df.to_csv(summary_file, index=False)
    print(f"Saved detailed entry/exit rows to {results_file}")
    print(f"Saved BuySignal summary to {summary_file}")
    print("\n--- BUY SIGNAL ENTRY/EXIT RESULTS ---")
    if summary_df.empty or summary_df["BuySignalCount"].max() == 0:
        print("No BuySignal rows had complete 09:25, 09:45, 09:50, and 10:00 data.")
    else:
        print(summary_df.to_string(index=False))
    return result_df, summary_df

def analyze_stock(symbol, nifty_return):
    try:
        ticker = yf.Ticker(symbol)
        
        daily = ticker.history(period="20d", auto_adjust=True)
        
        if len(daily) < 10:
            return None
        
        intraday = ticker.history(period="1d", interval="5m", auto_adjust=True)
        
        if len(intraday) < 3:
            return None
            
        metrics = calculate_intraday_metrics(daily, intraday, nifty_return)
        
        if metrics is None:
            return None
            
        return {"Symbol": symbol, **metrics}
        
    except Exception as ex:
        # Silent fail for individual stocks to keep the scanner running
        return None

def run_live_scan():
    symbols = get_nifty500_symbols()
    
    if not symbols:
        print("No symbols loaded. Exiting.")
        return

    print("Fetching NIFTY trend...")
    nifty_return = get_nifty_return()
    print(f"NIFTY Return: {nifty_return:.2f}%")
    
    print("Scanning stocks...")
    
    results = []
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        data = executor.map(lambda x: analyze_stock(x, nifty_return), symbols)
        
        for row in data:
            if row:
                results.append(row)
                
    if not results:
        print("No results found matching criteria.")
        return
    
    df = pd.DataFrame(results)
    
    # Filtering
    df = df[
        (df["Gap%"] >= 2) & 
        (df["RVOL"] >= 2) & 
        (df["AboveVWAP"] == True) & 
        (df["ORB"] == True)
    ]
    
    df = df.sort_values(by="Score", ascending=False)
    
    top20 = df.head(20)
    
    print("\n--- TOP MOMENTUM STOCKS ---\n")
    
    if not top20.empty:
        print(top20[["Symbol", "Gap%", "RVOL", "RS", "ORB", "Score", "BuySignal"]].to_string(index=False))
    else:
        print("No stocks matched the strict filtering criteria today.")

def main():
    parser = argparse.ArgumentParser(description="NIFTY500 intraday scanner and backtester")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["live", "download", "backtest", "entry-exit", "all"],
        default="live",
        help="live scan, download data, run the original or entry-exit backtest, or do both",
    )
    args = parser.parse_args()

    if args.command in {"download", "all"}:
        download_historical_data()
    if args.command in {"backtest", "all"}:
        backtest_historical_data()
    if args.command in {"entry-exit", "all"}:
        backtest_entry_exit_data()
    if args.command == "live":
        run_live_scan()


if __name__ == "__main__":
    main()