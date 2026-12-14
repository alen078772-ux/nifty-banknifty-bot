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

## Architecture

```
trade/
├── config/
│   └── settings.py          # Environment configuration & validation
├── data/
│   └── market_feed.py       # Market feed interface + simulated feed
├── strategy/
│   └── signal_engine.py     # EMA crossover & RSI signal generation
├── risk/
│   └── risk_guard.py        # Risk management & position limits
├── execution/
│   └── order_manager.py     # Order placement with idempotency
├── storage/
│   └── db.py                # SQLite persistence for trades
├── main.py                  # Main entry point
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
    └── test_storage.py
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

## Safety Features

1. **Paper Trading by Default** - Defaults to paper mode until you explicitly enable live trading
2. **Daily Loss Limit** - Auto-halts trading if loss limit reached
3. **Max Positions** - Prevents over-exposure with position limits
4. **Market Hours** - Respects market open/close times
5. **No Entry After 15:15** - Prevents new entries in final 15 minutes
6. **Idempotency Keys** - Prevents duplicate orders on retries

## CI/CD

The project includes GitHub Actions CI workflow that:
- Runs on push and pull_request events
- Tests on Python 3.11 and 3.12 on Ubuntu
- Installs dependencies and runs pytest
- Runs smoke test in paper trading mode

## Project for Future Expansion

- Add broker WebSocket/REST adapters
- Implement additional strategies (RSIs, mean-reversion)
- Add backtesting framework
- Implement position sizing
- Add stop-loss/take-profit automation