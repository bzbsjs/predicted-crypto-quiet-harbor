#!/usr/bin/env python3
"""Offline checks for the Quiet Harbor sizing and signal logic."""

import math
from datetime import datetime, timezone

import bot


def rising(start=100.0, step=0.0015, hours=160):
    return [start * (1 + step) ** i for i in range(hours)]


def falling(start=100.0, step=0.0015, hours=160):
    return [start * (1 - step) ** i for i in range(hours)]


def choppy(hours=160):
    return [100.0 + 2.0 * math.sin(i / 5.0) for i in range(hours)]


def main():
    up = bot.trend_score(rising())
    down = bot.trend_score(falling())
    assert up > 0.4, up
    assert down < -0.4, down
    assert abs(bot.trend_score(choppy())) < 0.9

    mid_race = datetime(2027, 1, 1, tzinfo=timezone.utc)
    weights = bot.plan_weights(
        {"BTC-USD": rising(), "ETH-USD": rising(50), "SOL-USD": falling(20)},
        mid_race,
    )
    assert all(0.0 <= w <= bot.PER_COIN_CAP + 1e-9 for w in weights.values()), weights
    assert sum(weights.values()) <= bot.BASKET_CAP + 1e-9, weights
    assert weights["SOL-USD"] == bot.STARTER_WEIGHT, weights
    assert weights["BTC-USD"] > bot.STARTER_WEIGHT, weights

    last_day = datetime(2027, 1, 4, 6, 0, tzinfo=timezone.utc)
    late = bot.plan_weights(
        {"BTC-USD": rising(), "ETH-USD": rising(50), "SOL-USD": rising(20)},
        last_day,
    )
    assert sum(late.values()) <= bot.BASKET_CAP / 2 + 1e-9, late

    flat = bot.plan_weights({"BTC-USD": falling()}, mid_race)
    assert flat["BTC-USD"] == bot.STARTER_WEIGHT, flat

    print("all offline checks passed")
    print("sample weights:", {k: round(v, 4) for k, v in weights.items()})


if __name__ == "__main__":
    main()
