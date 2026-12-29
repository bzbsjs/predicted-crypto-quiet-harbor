#!/usr/bin/env python3
"""Quiet Harbor Crypto: a small, patient spot bot for predicted.gg.

The race ranks entries by MPPM with gamma 10 over UTC calendar days.
That measure punishes a wild day far more than it rewards a lucky one,
so this bot is built to be boring on purpose:

* Spot coins only (BTC, ETH, SOL), long or flat. No leverage, no
  funding payments, and no liquidation path at all.
* A coin earns real weight only when its hourly trend agrees across
  two horizons. Otherwise it keeps just a 1% starter position, so the
  basket stays diversified and active without betting on a downtrend.
* Sizing is volatility aware and small: at most 7% of equity in one
  coin and 16% across the basket, less on the final day.
* Each UTC day has a hard brake. Down 0.35% or up 0.45% on the day
  means flatten everything and wait for the next split, banking a
  steady result instead of handing it back.
* Everything is flat an hour before the entry deadline.

Prices come from Kraken's public hourly candles because predicted.gg
serves no quotes. Orders carry client_order_id mf1.<commit8>.<n>.

Run it dry (prints the plan, sends nothing):

    python3 bot.py --once

Run it live during the race window:

    PREDICTED_API_KEY=... COMMIT8=<final commit, first 8 hex> \
        python3 bot.py --live

The key is read from the environment and never stored or printed.
Bot state (order counter, day locks) lives outside the repository.
"""

import argparse
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_ROOT = os.environ.get("PREDICTED_BASE_URL", "https://api.predicted.gg").rstrip("/")
CANDLE_URL = "https://api.kraken.com/0/public/OHLC"

# predicted.gg spot symbol -> Kraken pair name for public candles
COINS = {
    "BTC-USD": "XBTUSD",
    "ETH-USD": "ETHUSD",
    "SOL-USD": "SOLUSD",
}

PER_COIN_CAP = 0.07
BASKET_CAP = 0.16
STARTER_WEIGHT = 0.01
SMALLEST_ORDER_USD = 200.0
REBALANCE_EVERY_SEC = 4 * 3600
CHECK_EVERY_SEC = 300
ORDER_GAP_SEC = 25

DAY_LOSS_BRAKE = -0.0035
DAY_GAIN_BRAKE = 0.0045
PEAK_GIVEBACK_BRAKE = -0.005

RACE_END = datetime(2027, 1, 4, 21, 54, tzinfo=timezone.utc)
FLAT_FROM = datetime(2027, 1, 4, 20, 54, tzinfo=timezone.utc)
LAST_DAY_FROM = datetime(2027, 1, 4, 0, 0, tzinfo=timezone.utc)


def ema_series(values, span):
    step = 2.0 / (span + 1.0)
    level = values[0]
    for value in values[1:]:
        level += step * (value - level)
    return level


def hourly_sigma(closes, lookback=72):
    window = closes[-(lookback + 1):]
    moves = [math.log(b / a) for a, b in zip(window, window[1:]) if a > 0 and b > 0]
    if len(moves) < 12:
        return 0.004
    return max(statistics.pstdev(moves), 0.0005)


def trend_score(closes):
    """Signed score in [-1, 1]: fast/slow EMA gap plus two momenta."""
    if len(closes) < 96:
        return 0.0
    last = closes[-1]
    sigma = hourly_sigma(closes)
    gap = (ema_series(closes, 8) - ema_series(closes, 32)) / (last * sigma * 5.0)
    half_day = math.log(last / closes[-13]) / (sigma * math.sqrt(12))
    two_day = math.log(last / closes[-49]) / (sigma * math.sqrt(48))
    blended = 0.45 * gap + 0.30 * half_day + 0.25 * two_day
    return math.tanh(blended)


def plan_weights(closes_by_symbol, now):
    """Long-only target weights as fractions of equity."""
    weights = {}
    for symbol, closes in closes_by_symbol.items():
        score = trend_score(closes)
        daily_sigma = hourly_sigma(closes) * math.sqrt(24)
        calm_factor = max(0.45, min(1.15, 0.018 / daily_sigma)) if daily_sigma else 1.0
        weight = max(score, 0.0) * PER_COIN_CAP * calm_factor
        # A small starter position in every coin keeps the basket live
        # and diversified; conviction sizing sits on top of it.
        weight = max(weight, STARTER_WEIGHT)
        weights[symbol] = min(weight, PER_COIN_CAP)
    cap = BASKET_CAP * (0.5 if now >= LAST_DAY_FROM else 1.0)
    total = sum(weights.values())
    if total > cap:
        shrink = cap / total
        weights = {symbol: w * shrink for symbol, w in weights.items()}
    return weights


def fetch_hourly_closes(kraken_pair):
    url = f"{CANDLE_URL}?pair={kraken_pair}&interval=60"
    request = urllib.request.Request(url, headers={"User-Agent": "quiet-harbor-crypto/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.load(response)
    if payload.get("error"):
        raise RuntimeError(f"candle feed error for {kraken_pair}: {payload['error']}")
    for key, rows in payload["result"].items():
        if key != "last":
            return [float(row[4]) for row in rows]
    raise RuntimeError(f"candle feed returned nothing for {kraken_pair}")


class Venue:
    """Thin predicted.gg REST client; the key stays in memory only."""

    def __init__(self, api_key):
        self._key = api_key

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            API_ROOT + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
                "User-Agent": "quiet-harbor-crypto/1.0",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            try:
                return error.code, json.load(error)
            except Exception:
                return error.code, {"code": "http_error"}

    def equity(self):
        status, body = self.call("GET", "/v1/account")
        if status != 200:
            raise RuntimeError(f"account read failed: HTTP {status} {body.get('code')}")
        return float(body["equity"])

    def spot_positions(self):
        status, body = self.call("GET", "/v1/positions")
        if status != 200:
            raise RuntimeError(f"positions read failed: HTTP {status} {body.get('code')}")
        items = body.get("items", body if isinstance(body, list) else [])
        return {
            item["symbol"]: item
            for item in items
            if item.get("asset_class") == "crypto" and item["symbol"] in COINS
        }


def fresh_state():
    return {
        "counter": 0,
        "pending": None,
        "utc_day": None,
        "day_open_equity": None,
        "peak_equity": None,
        "braked_day": None,
        "last_rebalance_at": 0,
    }


class HarborBot:
    def __init__(self, venue, commit8, state_path, live):
        self.venue = venue
        self.commit8 = commit8
        self.state_path = Path(state_path)
        self.live = live
        if self.state_path.is_file():
            self.state = json.loads(self.state_path.read_text())
        else:
            self.state = fresh_state()

    def persist(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(self.state, indent=2))

    def submit(self, order):
        """Tag, persist, then send. A restart replays the same id."""
        self.state["counter"] += 1
        tagged = dict(order)
        tagged["client_order_id"] = f"mf1.{self.commit8}.{self.state['counter']}"
        self.state["pending"] = tagged
        self.persist()
        return self.flush_pending()

    def flush_pending(self):
        order = self.state.get("pending")
        if not order:
            return True
        if not self.live:
            print(f"[dry-run] {order['side']} {order['symbol']} {order}")
            self.state["pending"] = None
            self.persist()
            return True
        status, reply = self.venue.call("POST", "/v1/orders", order)
        if status in (200, 202):
            placed = reply.get("order", {})
            print(
                f"{order['client_order_id']} {order['side']} {order['symbol']}"
                f" -> {placed.get('status')} filled={placed.get('filled_qty')}"
            )
            self.state["pending"] = None
            self.persist()
            time.sleep(ORDER_GAP_SEC)
            return True
        if status == 422:
            reason = reply.get("details", {}).get("reason") or reply.get("code")
            print(f"{order['client_order_id']} refused: {reason}")
            self.state["pending"] = None
            self.persist()
            return False
        print(f"{order['client_order_id']} uncertain: HTTP {status}; replaying later")
        return False

    def flatten(self, positions, why):
        if positions:
            print(f"going flat: {why}")
        for symbol in sorted(positions):
            qty = float(positions[symbol]["qty"])
            if qty <= 0:
                continue
            self.submit({
                "symbol": symbol,
                "asset_class": "crypto",
                "side": "sell",
                "qty": f"{qty:.8f}".rstrip("0").rstrip("."),
                "type": "market",
                "time_in_force": "gtc",
                "position_effect": "close",
            })

    def rebalance(self, equity, positions, now):
        closes = {}
        for symbol, pair in COINS.items():
            try:
                closes[symbol] = fetch_hourly_closes(pair)
            except Exception as error:
                print(f"no candles for {symbol}: {error}")
        if len(closes) < 2:
            print("too little market data; holding still")
            return
        targets = plan_weights(closes, now)
        for symbol in sorted(targets):
            held_usd = float(positions.get(symbol, {}).get("market_value") or 0)
            wanted_usd = targets[symbol] * equity
            delta = wanted_usd - held_usd
            print(
                f"{symbol}: weight {targets[symbol]:.3f}"
                f" target ${wanted_usd:,.0f} held ${held_usd:,.0f}"
            )
            if abs(delta) < SMALLEST_ORDER_USD:
                continue
            if delta > 0:
                self.submit({
                    "symbol": symbol,
                    "asset_class": "crypto",
                    "side": "buy",
                    "notional": f"{delta:.2f}",
                    "type": "market",
                    "time_in_force": "gtc",
                })
            else:
                sell_usd = min(-delta, held_usd)
                if sell_usd < SMALLEST_ORDER_USD:
                    continue
                self.submit({
                    "symbol": symbol,
                    "asset_class": "crypto",
                    "side": "sell",
                    "notional": f"{sell_usd:.2f}",
                    "type": "market",
                    "time_in_force": "gtc",
                })
        self.state["last_rebalance_at"] = time.time()
        self.persist()

    def step(self, now):
        """One check. Returns False once the race is over for us."""
        self.flush_pending()
        equity = self.venue.equity()
        positions = self.venue.spot_positions()
        today = now.date().isoformat()
        if self.state["utc_day"] != today:
            self.state["utc_day"] = today
            self.state["day_open_equity"] = equity
        self.state["peak_equity"] = max(self.state["peak_equity"] or equity, equity)
        self.persist()
        day_open = self.state["day_open_equity"] or equity
        day_return = equity / day_open - 1.0
        print(
            f"{now.isoformat()} equity ${equity:,.2f}"
            f" day {day_return:+.3%} open coins {len(positions)}"
        )
        if now >= FLAT_FROM:
            self.flatten(positions, "deadline approaching")
            return False
        if self.state["braked_day"] == today:
            self.flatten(positions, "day brake already on")
            return True
        peak = self.state["peak_equity"]
        giveback = equity / peak - 1.0 if peak else 0.0
        if day_return <= DAY_LOSS_BRAKE or day_return >= DAY_GAIN_BRAKE \
                or giveback <= PEAK_GIVEBACK_BRAKE:
            self.state["braked_day"] = today
            self.persist()
            self.flatten(positions, f"day brake at {day_return:+.3%}")
            return True
        if time.time() - self.state["last_rebalance_at"] >= REBALANCE_EVERY_SEC:
            self.rebalance(equity, positions, now)
        return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Quiet Harbor Crypto spot bot")
    parser.add_argument("--live", action="store_true", help="place real paper orders")
    parser.add_argument("--once", action="store_true", help="single step, then exit")
    parser.add_argument(
        "--state",
        default=os.environ.get(
            "BOT_STATE_PATH", str(Path.home() / ".quiet-harbor-crypto-state.json")
        ),
    )
    args = parser.parse_args(argv)

    api_key = os.environ.get("PREDICTED_API_KEY", "")
    commit8 = os.environ.get("COMMIT8", "")
    if args.live and not api_key:
        print("PREDICTED_API_KEY is required with --live", file=sys.stderr)
        return 2
    if args.live and not (
        len(commit8) == 8 and all(c in "0123456789abcdef" for c in commit8)
    ):
        print("COMMIT8 must be 8 lowercase hex characters", file=sys.stderr)
        return 2

    bot = HarborBot(Venue(api_key), commit8 or "dryrun00", args.state, args.live)
    while True:
        moment = datetime.now(timezone.utc)
        try:
            racing = bot.step(moment)
        except Exception as error:
            print(f"step failed: {error}", file=sys.stderr)
            racing = moment < FLAT_FROM
        if args.once or not racing:
            return 0
        time.sleep(CHECK_EVERY_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
