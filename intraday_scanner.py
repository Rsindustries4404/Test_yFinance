import pandas as pd
import yfinance as yf
from concurrent.futures import ThreadPoolExecutor

MAX_WORKERS = 20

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

def main():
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

if __name__ == "__main__":
    main()   