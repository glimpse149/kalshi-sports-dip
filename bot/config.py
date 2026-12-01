"""All tunable settings in one place. Prices are in dollars (0.84 = 84 cents)."""

# --- Which games count -------------------------------------------------------
FAVORITE_MIN_PREGAME = 0.70   # team must open at 70c or higher to count as "the favorite"

# --- When to buy (Q1 only, since Nov 30 2026) --------------------------------
# Four versions run side by side on the same games, each with its own paper balance.
# All: favorite 70c+ before the start, buy only in the 1st quarter, hold to the end.
VARIANTS = {
    "A": {"label": "A · 15¢ dip", "dip": 0.15},
    "B": {"label": "B · 20¢ dip", "dip": 0.20},
    "C": {"label": "C · 15¢ dip, first half of Q1", "dip": 0.15, "early_q1": True},
    "D": {"label": "D · 15¢ dip + 50 more at 25¢", "dip": 0.15, "add_dip": 0.25},
}
DIP_SIZE = 0.15               # default dip (backtest scripts)
MIN_ENTRY_PRICE = 0.05        # ignore prices under 5c (game basically over / junk quotes)
MAX_SPREAD = 0.06             # skip if bid/ask spread is wider than 6c (stale or thin book)
EARLY_MAX_PERIOD = 2          # old rule (before Nov 30): kept for the backtest scripts

# --- Size and costs (paper) --------------------------------------------------
CONTRACTS = 50                # contracts per paper trade
TAKER_FEE_RATE = 0.07         # Kalshi taker fee: 0.07 x C x P x (1-P), rounded up to the cent
                              # paper fills assume we pay the ask (taker) -> conservative

# --- Loop timing -------------------------------------------------------------
POLL_SECONDS = 30
MAX_RUN_MINUTES = 345         # GitHub Actions jobs die at 6h; stop a bit before that

# --- Data sources (public, no keys needed) ----------------------------------
KALSHI_API = "https://api.elections.kalshi.com/trade-api/v2"
KALSHI_SERIES = "KXNBAGAME"
ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
