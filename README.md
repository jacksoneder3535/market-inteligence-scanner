# Market Intelligence Scanner

A local Streamlit dashboard that tracks a configurable watchlist of stocks and cryptocurrencies, polls public RSS news feeds, ranks headlines with a transparent keyword heuristic, and stores collected articles in SQLite.

## Requirements
- Python 3.10 or newer
- Internet connection

## Install
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

The dashboard opens in your browser (usually http://localhost:8501).

## Automatic refresh
The browser dashboard refreshes every five minutes while it is open. Each refresh fetches current market data and scans the RSS feeds. The app must remain running for scheduled refreshes to happen.

## Customize
Use the sidebar to change stock tickers and CoinGecko coin IDs.
Examples:
- Stocks: AMD, NFLX, JPM, COST
- CoinGecko IDs: bitcoin, ethereum, solana, chainlink

## Data sources and limitations
- Stocks: Yahoo Finance through the `yfinance` Python package. It is an unofficial interface; availability, coverage, and timing can vary.
- Crypto: CoinGecko public markets endpoint. Public API rate limits may apply.
- News: Google News RSS search feeds. Feeds can change, omit articles, or provide limited summaries.

The scoring is deliberately simple and explainable. It counts positive/negative terms and catalyst keywords. It is NOT an AI model, a price forecast, a buy/sell signal, or personalized investment advice. It can misclassify headlines, miss context, and treat correlated reports as separate stories. Always open the original source and verify important claims.

SQLite database `market_intelligence.db` is created in the directory from which Streamlit is launched.
