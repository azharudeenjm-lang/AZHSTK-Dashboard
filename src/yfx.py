"""yfinance with market-aware tickers.

Internal tickers always end in a 3-letter market tag (".NS", ".US", ".SR") so
every module can strip it the same way. Yahoo wants bare symbols for the US
(BRK.B.US -> BRK-B), so downloads go through here and come back under the
internal names.
"""
import pandas as pd

from .config import yahoo


def download(tickers, **kw):
    import yfinance as yf
    if isinstance(tickers, str):
        tickers = [tickers]
    ymap = {yahoo(t): t for t in tickers}
    if all(k == v for k, v in ymap.items()):          # India / KSA: nothing to translate
        return yf.download(list(tickers), **kw)
    df = yf.download(list(ymap), **kw)
    if df is not None and not df.empty and isinstance(df.columns, pd.MultiIndex):
        df.columns = pd.MultiIndex.from_tuples([tuple(ymap.get(x, x) for x in c) for c in df.columns],
                                               names=df.columns.names)
    return df


def ticker(t):
    import yfinance as yf
    return yf.Ticker(yahoo(t))
