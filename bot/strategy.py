"""The 'favorite dip' rules. Pure functions, no network, so they can be tested offline.

Idea: a team priced 70c+ before the start falls behind in the 1st quarter and its price
drops. Backtests and two weeks of paper trading (Nov 2026) found the edge only in Q1, so
since Nov 30 2026 the bot buys only in Q1, running four versions side by side
(config.VARIANTS), each a separate paper book. Positions from the old Q1-Q2 rule carry
variant "old".
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from . import config
from .espn import assign_events, team_code_in_game


def dipped(ask: float, pre: float, dip: float) -> bool:
    """ask is at least `dip` below the pre-game price (to the cent; avoids 0.82-0.15 = 0.6699999)."""
    return round(ask, 4) <= round(pre - dip, 4)


def taker_fee(contracts: int, price: float) -> float:
    raw = config.TAKER_FEE_RATE * contracts * price * (1 - price)
    return math.ceil(round(raw * 100, 6)) / 100.0


def new_state() -> dict:
    return {"version": 2, "games": {}, "open": [], "closed": []}


def migrate(state: dict) -> dict:
    """Old (single-rule) state -> versioned state. Old positions become variant "old"."""
    if state.get("version") == 2:
        return state
    for p in state.get("open", []) + state.get("closed", []):
        p.setdefault("variant", "old")
        p.setdefault("lot", 1)
    for rec in state.get("games", {}).values():
        if not isinstance(rec.get("entered"), dict):
            rec["entered"] = {"old": len(rec.get("entered") or [])}
    state["version"] = 2
    return state


def clock_seconds(clock: str) -> float | None:
    """ESPN displayClock: "6:13" or "26.0" (under a minute)."""
    try:
        if ":" in clock:
            m, sec = clock.split(":")
            return int(m) * 60 + float(sec)
        return float(clock)
    except (TypeError, ValueError):
        return None


def in_window(variant: dict, game: dict, quarter_minutes: int) -> bool:
    if game["period"] != 1:
        return False
    if variant.get("early_q1"):
        secs = clock_seconds(game.get("clock", ""))
        return secs is not None and secs > quarter_minutes * 60 / 2
    return True


def _game_rec(state: dict, event: str) -> dict:
    return state["games"].setdefault(event, {
        "pregame": {},        # team -> last mid seen before tip
        "favorite": None,     # locked at tip
        "fav_pregame": None,
        "entered": {},        # variant -> lots bought in this game
        "espn_id": None,
        "date": None,
    })


def step(state: dict, markets: list[dict], games: list[dict], now: datetime | None = None,
         pregame_lookup=None, quarter_minutes: int = 12, variants: dict | None = None) -> list[dict]:
    """Update state with one snapshot. Returns new paper entries (for alerts).

    pregame_lookup(market, game) -> mid price at tip, used when the bot first sees a
    game after it already started (so the favorite can still be identified).
    """
    now = now or datetime.now(timezone.utc)
    by_event: dict[str, list[dict]] = {}
    for m in markets:
        by_event.setdefault(m["event"], []).append(m)

    entries = []
    matched = assign_events(by_event, games)
    for event, mkts in by_event.items():
        game = matched.get(event)
        if not game:
            continue
        rec = _game_rec(state, event)
        rec["espn_id"] = game["id"]
        rec["date"] = str(mkts[0]["date"]) if mkts[0]["date"] else rec["date"]

        # 1) before tip: keep the latest pre-game price for each team
        if game["state"] == "pre":
            for m in mkts:
                code = team_code_in_game(m, game)
                if code and m["mid"] is not None:
                    rec["pregame"][code] = round(m["mid"], 4)
            continue

        if game["state"] != "in":
            continue

        # 2) missed tip? look up the pre-game price from Kalshi's price history
        if (rec["favorite"] is None and not rec["pregame"] and pregame_lookup
                and rec.get("lookup_tries", 0) < 5):
            rec["lookup_tries"] = rec.get("lookup_tries", 0) + 1
            for m in mkts:
                code = team_code_in_game(m, game)
                if not code:
                    continue
                try:
                    p = pregame_lookup(m, game)
                except Exception as e:
                    print(f"[pregame lookup {m['ticker']}] {e}")
                    p = None
                if p is not None:
                    rec["pregame"][code] = p
            rec["pregame_source"] = "history"
            if len(rec["pregame"]) < 2:      # couldn't get both sides: try again next loop
                rec["pregame"] = {}

        # 3) at tip: lock the favorite (only if we have a pre-game price)
        if rec["favorite"] is None and rec["pregame"]:
            fav, p = max(rec["pregame"].items(), key=lambda kv: kv[1])
            rec["favorite"] = fav if p >= config.FAVORITE_MIN_PREGAME else ""
            rec["fav_pregame"] = p
        fav = rec["favorite"]
        if not fav:
            continue

        mkt = next((m for m in mkts if team_code_in_game(m, game) == fav), None)
        if not mkt or mkt["ask"] is None or mkt["bid"] is None:
            continue

        if game["period"] != 1:              # Q1 only
            continue
        ask, bid = mkt["ask"], mkt["bid"]
        if ask < config.MIN_ENTRY_PRICE or ask - bid > config.MAX_SPREAD:
            continue

        pre = rec["fav_pregame"]
        entered = rec.setdefault("entered", {})
        opp = next((c for c in game["teams"] if c != fav), "")
        for key, v in (variants or config.VARIANTS).items():
            lots = entered.get(key, 0)
            if lots == 0:
                if not (in_window(v, game, quarter_minutes) and dipped(ask, pre, v["dip"])):
                    continue
            elif lots == 1 and v.get("add_dip") and dipped(ask, pre, v["add_dip"]):
                pass                              # second lot on a deeper dip
            else:
                continue
            fee = taker_fee(config.CONTRACTS, ask)
            pos = {
                "event": event,
                "ticker": mkt["ticker"],
                "date": rec["date"],
                "espn_id": game["id"],
                "team": fav,
                "opponent": opp,
                "variant": key,
                "lot": lots + 1,
                "bucket": "early",
                "pregame": pre,
                "entry": ask,
                "contracts": config.CONTRACTS,
                "fee": fee,
                "cost": round(ask * config.CONTRACTS + fee, 2),
                "period": game["period"],
                "clock": game["clock"],
                "score": f'{fav} {game["teams"][fav]["score"]}-{game["teams"].get(opp, {}).get("score", 0)} {opp}',
                "opened_at": now.isoformat(timespec="seconds"),
            }
            entered[key] = lots + 1
            state["open"].append(pos)
            entries.append(pos)
    return entries


def settle(state: dict, finals: dict[str, str], now: datetime | None = None) -> list[dict]:
    """finals: espn_id -> winning team code. Moves finished positions to closed."""
    now = now or datetime.now(timezone.utc)
    done, still = [], []
    for p in state["open"]:
        w = finals.get(p["espn_id"])
        if not w:
            still.append(p)
            continue
        won = w == p["team"]
        payout = float(p["contracts"]) if won else 0.0
        p.update({
            "won": won,
            "payout": payout,
            "pnl": round(payout - p["cost"], 2),
            "closed_at": now.isoformat(timespec="seconds"),
        })
        done.append(p)
    state["open"] = still
    state["closed"].extend(done)
    return done


def totals(closed: list[dict], bucket: str) -> dict:
    rows = [p for p in closed if p["bucket"] == bucket]
    n = len(rows)
    wins = sum(1 for p in rows if p["won"])
    pnl = round(sum(p["pnl"] for p in rows), 2)
    staked = round(sum(p["cost"] for p in rows), 2)
    return {"n": n, "wins": wins, "pnl": pnl, "staked": staked,
            "roi": (pnl / staked) if staked else 0.0,
            "avg_entry": (sum(p["entry"] for p in rows) / n) if n else 0.0}


def variant_totals(closed: list[dict], variant: str) -> dict:
    rows = [p for p in closed if p.get("variant", "old") == variant]
    games = {}
    for p in rows:
        games.setdefault(p["event"], p["won"])
    pnl = round(sum(p["pnl"] for p in rows), 2)
    staked = round(sum(p["cost"] for p in rows), 2)
    return {"n": len(rows), "games": len(games), "wins": sum(games.values()), "pnl": pnl,
            "staked": staked, "roi": (pnl / staked) if staked else 0.0,
            "avg_entry": (sum(p["entry"] for p in rows) / len(rows)) if rows else 0.0}


def prune(state: dict, keep_days: int = 3, today: str | None = None) -> None:
    """Drop old per-game scratch records (positions are kept)."""
    if not today:
        return
    from datetime import date, timedelta
    cutoff = (date.fromisoformat(today) - timedelta(days=keep_days)).isoformat()
    state["games"] = {k: v for k, v in state["games"].items() if (v.get("date") or today) >= cutoff}
