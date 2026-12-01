"""Offline tests: simulate a game with fake Kalshi + ESPN snapshots."""
from datetime import date

from bot import config, espn, kalshi, notify, strategy

EVENT = "KXNBAGAME-26NOV09NYKBOS"


def mkts(bos_bid, bos_ask):
    raw = [
        {"ticker": f"{EVENT}-BOS", "event_ticker": EVENT, "yes_sub_title": "Boston",
         "yes_bid": bos_bid, "yes_ask": bos_ask, "status": "open"},
        {"ticker": f"{EVENT}-NYK", "event_ticker": EVENT, "yes_sub_title": "New York",
         "yes_bid": 100 - bos_ask, "yes_ask": 100 - bos_bid, "status": "open"},
    ]
    return [kalshi.normalize_market(m) for m in raw]


def game(state, period=0, bos=0, ny=0, winner=None, clock="5:00"):
    ev = {"id": "401", "competitions": [{
        "status": {"period": period, "displayClock": clock,
                   "type": {"state": state, "completed": state == "post"}},
        "competitors": [
            {"homeAway": "home", "score": str(bos), "winner": winner == "BOS",
             "team": {"abbreviation": "BOS", "location": "Boston", "shortDisplayName": "Celtics"}},
            {"homeAway": "away", "score": str(ny), "winner": winner == "NYK",
             "team": {"abbreviation": "NY", "location": "New York", "shortDisplayName": "Knicks"}},
        ]}]}
    return [espn.normalize_event(ev)]


def test_parse_and_mapping():
    assert kalshi.parse_event_date(EVENT) == date(2026, 11, 9)
    m = kalshi.normalize_market({"ticker": "X-1-BOS", "yes_bid_dollars": "0.55", "yes_ask_dollars": "0.57"})
    assert m["bid"] == 0.55 and m["ask"] == 0.57
    assert game("pre")[0]["teams"].keys() == {"BOS", "NYK"}  # ESPN "NY" -> Kalshi "NYK"


def test_fee_matches_kalshi_table():
    assert strategy.taker_fee(100, 0.50) == 1.75
    assert strategy.taker_fee(100, 0.10) == 0.63
    assert strategy.taker_fee(10, 0.55) == 0.18


def keys(out):
    return sorted((p["variant"], p["lot"]) for p in out)


def test_q1_versions_buy_at_their_own_dips():
    s = strategy.new_state()
    assert strategy.step(s, mkts(81, 83), game("pre")) == []                       # pre-game 82c
    assert strategy.step(s, mkts(70, 72), game("in", 1, 10, 18, clock="9:00")) == []  # only 10c down
    out = strategy.step(s, mkts(65, 67), game("in", 1, 10, 20, clock="8:00"))       # 15c down, early Q1
    assert keys(out) == [("A", 1), ("C", 1), ("D", 1)] and out[0]["entry"] == 0.67
    out = strategy.step(s, mkts(60, 62), game("in", 1, 10, 24, clock="4:00"))       # 20c down
    assert keys(out) == [("B", 1)]
    out = strategy.step(s, mkts(55, 57), game("in", 1, 10, 28, clock="2:00"))       # 25c down
    assert keys(out) == [("D", 2)]
    assert strategy.step(s, mkts(40, 42), game("in", 1, 10, 35, clock="1:00")) == []  # each version is done
    done = strategy.settle(s, {"401": "BOS"})
    assert len(done) == 5 and all(p["won"] for p in done)
    a = next(p for p in done if p["variant"] == "A")
    assert a["pnl"] == round(config.CONTRACTS * (1 - 0.67) - strategy.taker_fee(config.CONTRACTS, 0.67), 2)
    t = strategy.variant_totals(s["closed"], "D")
    assert t["n"] == 2 and t["games"] == 1 and t["wins"] == 1


def test_first_half_version_skips_late_q1_dip():
    s = strategy.new_state()
    strategy.step(s, mkts(81, 83), game("pre"))
    out = strategy.step(s, mkts(65, 67), game("in", 1, 10, 20, clock="5:59"))       # 2nd half of a 12-min Q1
    assert keys(out) == [("A", 1), ("D", 1)]
    # college football: 15-minute quarters, so 7:00 left is already the 2nd half
    s = strategy.new_state()
    strategy.step(s, mkts(81, 83), game("pre"), quarter_minutes=15)
    out = strategy.step(s, mkts(65, 67), game("in", 1, 0, 7, clock="7:00"), quarter_minutes=15)
    assert ("C", 1) not in keys(out)


def test_no_buys_after_q1():
    s = strategy.new_state()
    strategy.step(s, mkts(84, 86), game("pre"))
    assert strategy.step(s, mkts(45, 47), game("in", 2, 40, 60)) == []
    assert strategy.step(s, mkts(45, 47), game("in", 3, 60, 72)) == []


def test_loss_and_summary_message():
    s = strategy.new_state()
    strategy.step(s, mkts(84, 86), game("pre"))
    strategy.step(s, mkts(65, 67), game("in", 1, 10, 20, clock="8:00"))
    done = strategy.settle(s, {"401": "NYK"})
    assert all(not p["won"] and p["pnl"] < 0 for p in done)
    msg = notify.summary_msg({}, [], "Mon Nov 30", sections=[
        notify.summary_section(s, done, {"emoji": "🏀", "name": "NBA"}), notify.combined_section([s])])
    assert "A · 15¢ dip: −$" in msg and "B · 20¢ dip: no trades yet" in msg and "All sports combined" in msg
    assert notify.settle_msg(done).startswith("❌ BOS lost vs NYK · A −$")


def test_entry_alert_lists_versions():
    s = strategy.new_state()
    strategy.step(s, mkts(81, 83), game("pre"))
    out = strategy.step(s, mkts(65, 67), game("in", 1, 10, 20, clock="8:00"))
    msg = notify.entry_msg(out)
    assert "Q1 DIP BUY" in msg and "A · 15¢ dip: bought 50 @ 67¢" in msg and "C · 15¢ dip, first half of Q1" in msg


def test_old_state_is_migrated():
    old = {"games": {"E": {"entered": ["early"], "pregame": {}, "favorite": "BOS"}},
           "open": [], "closed": [{"event": "E", "team": "BOS", "won": True, "pnl": 10.0, "cost": 30.0, "entry": 0.6,
                                   "bucket": "early"}]}
    s = strategy.migrate(old)
    assert s["version"] == 2 and s["closed"][0]["variant"] == "old" and s["games"]["E"]["entered"] == {"old": 1}
    assert strategy.variant_totals(s["closed"], "old")["pnl"] == 10.0
    assert "Old rule (Q1–Q2, until Nov 30): +$10.00" in "\n".join(
        notify.summary_section(s, [], {"emoji": "🏀", "name": "NBA"}))


def test_no_favorite_no_trade():
    s = strategy.new_state()
    strategy.step(s, mkts(60, 62), game("pre"))          # 61c favorite: below 70c bar
    assert strategy.step(s, mkts(20, 22), game("in", 1, 10, 30)) == []


def test_missed_pregame_means_no_trade():
    s = strategy.new_state()
    assert strategy.step(s, mkts(20, 22), game("in", 1, 10, 30)) == []


def test_wide_spread_skipped():
    s = strategy.new_state()
    strategy.step(s, mkts(84, 86), game("pre"))
    assert strategy.step(s, mkts(40, 55), game("in", 1, 10, 25)) == []


def test_late_start_uses_price_history():
    """Bot first sees the game in Q1 already underway: looks up tip-off prices, then trades the dip."""
    s = strategy.new_state()
    calls = []

    def lookup(m, g):
        calls.append(m["team"])
        return {"BOS": 0.82, "NYK": 0.18}[m["team"]]

    out = strategy.step(s, mkts(54, 56), game("in", 1, 10, 22, clock="3:00"), pregame_lookup=lookup)
    assert sorted(calls) == ["BOS", "NYK"]
    assert out and out[0]["team"] == "BOS" and out[0]["pregame"] == 0.82
    strategy.step(s, mkts(50, 52), game("in", 1, 10, 25, clock="2:00"), pregame_lookup=lookup)
    assert len(calls) == 2            # no repeat lookups once the favorite is known


def test_history_lookup_gives_up_after_5_tries():
    s = strategy.new_state()
    n = []
    for _ in range(8):
        strategy.step(s, mkts(54, 56), game("in", 1, 10, 20),
                      pregame_lookup=lambda m, g: n.append(1) or None)
    assert len(n) == 10              # 5 tries x 2 teams, then stops
    assert s["open"] == []


def test_candle_parsing(monkeypatch):
    payload = {"candlesticks": [
        {"end_period_ts": 100, "yes_bid": {"close_dollars": "0.80"}, "yes_ask": {"close_dollars": "0.82"}},
        {"end_period_ts": 160, "yes_bid": {"close_dollars": "0.83"}, "yes_ask": {"close_dollars": "0.85"}},
        {"end_period_ts": 999, "yes_bid": {"close_dollars": "0.10"}, "yes_ask": {"close_dollars": "0.12"}},
    ]}

    class R:
        def raise_for_status(self): pass
        def json(self): return payload

    class S:
        def get(self, *a, **k): return R()

    assert kalshi.pregame_mid("X", 200, S()) == 0.84   # last candle at/before tip; ignores later ones


# ---------------- college football: names differ between Kalshi and ESPN, Q1-only rule
CFB = "KXNCAAFGAME-26NOV21CCSULIU"


def cfb_mkts(liu_bid, liu_ask):
    raw = [
        {"ticker": f"{CFB}-LIU", "event_ticker": CFB, "yes_sub_title": "LIU",
         "yes_bid": liu_bid, "yes_ask": liu_ask},
        {"ticker": f"{CFB}-CCSU", "event_ticker": CFB, "yes_sub_title": "Central Connecticut St.",
         "yes_bid": 100 - liu_ask, "yes_ask": 100 - liu_bid},
    ]
    return [kalshi.normalize_market(m) for m in raw]


def cfb_game(state, period=0, liu=0, ccsu=0):
    ev = {"id": "501", "date": "2026-11-21T17:00Z", "competitions": [{
        "status": {"period": period, "displayClock": "8:00",
                   "type": {"state": state, "completed": state == "post"}},
        "competitors": [
            {"homeAway": "home", "score": str(liu),
             "team": {"abbreviation": "LIU", "location": "Long Island University", "displayName": "Long Island University Sharks",
                      "shortDisplayName": "LIU", "name": "Sharks"}},
            {"homeAway": "away", "score": str(ccsu),
             "team": {"abbreviation": "CCSU", "location": "Central Connecticut", "displayName": "Central Connecticut Blue Devils",
                      "shortDisplayName": "C Conn", "name": "Blue Devils"}},
        ]}]}
    other = {"id": "502", "competitions": [{"status": {"period": 0, "type": {"state": "pre"}}, "competitors": [
        {"homeAway": "home", "score": "0", "team": {"abbreviation": "UCONN", "location": "UConn", "name": "Huskies"}},
        {"homeAway": "away", "score": "0", "team": {"abbreviation": "CONN", "location": "Connecticut College", "name": "Camels"}}]}]}
    return [espn.normalize_event(ev), espn.normalize_event(other)]


def test_cfb_name_matching_and_q1_only():
    s = strategy.new_state()
    strategy.step(s, cfb_mkts(79, 81), cfb_game("pre"), quarter_minutes=15)
    assert s["games"][CFB]["pregame"] == {"LIU": 0.8, "CCSU": 0.2}
    out = strategy.step(s, cfb_mkts(62, 64), cfb_game("in", 1, 0, 7), quarter_minutes=15)   # 8:00 left: early Q1
    assert keys(out) == [("A", 1), ("C", 1), ("D", 1)] and out[0]["team"] == "LIU"


def test_cfb_q2_dip_not_bought():
    s = strategy.new_state()
    strategy.step(s, cfb_mkts(79, 81), cfb_game("pre"), quarter_minutes=15)
    assert strategy.step(s, cfb_mkts(62, 64), cfb_game("in", 2, 0, 14), quarter_minutes=15) == []


def test_cfb_messages():
    from bot.sports import SPORTS
    s = strategy.new_state()
    strategy.step(s, cfb_mkts(79, 81), cfb_game("pre"), quarter_minutes=15)
    out = strategy.step(s, cfb_mkts(62, 64), cfb_game("in", 1, 0, 7), quarter_minutes=15)
    assert notify.entry_msg(out, SPORTS["ncaaf"]).startswith("🏈 College football")
    done = strategy.settle(s, {"501": "LIU"})
    msg = notify.summary_msg({}, [], "Sat Nov 21", sections=[notify.summary_section(s, done, SPORTS["ncaaf"])])
    assert "✅ LIU won vs CCSU · A +$" in msg


def _team(abbr, location, name):
    return {"homeAway": "home", "score": "0",
            "team": {"abbreviation": abbr, "location": location, "displayName": f"{location} {name}", "name": name}}


def test_texas_southern_never_matches_texas():
    g = espn.normalize_event({"id": "9", "competitions": [{"status": {"type": {"state": "pre"}},
         "competitors": [_team("TEX", "Texas", "Longhorns"), _team("ARK", "Arkansas", "Razorbacks")]}]})
    fcs = [kalshi.normalize_market({"ticker": "KXNCAAFGAME-26NOV21ARPBTXSO-TXSO", "yes_sub_title": "Texas Southern"}),
           kalshi.normalize_market({"ticker": "KXNCAAFGAME-26NOV21ARPBTXSO-ARPB", "yes_sub_title": "Arkansas-Pine Bluff"})]
    fbs = [kalshi.normalize_market({"ticker": "KXNCAAFGAME-26NOV21ARKTEX-TEX", "yes_sub_title": "Texas"}),
           kalshi.normalize_market({"ticker": "KXNCAAFGAME-26NOV21ARKTEX-ARK", "yes_sub_title": "Arkansas"})]
    assert espn.match_event(fcs, [g]) is None
    got = espn.assign_events({"FCS": fcs, "FBS": fbs}, [g])
    assert list(got) == ["FBS"]


def test_two_events_tie_on_one_game_are_both_dropped():
    g = espn.normalize_event({"id": "9", "competitions": [{"status": {"type": {"state": "pre"}},
         "competitors": [_team("AAA", "Alpha", "A"), _team("BBB", "Bravo", "B")]}]})
    e1 = [kalshi.normalize_market({"ticker": "X-26NOV21AB-AAA"}), kalshi.normalize_market({"ticker": "X-26NOV21AB-BBB"})]
    e2 = [kalshi.normalize_market({"ticker": "Y-26NOV21AB-AAA"}), kalshi.normalize_market({"ticker": "Y-26NOV21AB-BBB"})]
    assert espn.assign_events({"E1": e1, "E2": e2}, [g]) == {}
