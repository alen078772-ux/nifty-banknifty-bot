#!/usr/bin/env python3
"""CLI helper for generating Zerodha Kite access tokens.

This script simplifies the Kite Connect authentication flow:
1. Generates and prints the login URL (requires API key and request_token from user)
2. After login, exchanges request_token for access_token
3. Updates .env file with the new access_token

Usage:
    python scripts/kite_login.py url      # Print login URL
    python scripts/kite_login.py login    # Interactive login flow

Prerequisites:
    - BROKER_API_KEY set in .env or environment
    - BROKER_API_SECRET set in .env or environment

Steps:
    1. Run: python scripts/kite_login.py url
    2. Copy the printed URL and open in browser
    3. Login to Zerodha and authorize the app
    4. You'll be redirected to a URL like:
       https://your-app.kite.trade/connect/login?v=3&request_token=xxxxxx
    5. Copy the request_token value
    6. Run: python scripts/kite_login.py login --request-token xxxxxx
"""

import argparse
import os
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from config.settings import get_settings


def get_login_url(api_key: str) -> str:
    """Generate the Kite login URL.

    Args:
        api_key: Your Kite API key from https://kite.trade

    Returns:
        Login URL to open in browser
    """
    return f"https://kite.trade/connect/login?v=3&api_key={api_key}"


def exchange_request_token(api_key: str, api_secret: str, request_token: str) -> str:
    """Exchange request_token for access_token via Kite API.

    Args:
        api_key: Kite API key
        api_secret: Kite API secret
        request_token: Token obtained after login

    Returns:
        Access token (valid for 1 day)
    """
    try:
        import requests

        response = requests.post(
            "https://api.kite.trade/api/v3/login",
            data={
                "api_key": api_key,
                "access_token": request_token,  # Kite uses 'access_token' in request for login
            },
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )

        if response.status_code != 200:
            # Try alternative endpoint
            response = requests.post(
                f"https://api.kite.trade/api/v3/calculate_api_key_and_login_request_token",
                data={
                    "api_key": api_key,
                    "request_token": request_token,
                },
            )

        data = response.json()

        if "access_token" in data:
            return data["access_token"]
        else:
            print(f"Error: {data}")
            raise ValueError("Failed to get access_token")

    except ImportError:
        raise ImportError("requests package required: pip install requests")


def update_env_file(access_token: str, env_path: Path) -> None:
    """Update .env file with the new access_token.

    Args:
        access_token: The Kite access token
        env_path: Path to .env file
    """
    if not env_path.exists():
        print(f"Warning: {env_path} not found, creating...")

    # Read existing content or start fresh
    if env_path.exists():
        content = env_path.read_text()
    else:
        content = ""

    lines = content.split("\n")
    updated_lines = []
    found = False

    for line in lines:
        if line.startswith("BROKER_ACCESS_TOKEN="):
            updated_lines.append(f"BROKER_ACCESS_TOKEN={access_token}")
            found = True
        else:
            updated_lines.append(line)

    if not found:
        # Add to end of file
        if content and not content.endswith("\n"):
            updated_lines.append("")
        updated_lines.append(f"BROKER_ACCESS_TOKEN={access_token}")

    env_path.write_text("\n".join(updated_lines))


def print_instructions():
    """Print detailed login instructions."""
    print("=" * 60)
    print("ZERODHA KITE CONNECT LOGIN SETUP")
    print("=" * 60)
    print()
    print("Step 1: Get your API credentials from https://kite.trade")
    print("  - Sign up at kite.trade")
    print("  - Go to Developer Dashboard")
    print("  - Create a new API key (free for personal use)")
    print()
    print("Step 2: Set your credentials in .env file:")
    print("  BROKER_API_KEY=your_api_key_here")
    print("  BROKER_API_SECRET=your_api_secret_here")
    print()
    print("Step 3: Generate authentication URL and login:")
    print("  python scripts/kite_login.py url")
    print()
    print("Step 4: After login, exchange for access token:")
    print("  python scripts/kite_login.py login --request-token <token_from_url>")
    print()
    print("Step 5: Set live trading flags in .env:")
    print("  PAPER_TRADE=false")
    print("  LIVE_TRADING_ENABLED=true")
    print()
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description="Generate Kite Connect login URL and exchange for access token"
    )
    parser.add_argument(
        "action",
        choices=["url", "login", "instructions"],
        help="Action: url=print login URL, login=exchange token, instructions=show guide",
    )
    parser.add_argument(
        "--request-token",
        type=str,
        help="Request token from the login callback URL",
    )
    parser.add_argument(
        "--env-path",
        type=str,
        default=".env",
        help="Path to .env file (default: .env in project root)",
    )

    args = parser.parse_args()

    if args.action == "instructions":
        print_instructions()
        return 0

    # Load settings
    try:
        settings = get_settings()
    except Exception as e:
        print(f"Error loading settings: {e}")
        return 1

    api_key = settings.broker_api_key or os.getenv("BROKER_API_KEY", "")
    api_secret = settings.broker_api_secret or os.getenv("BROKER_API_SECRET", "")
    access_token = settings.broker_access_token or os.getenv("BROKER_ACCESS_TOKEN", "")

    env_path = Path(args.env_path)

    if args.action == "url":
        if not api_key:
            print("Error: BROKER_API_KEY not set")
            print("Set it in .env file: BROKER_API_KEY=your_key")
            return 1

        login_url = get_login_url(api_key)
        print("=" * 60)
        print("KITE LOGIN URL")
        print("=" * 60)
        print(login_url)
        print()
        print("Copy this URL, open in browser, login, and copy the request_token")
        print("Then run: python scripts/kite_login.py login --request-token <token>")
        return 0

    elif args.action == "login":
        if not api_key:
            print("Error: BROKER_API_KEY not set in .env")
            print("Set it first: BROKER_API_KEY=your_key")
            return 1

        if not api_secret:
            print("Error: BROKER_API_SECRET not set in .env")
            print("Set it first: BROKER_API_SECRET=your_secret")
            return 1

        if not args.request_token:
            print("Error: --request-token required")
            print("Usage: python scripts/kite_login.py login --request-token <token>")
            return 1

        print(f"Exchanging request token for access token...")

        try:
            new_access_token = exchange_request_token(
                api_key, api_secret, args.request_token
            )
            print(f"Access Token: {new_access_token}")

            # Update .env file
            update_env_file(new_access_token, env_path)
            print(f"Updated {env_path} with access_token")

            print()
            print("IMPORTANT: Access tokens expire after 1 day!")
            print("Refresh daily by re-running this script.")
            print()
            print("Now you can enable live trading by setting:")
            print("  PAPER_TRADE=false")
            print("  LIVE_TRADING_ENABLED=true")

        except Exception as e:
            print(f"Error: {e}")
            print()
            print("If you get 'invalid request token' error:")
            print("  - Make sure you just logged in (tokens expire quickly)")
            print("  - Try opening the login URL again to get a new token")
            return 1

        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())