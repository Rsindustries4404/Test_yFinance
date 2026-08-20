# Test_yFinance

yFinance-based NIFTY 500 intraday screener and backtester.

## Historical 09:15-10:00 data

Run these commands from the project directory using the included virtual environment:

```powershell
.\.venv\Scripts\python.exe intraday_scanner.py download
.\.venv\Scripts\python.exe intraday_scanner.py backtest
```

Or run both steps together:

```powershell
.\.venv\Scripts\python.exe intraday_scanner.py all
```

`download` fetches the latest 30 days of 5-minute Yahoo Finance data for the NIFTY 500 universe and `^NSEI`, retaining candles from 09:15 inclusive through 10:00 exclusive in Asia/Kolkata time. It creates:

- `intraday_9_15_to_10_30d.csv`: the intraday candles supplied to the backtester.
- `daily_context_30d.csv`: daily OHLCV context used for previous-close, previous-high, and volume calculations.

`backtest` replays each stock-day using only daily data before that date. A signal must satisfy the live scanner filters: gap >= 2%, RVOL >= 2, above VWAP, and opening-range breakout. Its result is measured by the return from the 10:00 signal-window close to the next trading day close, and saved to `intraday_backtest_results.csv`. The console reports signal count, win rate, average return, and median return.

For the exact entry/exit test requested, run:

```powershell
.\.venv\Scripts\python.exe intraday_scanner.py entry-exit
```

This uses the `BuySignal` calculated from candles available through the 09:25 close, enters at the 09:25 close, and independently exits at 09:45, 09:50, and 10:00. Detailed stock-day results are saved to `intraday_entry_exit_backtest.csv`; the counts of profitable and losing BuySignals, win rate, and returns for each exit are saved to `intraday_entry_exit_summary.csv` and printed to the console. The 10:00 candle is included in the downloaded window.

Yahoo Finance limits intraday history and can throttle requests. If the NIFTY list cannot be downloaded, the checked-in `nifty500_universe.csv` is used.
