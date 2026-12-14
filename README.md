# NIFTY/BANKNIFTY Trading Bot

A minimal, modular trading bot framework for NSE NIFTY and BANKNIFTY indices with paper trading and risk management.

## Setup

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Copy the environment template:

```bash
copy .env.example .env    # Windows
# or
cp .env.example .env      # Linux/macOS
```

3. Edit `.env` with your actual broker API credentials and any custom settings.

4. Run the bot:

```bash
python main.py
```

## Development

### Running Tests

```bash
# Run all tests
pytest tests/ -v

# Run smoke test (paper trading mode)
PAPER_TRADE=True python smoke_test.py
```

### Git Commands

```bash
# Initialize git repository
git init

# Add all files
git add .

# Create initial commit
git commit -m "Initial commit: NIFTY/BANKNIFTY trading bot"

# Rename default branch to main
git branch -M main

# Add remote repository
git remote add origin <YOUR_GITHUB_REPO_URL>

# Push to remote
git push -u origin main
```

## Configuration

All configuration is loaded from environment variables in `.env`:

- `PAPER_TRADE` - Enable paper trading mode (default: True)
- `LIVE_TRADING_ENABLED` - Enable live trading (default: False)
- `MAX_DAILY_LOSS` - Maximum daily loss limit in INR (default: 2000)
- `MAX_CONCURRENT_POSITIONS` - Max open positions (default: 3)
- `NIFTY_LOT_SIZE` - Lot size for NIFTY options (default: 75)
- `BANKNIFTY_LOT_SIZE` - Lot size for BANKNIFTY options (default: 35)
- `MARKET_OPEN` - Market open time IST (default: 09:15)
- `MARKET_CLOSE` - Market close time IST (default: 15:30)
- `NO_ENTRY_AFTER` - No new entries after this time (default: 15:15)

## Broker Integration (Zerodha Kite Connect)

### Daily Login Flow

Before enabling live trading, you need to obtain a valid access token:

1. **Get API Credentials** from https://kite.trade
   - Sign up and create a developer account
   - Create a new API key (free for personal use)

2. **Generate Login URL and Get Request Token**:

```bash
# First, ensure .env has your API key
echo "BROKER_API_KEY=your_api_key" >> .env

# Generate login URL
python scripts/kite_login.py url
```

3. **Login via Browser**
   - Copy the printed URL and open in your browser
   - Login to Zerodha and authorize the app
   - You'll be redirected to a URL like: `https://your-app.kite.trade/connect/login?v=3&request_token=xxxxxx`
   - Copy the `request_token` value

4. **Exchange for Access Token**:

```bash
python scripts/kite_login.py login --request-token xxxxxx
```

5. **Verify Access Token**
   - The script will update `.env` with `BROKER_ACCESS_TOKEN`
   - Access tokens expire after 1 day - refresh daily!

### Enabling Live Trading

Update your `.env` file:

```bash
# First, get your access token using the login flow above
# Then enable live trading:

PAPER_TRADE=false
LIVE_TRADING_ENABLED=true
BROKER_ACCESS_TOKEN=your_access_token_here
```

⚠️ **Safety Check**: The bot will NOT run live orders unless:
- `PAPER_TRADE=false` AND
- `LIVE_TRADING_ENABLED=true` AND
- Valid `BROKER_API_KEY` and `BROKER_ACCESS_TOKEN` are present

## Paper-to-Live Checklist

Before enabling live trading:

- [ ] Generate fresh access token using `scripts/kite_login.py`
- [ ] Access token valid (expires daily at login time)
- [ ] Test strategy in paper mode: `PAPER_TRADE=True`
- [ ] Verify smoke test passes: `python smoke_test.py`
- [ ] Check position sizing logic
- [ ] Verify SL/TP levels are appropriate
- [ ] Set correct lot sizes for your account
- [ ] Review daily loss limit: `MAX_DAILY_LOSS`
- [ ] Confirm market hours in your timezone
- [ ] Test with small positions first
- [ ] Have stop-loss monitoring ready

## Safety Features

1. **Paper Trading by Default** - Defaults to paper mode until you explicitly enable live trading
2. **Daily Loss Limit** - Auto-halts trading if loss limit reached
3. **Max Positions** - Prevents over-exposure with position limits
4. **Market Hours** - Respects market open/close times
5. **No Entry After 15:15** - Prevents new entries in final 15 minutes
6. **Idempotency Keys** - Prevents duplicate orders on retries
7. **Credential Validation** - Aborts if live mode enabled without credentials

## Broker Adapters

### Zerodha Kite Connect

```python
from data.market_feed import ZerodhaKiteFeed
from execution.order_manager import ZerodhaKiteOrderAdapter

# Live market feed
feed = ZerodhaKiteFeed(
    api_key="your_key",
    access_token="your_token",
)

# Live order adapter
adapter = ZerodhaKiteOrderAdapter(
    api_key="your_key",
    access_token="your_token",
    paper_trade=False,
    live_trading_enabled=True,
)
```

## Architecture

```
trade/
├── config/
│   └── settings.py          # Environment configuration & validation
├── data/
│   └── market_feed.py       # Market feed (Simulated + ZerodhaKite)
├── strategy/
│   └── signal_engine.py     # EMA crossover & RSI signal generation
├── risk/
│   └── risk_guard.py        # Risk management & position limits
├── execution/
│   └── order_manager.py     # Order placement with idempotency
├── storage/
│   └── db.py                # SQLite persistence for trades
├── scripts/
│   └── kite_login.py        # Kite token generator helper
├── main.py                  # Main entry point with mode routing
├── smoke_test.py            # Smoke test for verification
├── requirements.txt
├── .env.example
├── .gitignore
├── .github/
│   └── workflows/
│       └── ci.yml           # CI/CD workflow
└── tests/
    ├── test_signal_engine.py
    ├── test_risk_guard.py
    ├── test_order_manager.py
    ├── test_storage.py
    ├── test_option_selector.py
    ├── test_broker_adapter.py
    └── test_mode_routing.py
```

## Trade Logging

All trades are logged to `trades.db` (SQLite) with:

- Entry/exit prices
- PnL calculations
- Option symbol and expiry
- Stop-loss and target levels
- Timestamps

Access via:

```python
from storage.db import Database

db = Database("trades.db")
db.connect()

# Get today's trades
trades = db.get_today_trades()

# Get daily PnL
pnl = db.get_daily_pnl()
```

## Project for Future Expansion

- Add broker WebSocket/REST adapters
- Implement additional strategies (RSIs, mean-reversion)
- Add backtesting framework
- Implement position sizing
- Add stop-loss/take-profit automation
- Integrate with more brokers (Angel One, DhanHQ)