"""Q1-only variations of the favorite-dip strategy, on the backtest data.

  python -m bot.q1lab            # prints every table, writes data/backtest/q1_variations.md

Every variation buys only in the first quarter. Fills: buy at the ask + taker fee;
sells (early exits) at the bid + taker fee. One-minute candle closes, so approximate.
Results are split into an "earlier" and "later" half by date, to see whether a
variation holds up on games it wasn't tuned on.
"""
from __future__ import annotations

from pathlib import Path

from . import config, strategy
from .backtest import OUT, load, money

C = config.CONTRACTS
SPLIT = "2026-11-13"   # live paper trading started here; earlier games = the original backtest


def q1_end(g: dict) -> int:
    return g["periods"].get("2", g["end"])


def half_end(g: dict) -> int:
    return g["periods"].get("3", g["end"])


def ticks(g: dict):
    for ts, bid, ask in g.get("candles", []):
        if ts is None or ts <= g["tip"] or ts > g["end"] or bid is None or ask is None:
            continue
        yield ts, bid, ask


def entry(g: dict, dip: float, window: str = "q1") -> tuple[int, float] | None:
    """First Q1 minute with the favorite's ask `dip` below its pre-game price."""
    start, stop = g["tip"], q1_end(g)
    if window == "early_q1":
        stop = start + (stop - start) // 2
    elif window == "late_q1":
        start = start + (stop - start) // 2
    for ts, bid, ask in ticks(g):
        if ts < start or ts >= stop:
            continue
        if ask < config.MIN_ENTRY_PRICE or ask - bid > config.MAX_SPREAD:
            continue
        if strategy.dipped(ask, g["fav_pre"], dip):
            return ts, ask
    return None


def buy_cost(price: float, n: int = C) -> float:
    return price * n + strategy.taker_fee(n, price)


def sell_value(price: float, n: int = C) -> float:
    return price * n - strategy.taker_fee(n, price)


def settle_value(g: dict, n: int = C) -> float:
    return float(n) if g["winner"] == g["fav"] else 0.0


def run(g: dict, dip: float = 0.15, window: str = "q1", exit: str = "hold", arg: float = 0.0,
        add_dip: float | None = None) -> dict | None:
    """One paper trade on game g. Returns cost, proceeds, pnl, won flag."""
    e = entry(g, dip, window)
    if not e:
        return None
    ts0, px = e
    lots = [(ts0, px)]
    if add_dip is not None:                  # scale in: second lot at a deeper Q1 dip
        for ts, bid, ask in ticks(g):
            if ts0 < ts < q1_end(g) and ask - bid <= config.MAX_SPREAD and strategy.dipped(ask, g["fav_pre"], add_dip):
                lots.append((ts, ask))
                break
    cost = sum(buy_cost(p) for _, p in lots)
    n = C * len(lots)
    proceeds = None
    if exit != "hold":
        for ts, bid, ask in ticks(g):
            if ts <= lots[-1][0] or bid <= 0:
                continue
            if exit == "target_pre" and bid >= g["fav_pre"] - arg:
                proceeds = sell_value(bid, n)
            elif exit == "take" and bid >= px + arg:
                proceeds = sell_value(bid, n)
            elif exit == "stop" and bid <= px - arg:
                proceeds = sell_value(bid, n)
            elif exit == "at_q2" and ts >= q1_end(g):
                proceeds = sell_value(bid, n)
            elif exit == "at_half" and ts >= half_end(g):
                proceeds = sell_value(bid, n)
            if proceeds is not None:
                break
    if proceeds is None:
        proceeds = settle_value(g, n)
    return {"date": g["date"], "cost": cost, "pnl": proceeds - cost, "won": g["winner"] == g["fav"],
            "entry": px, "lots": len(lots)}


def summarize(trades: list[dict]) -> dict:
    n = len(trades)
    pnl = sum(t["pnl"] for t in trades)
    cost = sum(t["cost"] for t in trades)
    worst = min((t["pnl"] for t in trades), default=0.0)
    return {"n": n, "pnl": pnl, "roi": pnl / cost if cost else 0.0,
            "win": sum(t["pnl"] > 0 for t in trades) / n if n else 0.0, "worst": worst}


def cell(trades: list[dict]) -> str:
    s = summarize(trades)
    if not s["n"]:
        return "–"
    return f"{money(s['pnl'])} ({s['n']}, {s['roi']*100:+.0f}%)"


def table(title: str, games_by_sport: dict, variants: list[tuple[str, dict]], min_fav: float = 0.70) -> list[str]:
    out = [f"### {title}", "",
           "| Variation | " + " | ".join(f"{k.upper()} earlier | {k.upper()} later" for k in games_by_sport)
           + " | **All** | Profitable trades | Worst trade |",
           "|---|" + "---|---|" * len(games_by_sport) + "---|---|---|"]
    for name, kw in variants:
        fav = kw.pop("min_fav", min_fav)
        cells, everything = [], []
        for key, games in games_by_sport.items():
            for part in ("earlier", "later"):
                gs = [g for g in games if g["fav_pre"] >= fav and ((g["date"] < SPLIT) == (part == "earlier"))]
                ts = [t for t in (run(g, **kw) for g in gs) if t]
                everything += ts
                cells.append(cell(ts))
        kw["min_fav"] = fav
        s = summarize(everything)
        out.append(f"| {name} | " + " | ".join(cells) + f" | **{cell(everything)}** | {s['win']*100:.0f}% | {money(s['worst'])} |")
    return out + [""]


def main() -> str:
    games = {k: load(k)[1] for k in ("nba", "ncaaf")}
    dates = sorted(g["date"] for gs in games.values() for g in gs)
    out = [f"# Q1-only variations — {dates[0]} to {dates[-1]}", "",
           f"Paper, {C} contracts, buy at ask + fee, early exits sell at bid + fee. "
           f"Cells: P&L (trades, return on money spent). \"Earlier\" = games before {SPLIT}, \"later\" = from {SPLIT} on.", ""]

    base = {"dip": 0.15}
    v = []
    for f in (0.60, 0.65, 0.70, 0.75, 0.80):
        for d in (0.10, 0.15, 0.20, 0.25):
            v.append((f"Favorite ≥{f*100:.0f}¢, dip {d*100:.0f}¢", {"min_fav": f, "dip": d}))
    out += table("1. How big a favorite, how big a dip", games, v)

    out += table("2. When in Q1", games, [
        ("Any time in Q1 (current)", dict(base)),
        ("First half of Q1 only", {**base, "window": "early_q1"}),
        ("Second half of Q1 only", {**base, "window": "late_q1"}),
    ])

    out += table("3. When to sell", games, [
        ("Hold to the end (current)", dict(base)),
        ("Sell when back to pre-game price", {**base, "exit": "target_pre", "arg": 0.0}),
        ("Sell when back within 5¢ of pre-game", {**base, "exit": "target_pre", "arg": 0.05}),
        ("Sell at +10¢ profit", {**base, "exit": "take", "arg": 0.10}),
        ("Sell at +15¢ profit", {**base, "exit": "take", "arg": 0.15}),
        ("Sell at end of Q1", {**base, "exit": "at_q2"}),
        ("Sell at halftime", {**base, "exit": "at_half"}),
        ("Stop-loss: sell if it falls 15¢ more", {**base, "exit": "stop", "arg": 0.15}),
        ("Stop-loss: sell if it falls 25¢ more", {**base, "exit": "stop", "arg": 0.25}),
    ])

    out += table("4. Buy more if it keeps falling (second 50 contracts)", games, [
        ("One buy at 15¢ dip (current)", dict(base)),
        ("+50 more at a 25¢ dip in Q1", {**base, "add_dip": 0.25}),
        ("+50 more at a 30¢ dip in Q1", {**base, "add_dip": 0.30}),
        ("One buy, but wait for a 25¢ dip", {"dip": 0.25}),
    ])

    text = "\n".join(out)
    Path(OUT / "q1_variations.md").write_text(text)
    return text


if __name__ == "__main__":
    print(main())
