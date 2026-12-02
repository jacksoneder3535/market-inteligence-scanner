
import re
import time
import sqlite3
import hashlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import feedparser
import pandas as pd
import requests
import streamlit as st
import yfinance as yf
from streamlit_autorefresh import st_autorefresh

APP_TITLE = "Market Intelligence Scanner"
DB_PATH = "market_intelligence.db"
REFRESH_MS = 5 * 60 * 1000

DEFAULT_STOCKS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA"]
DEFAULT_CRYPTOS = ["bitcoin", "ethereum", "solana", "ripple", "dogecoin"]
COIN_NAMES = {
    "bitcoin": "Bitcoin", "ethereum": "Ethereum", "solana": "Solana",
    "ripple": "XRP", "dogecoin": "Dogecoin"
}
COIN_SYMBOLS = {
    "bitcoin": "BTC", "ethereum": "ETH", "solana": "SOL",
    "ripple": "XRP", "dogecoin": "DOGE"
}
STOCK_NAMES = {
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "NVIDIA",
    "AMZN": "Amazon", "GOOGL": "Alphabet Google", "META": "Meta",
    "TSLA": "Tesla"
}

# RSS feeds are public feeds. Availability and feed formats can change.
RSS_FEEDS = [
    ("Google News - Markets", "https://news.google.com/rss/search?q=stock+market+OR+cryptocurrency+when:1d&hl=en-US&gl=US&ceid=US:en"),
    ("Google News - Federal Reserve / economy", "https://news.google.com/rss/search?q=Federal+Reserve+OR+inflation+OR+interest+rates+when:1d&hl=en-US&gl=US&ceid=US:en"),
    ("Google News - Technology stocks", "https://news.google.com/rss/search?q=NVIDIA+OR+Apple+OR+Microsoft+OR+Amazon+stock+when:1d&hl=en-US&gl=US&ceid=US:en"),
    ("Google News - Crypto", "https://news.google.com/rss/search?q=Bitcoin+OR+Ethereum+OR+crypto+when:1d&hl=en-US&gl=US&ceid=US:en"),
]

POSITIVE_TERMS = {
    "beats", "beat", "growth", "surge", "surges", "record", "approval",
    "approved", "partnership", "launch", "adoption", "upgrade", "profit",
    "profits", "strong", "expansion", "inflow", "bullish", "突破", "rally"
}
NEGATIVE_TERMS = {
    "misses", "miss", "decline", "falls", "fall", "drop", "drops", "lawsuit",
    "investigation", "probe", "hack", "breach", "exploit", "fraud", "loss",
    "losses", "warning", "cuts", "cut", "outflow", "bearish", "bankruptcy",
    "layoff", "layoffs", "recall", "fine", "penalty"
}
CATALYST_TERMS = {
    "earnings", "guidance", "sec filing", "fda", "approval", "partnership",
    "acquisition", "merger", "product launch", "contract", "etf", "upgrade",
    "downgrade", "lawsuit", "hack", "exploit", "regulation", "rate decision",
    "interest rate", "inflation", "share buyback"
}

st.set_page_config(page_title=APP_TITLE, page_icon="📈", layout="wide")
st_autorefresh(interval=REFRESH_MS, key="five_minute_refresh")

def db_connect():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS articles (
            article_id TEXT PRIMARY KEY,
            title TEXT,
            link TEXT,
            source TEXT,
            published TEXT,
            summary TEXT,
            sentiment INTEGER,
            catalyst_score INTEGER,
            relevance TEXT,
            first_seen TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scan_log (
            scan_id INTEGER PRIMARY KEY AUTOINCREMENT,
            scanned_at TEXT,
            stocks_count INTEGER,
            crypto_count INTEGER,
            articles_count INTEGER,
            status TEXT
        )
    """)
    conn.commit()
    return conn

def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def parse_date(value):
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return now_utc()

def analyze_text(title, summary):
    text = f"{title} {summary}".lower()
    words = re.findall(r"[a-zA-Z][a-zA-Z'-]*", text)
    pos = sum(1 for w in words if w in POSITIVE_TERMS)
    neg = sum(1 for w in words if w in NEGATIVE_TERMS)
    sentiment = max(-5, min(5, pos - neg))
    catalysts = sum(1 for term in CATALYST_TERMS if term in text)
    catalyst_score = min(5, catalysts)
    return sentiment, catalyst_score

def identify_relevance(title, summary, stock_symbols, coin_ids):
    text = f"{title} {summary}".lower()
    matches = []
    for symbol in stock_symbols:
        name = STOCK_NAMES.get(symbol, "")
        if re.search(rf"\b{re.escape(symbol.lower())}\b", text) or (name and name.lower() in text):
            matches.append(symbol)
    for coin_id in coin_ids:
        symbol = COIN_SYMBOLS.get(coin_id, "")
        name = COIN_NAMES.get(coin_id, coin_id)
        if name.lower() in text or (symbol and re.search(rf"\b{symbol.lower()}\b", text)):
            matches.append(symbol or coin_id)
    return ", ".join(dict.fromkeys(matches)) if matches else "Market-wide"

def fetch_news(stock_symbols, coin_ids):
    items = []
    for source, url in RSS_FEEDS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:35]:
                title = getattr(entry, "title", "").strip()
                link = getattr(entry, "link", "").strip()
                summary = re.sub(r"<[^>]+>", " ", getattr(entry, "summary", "") or "")
                summary = re.sub(r"\s+", " ", summary).strip()
                if not title or not link:
                    continue
                published = parse_date(getattr(entry, "published", ""))
                sentiment, catalyst = analyze_text(title, summary)
                relevance = identify_relevance(title, summary, stock_symbols, coin_ids)
                aid = hashlib.sha256(link.encode("utf-8")).hexdigest()
                items.append({
                    "article_id": aid, "title": title, "link": link, "source": source,
                    "published": published, "summary": summary[:1200],
                    "sentiment": sentiment, "catalyst_score": catalyst,
                    "relevance": relevance, "first_seen": now_utc()
                })
        except Exception:
            continue
    # Deduplicate across feeds by URL.
    unique = {}
    for item in items:
        unique[item["article_id"]] = item
    return list(unique.values())

def save_articles(conn, articles):
    for a in articles:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (article_id,title,link,source,published,summary,sentiment,catalyst_score,relevance,first_seen)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            a["article_id"], a["title"], a["link"], a["source"], a["published"],
            a["summary"], a["sentiment"], a["catalyst_score"], a["relevance"], a["first_seen"]
        ))
    conn.commit()

@st.cache_data(ttl=240, show_spinner=False)
def fetch_stock_data(symbols):
    rows = []
    for symbol in symbols:
        try:
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period="5d", interval="1d", auto_adjust=True)
            if hist.empty:
                continue
            price = float(hist["Close"].dropna().iloc[-1])
            previous = float(hist["Close"].dropna().iloc[-2]) if len(hist) > 1 else price
            volume = int(hist["Volume"].dropna().iloc[-1]) if "Volume" in hist and not hist["Volume"].dropna().empty else None
            change = ((price - previous) / previous * 100) if previous else 0
            rows.append({"Ticker": symbol, "Price": price, "Daily change %": change, "Latest volume": volume})
        except Exception:
            continue
    return pd.DataFrame(rows)

@st.cache_data(ttl=240, show_spinner=False)
def fetch_crypto_data(coin_ids):
    if not coin_ids:
        return pd.DataFrame()
    url = "https://api.coingecko.com/api/v3/coins/markets"
    try:
        response = requests.get(url, params={
            "vs_currency": "usd", "ids": ",".join(coin_ids),
            "price_change_percentage": "24h,7d"
        }, timeout=15, headers={"User-Agent": "MarketIntelligenceScanner/1.0"})
        response.raise_for_status()
        data = response.json()
        rows = []
        for c in data:
            rows.append({
                "Asset": c.get("name"),
                "Symbol": (c.get("symbol") or "").upper(),
                "Price": c.get("current_price"),
                "24h change %": c.get("price_change_percentage_24h"),
                "7d change %": c.get("price_change_percentage_7d_in_currency"),
                "Market cap": c.get("market_cap"),
                "24h volume": c.get("total_volume")
            })
        return pd.DataFrame(rows)
    except Exception as e:
        return pd.DataFrame()

def load_articles(conn, limit=250):
    return pd.read_sql_query(
        "SELECT * FROM articles ORDER BY published DESC LIMIT ?", conn, params=(limit,)
    )

def score_label(sentiment, catalyst):
    # A transparent prioritization heuristic, not a return forecast.
    score = int(max(0, min(100, 50 + sentiment * 7 + catalyst * 5)))
    if score >= 75:
        label = "High research priority"
    elif score >= 60:
        label = "Worth reviewing"
    elif score <= 35:
        label = "Risk flag"
    else:
        label = "Monitor"
    return score, label

def run_scan(conn, stock_symbols, coin_ids):
    news = fetch_news(stock_symbols, coin_ids)
    save_articles(conn, news)
    stocks = fetch_stock_data(tuple(stock_symbols))
    crypto = fetch_crypto_data(tuple(coin_ids))
    conn.execute(
        "INSERT INTO scan_log(scanned_at,stocks_count,crypto_count,articles_count,status) VALUES(?,?,?,?,?)",
        (now_utc(), len(stocks), len(crypto), len(news), "OK")
    )
    conn.commit()
    return stocks, crypto, news

st.title("📈 Market Intelligence Scanner")
st.caption("Stocks + crypto • Medium-term research horizon • Automatic refresh every 5 minutes")
st.info(
    "Research tool only. Scores are keyword-based prioritization signals, not predictions or personalized investment recommendations. "
    "Verify important claims against primary sources before drawing conclusions."
)

with st.sidebar:
    st.header("Scanner settings")
    stock_text = st.text_input("Stock tickers (comma-separated)", ",".join(DEFAULT_STOCKS))
    crypto_text = st.text_input("CoinGecko coin IDs (comma-separated)", ",".join(DEFAULT_CRYPTOS))
    stock_symbols = [x.strip().upper() for x in stock_text.split(",") if x.strip()]
    coin_ids = [x.strip().lower() for x in crypto_text.split(",") if x.strip()]
    st.caption("Examples: stocks: AMD, NFLX, JPM. Crypto IDs: bitcoin, ethereum, solana.")
    if st.button("Clear cached market data"):
        fetch_stock_data.clear()
        fetch_crypto_data.clear()
        st.success("Market-data cache cleared.")
    st.caption("The dashboard refreshes every 5 minutes while this app is open.")

conn = db_connect()
with st.spinner("Scanning market data and recent news…"):
    stocks, crypto, new_articles = run_scan(conn, stock_symbols, coin_ids)

scan_time = now_utc()
c1, c2, c3 = st.columns(3)
c1.metric("Stocks tracked", len(stocks))
c2.metric("Crypto assets tracked", len(crypto))
c3.metric("New feed items this scan", len(new_articles))
st.caption(f"Last scan: {scan_time} • Times shown in UTC")

tab1, tab2, tab3, tab4 = st.tabs(["Overview", "Stocks", "Crypto", "News intelligence"])

with tab1:
    left, right = st.columns(2)
    with left:
        st.subheader("Stock watchlist")
        if stocks.empty:
            st.warning("Stock data is temporarily unavailable. Try again shortly.")
        else:
            display = stocks.copy()
            display["Price"] = display["Price"].map(lambda x: f"${x:,.2f}")
            display["Daily change %"] = display["Daily change %"].map(lambda x: f"{x:+.2f}%")
            st.dataframe(display, use_container_width=True, hide_index=True)
    with right:
        st.subheader("Crypto watchlist")
        if crypto.empty:
            st.warning("Crypto data is temporarily unavailable. The free API may be rate-limiting requests.")
        else:
            display = crypto.copy()
            display["Price"] = display["Price"].map(lambda x: f"${x:,.6g}" if pd.notna(x) else "—")
            for col in ["24h change %", "7d change %"]:
                if col in display:
                    display[col] = display[col].map(lambda x: f"{x:+.2f}%" if pd.notna(x) else "—")
            display["Market cap"] = display["Market cap"].map(lambda x: f"${x:,.0f}" if pd.notna(x) else "—")
            st.dataframe(display, use_container_width=True, hide_index=True)

    st.subheader("Research priorities")
    recent = load_articles(conn, 100)
    if not recent.empty:
        recent["priority"], recent["assessment"] = zip(*recent.apply(
            lambda r: score_label(int(r["sentiment"]), int(r["catalyst_score"])), axis=1
        ))
        ranked = recent.sort_values(["priority", "published"], ascending=[False, False]).head(8)
        for _, row in ranked.iterrows():
            with st.container(border=True):
                st.markdown(f"**[{row['title']}]({row['link']})**")
                st.caption(f"{row['source']} • {row['published']} • Related: {row['relevance']}")
                st.write(f"{row['assessment']} · Priority score {row['priority']}/100 · Sentiment {row['sentiment']:+d}/5 · Catalyst indicators {row['catalyst_score']}/5")
                if row["summary"]:
                    st.write(row["summary"][:350] + ("…" if len(row["summary"]) > 350 else ""))

with tab2:
    st.subheader("Stock market data")
    if not stocks.empty:
        st.dataframe(stocks, use_container_width=True, hide_index=True)
        st.caption("Prices and volumes are supplied by Yahoo Finance via yfinance; availability and timing may vary.")
    st.markdown("**Medium-term research checklist**")
    st.write("- Compare revenue, margins, cash flow, debt, and valuation across several quarters.")
    st.write("- Read the company's latest earnings release and SEC filings.")
    st.write("- Check whether a headline changes the long-term business outlook or is only short-term noise.")

with tab3:
    st.subheader("Cryptocurrency market data")
    if not crypto.empty:
        st.dataframe(crypto, use_container_width=True, hide_index=True)
    st.caption("Crypto market data is supplied by CoinGecko's public API and may be delayed or rate-limited.")
    st.markdown("**Crypto research checklist**")
    st.write("- Review token utility, supply/unlocks, governance, security incidents, and developer/ecosystem activity.")
    st.write("- Distinguish network usage from token price speculation.")
    st.write("- Treat exchange listings, social-media claims, and anonymous rumors as unverified until corroborated.")

with tab4:
    st.subheader("Recent articles and extracted facts")
    articles = load_articles(conn, 250)
    if articles.empty:
        st.info("No articles have been collected yet.")
    else:
        articles["priority"], articles["assessment"] = zip(*articles.apply(
            lambda r: score_label(int(r["sentiment"]), int(r["catalyst_score"])), axis=1
        ))
        search = st.text_input("Search headlines, summaries, or tickers")
        assessment_filter = st.multiselect(
            "Filter research assessment",
            ["High research priority", "Worth reviewing", "Monitor", "Risk flag"],
            default=["High research priority", "Worth reviewing", "Risk flag"]
        )
        filtered = articles.copy()
        if search:
            mask = (
                filtered["title"].str.contains(search, case=False, na=False) |
                filtered["summary"].str.contains(search, case=False, na=False) |
                filtered["relevance"].str.contains(search, case=False, na=False)
            )
            filtered = filtered[mask]
        if assessment_filter:
            filtered = filtered[filtered["assessment"].isin(assessment_filter)]
        for _, row in filtered.iterrows():
            with st.expander(f"{row['assessment']} · {row['title']}"):
                st.markdown(f"[Open original article]({row['link']})")
                st.caption(f"{row['source']} • Published: {row['published']} • First seen: {row['first_seen']}")
                st.write(f"Related assets: **{row['relevance']}**")
                st.write(f"Sentiment keyword score: **{row['sentiment']:+d}/5**")
                st.write(f"Potential catalyst indicators: **{row['catalyst_score']}/5**")
                st.write(row["summary"] or "No publisher summary was available.")

st.divider()
st.caption(
    "Limitations: This first version uses RSS headlines/summaries and rule-based keyword scoring. "
    "It does not understand full article context, verify claims, forecast prices, or execute trades. "
    "Use original sources and independent research. Not financial advice."
)
