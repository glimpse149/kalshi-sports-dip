"""Sends messages to the 'updates' Telegram bot.

Secrets (GitHub repo -> Settings -> Secrets and variables -> Actions):
  UPDATES_TELEGRAM_BOT_TOKEN, UPDATES_TELEGRAM_CHAT_ID
"""
from __future__ import annotations

import os

import requests

from . import config
from .strategy import totals, variant_totals


def send(text: str) -> bool:
    token = (os.getenv("UPDATES_TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (os.getenv("UPDATES_TELEGRAM_CHAT_ID") or "").strip()
    if not (token and chat):
        print("[telegram not configured]\n" + text)
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True},
            timeout=20,
        )
        r.raise_for_status()
        return True
    except Exception as e:  # never let alerts crash the bot
        print(f"[telegram failed] {e}\n{text}")
        return False


def c(x: float) -> str:
    return f"{round(x * 100)}¢"


def money(x: float) -> str:
    return f"{'+' if x > 0 else '−' if x < 0 else ''}${abs(x):.2f}"


def vlabel(key: str) -> str:
    v = config.VARIANTS.get(key)
    return v["label"] if v else "Old rule (Q1–Q2)"


def entry_msg(p: dict | list[dict], sport: dict | None = None) -> str:
    """One alert per game per moment: every version that bought (or added) right now."""
    ps = p if isinstance(p, list) else [p]
    p0 = ps[0]
    sport = sport or {"emoji": "🏀", "name": "NBA"}
    drop = p0["pregame"] - p0["entry"]
    lines = [
        f"{sport['emoji']} {sport['name']} Q1 DIP BUY · paper",
        f"{p0['team']} vs {p0['opponent']} — Q{p0['period']} {p0['clock']}, {p0['score']}",
        f"{p0['team']} was {c(p0['pregame'])} pre-game, now {c(p0['entry'])} (−${drop:.2f}/contract)",
    ]
    for x in ps:
        more = " more" if x.get("lot", 1) > 1 else ""
        lines.append(f"• {vlabel(x.get('variant', 'old'))}: bought {x['contracts']}{more} @ {c(x['entry'])} = ${x['cost']:.2f}")
    lines.append(f"Each lot pays ${p0['contracts']:.2f} if {p0['team']} wins")
    return "\n".join(lines)


def settle_msg(p: dict | list[dict], sport: dict | None = None) -> str:
    """One line per finished game, with the result for each version that traded it."""
    ps = p if isinstance(p, list) else [p]
    p0 = ps[0]
    icon = "✅" if p0["won"] else "❌"
    result = "won" if p0["won"] else "lost"
    by = {}
    for x in ps:
        by[x.get("variant", "old")] = by.get(x.get("variant", "old"), 0) + x["pnl"]
    parts = " · ".join(f"{k if k in config.VARIANTS else 'old'} {money(v)}" for k, v in sorted(by.items()))
    pre = f"{sport['emoji']} " if sport else ""
    return f"{pre}{icon} {p0['team']} {result} vs {p0['opponent']} · {parts}"


def group_by_event(ps: list[dict]) -> list[list[dict]]:
    out: dict[str, list[dict]] = {}
    for x in ps:
        out.setdefault(x["event"], []).append(x)
    return list(out.values())


def variant_line(name: str, t: dict) -> str:
    if not t["n"]:
        return f"• {name}: no trades yet"
    return (f"• {name}: {money(t['pnl'])} on ${t['staked']:.2f} · "
            f"{t['wins']}/{t['games']} games won · avg buy {c(t['avg_entry'])} · ROI {t['roi']*100:+.1f}%")


def summary_section(state: dict, settled_today: list[dict], sport: dict, early_label: str = "") -> list[str]:
    lines = [f"{sport['emoji']} {sport['name']}"]
    if settled_today:
        lines += [settle_msg(g) for g in group_by_event(settled_today)]
    else:
        lines.append("No trades settled.")
    if state["open"]:
        lines.append(f"Still open: {', '.join(sorted({p['team'] for p in state['open']}))}")
    lines.append("All-time (Q1 versions):")
    for key in config.VARIANTS:
        lines.append(variant_line(vlabel(key), variant_totals(state["closed"], key)))
    old = variant_totals(state["closed"], "old")
    if old["n"]:
        lines.append(f"Old rule (Q1–Q2, until Nov 30): {money(old['pnl'])} on {old['n']} trades")
    return lines


def combined_section(states: list[dict]) -> list[str]:
    closed = [p for st in states for p in st["closed"]]
    lines = ["🧮 All sports combined"]
    for key in config.VARIANTS:
        lines.append(variant_line(vlabel(key), variant_totals(closed, key)))
    return lines


def summary_msg(state: dict, settled_today: list[dict], label: str, sections: list[list[str]] | None = None) -> str:
    """sections: pre-built blocks (per sport, then combined)."""
    if sections is None:
        sections = [summary_section(state, settled_today, {"emoji": "🏀", "name": "NBA"})]
    out = [f"📊 Favorite-dip paper bot — {label}"]
    for sec in sections:
        out += [""] + sec
    return "\n".join(out)
