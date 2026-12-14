# Trading Bot Checklist

## 1. Local .env Setup

Before running the bot, copy `.env.example` to `.env` and fill in your credentials:

```bash
copy .env.example .env    # Windows
# or
cp .env.example .env      # Linux/macOS
```

**Required for Live Trading:**
```
BROKER_API_KEY=your_kite_api_key
BROKER_API_SECRET=your_kite_api_secret
```

**Default (Safe for Testing):**
```
PAPER_TRADE=True
LIVE_TRADING_ENABLED=False
```

## 2. Daily Morning Token Generation

For live trading, generate a fresh access token each morning (tokens expire after 1 day):

```bash
# Step 1: Print login URL
python scripts/kite_login.py url

# Step 2: Open the URL in browser, login, copy request_token from callback

# Step 3: Exchange for access token
python scripts/kite_login.py login --request-token YOUR_TOKEN_HERE
```

The script will update `.env` with `BROKER_ACCESS_TOKEN`.

## 3. Paper Trading Verification

```bash
# Ensure paper trading mode
python main.py
# Or explicitly:
PAPER_TRADE=True python main.py
```

Check results:
```bash
# View trades in SQLite
sqlite3 trades.db "SELECT * FROM trades;"
sqlite3 trades.db "SELECT * FROM daily_pnl;"
```

Run smoke test:
```bash
python smoke_test.py
pytest tests/ -v
```

## 4. Safe Transition to Live Trading

Before enabling live trading:

- [ ] Generate fresh access token this morning
- [ ] Access token valid (not expired)
- [ ] Verify paper trading strategy works as expected
- [ ] Check position sizing logic
- [ ] Confirm SL/TP levels are appropriate
- [ ] Run with 1 lot maximum for first live trade
- [ ] Monitor first few trades manually

To enable live trading:
```bash
# Edit .env:
PAPER_TRADE=false
LIVE_TRADING_ENABLED=true
```

**IMPORTANT:** The bot has a safety check that will abort live trading if:
- `BROKER_API_KEY` is missing
- `BROKER_ACCESS_TOKEN` is missing

The bot will automatically fallback to paper mode in these cases.

## 5. Daily Operations

**Morning:**
- Run `scripts/kite_login.py` to get fresh token
- Start `main.py`

**During Market (9:15 - 15:15 IST):**
- Monitor logs for signals and executions
- Check `trades.db` for position updates

**After Market (15:15 IST):**
- Bot automatically squares off all positions
- Check daily PnL in `trades.db`

## 6. Troubleshooting

| Issue | Solution |
|-------|----------|
| "Missing credentials" error | Check `.env` has `BROKER_API_KEY` and `BROKER_ACCESS_TOKEN` |
| "Access token expired" | Re-run `scripts/kite_login.py` for fresh token |
| No signals generated | Check market data feed, ensure enough candle history |
| Trades not logging | Check `trades.db` file permissions |
| CI tests failing | Run `pytest tests/ -v --tb=short` locally first |