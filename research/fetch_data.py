"""Downloads daily ETF prices (Yahoo) and macro series (FRED). No API keys needed."""
import io
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

# Stocks (US, tech, small, developed, emerging), long and mid Treasuries, gold,
# commodities, US dollar, real estate.
UNIVERSE = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "IEF", "GLD", "DBC", "UUP", "VNQ"]
FRED = {"credit": "BAA10Y", "curve": "T10Y2Y", "vix": "VIXCLS"}


def tidy_bars(raw, now=None):
    """yfinance output -> date,symbol,open,high,low,close,volume. Drops an unfinished bar for today."""
    df = raw.stack(level="Ticker", future_stack=True).reset_index()
    df.columns = [str(c).lower() for c in df.columns]
    df = df.rename(columns={"ticker": "symbol"})[["date", "symbol", "open", "high", "low", "close", "volume"]]
    df = df.dropna(subset=["open", "close"])
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    now = now or datetime.now(ZoneInfo("America/New_York"))
    if now.time() < time(16, 15):
        df = df[df["date"] < now.strftime("%Y-%m-%d")]
    return df.sort_values(["date", "symbol"])


def parse_fred(text, name):
    s = pd.read_csv(io.StringIO(text), index_col=0, na_values=["."]).iloc[:, 0]
    return s.rename(name)


def fetch(data_dir, start="2005-01-01", end=None):
    """Get adjusted bars and macro observations, optionally stopping before end."""
    from curl_cffi import requests
    import yfinance as yf

    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    raw = yf.download(UNIVERSE, start=start, end=end, auto_adjust=True, progress=False)
    bars = tidy_bars(raw)
    missing = set(UNIVERSE) - set(bars["symbol"])
    if missing:
        raise SystemExit(f"Yahoo returned no data for {sorted(missing)}. Wait a minute and try again.")
    last = bars.groupby("symbol")["date"].max()
    if last.nunique() > 1:
        raise SystemExit(f"Some symbols are out of date, so nothing was saved:\n{last}")

    series = []
    for name, code in FRED.items():
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={code}"
        response = requests.get(url, timeout=30, impersonate="chrome")
        response.raise_for_status()
        values = parse_fred(response.content.decode("utf-8-sig"), name)
        values = values.loc[values.index >= start]
        if end is not None:
            values = values.loc[values.index < end]
        if values.dropna().empty or values.index.has_duplicates:
            raise ValueError(f"Missing or duplicate observations from FRED for {code}")
        series.append(values)
    macro = pd.concat(series, axis=1).sort_index()
    macro.index.name = "date"

    bars.to_csv(data_dir / "bars.csv", index=False)
    macro.to_csv(data_dir / "macro.csv")
    print(f"{len(UNIVERSE)} ETFs through {bars['date'].max()}; macro through {macro.index.max()}")
