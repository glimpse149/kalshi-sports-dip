"""Two runs change the state at the same time: the second save must merge, not fail."""
import json
import subprocess

from bot import save


def git(cwd, *a):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)


def pos(event, opened, **kw):
    return {"event": event, "variant": "A", "lot": 1, "opened_at": opened, "team": "BOS", **kw}


def test_concurrent_live_and_settle_runs_merge(tmp_path, monkeypatch):
    remote, live, settle = tmp_path / "remote.git", tmp_path / "live", tmp_path / "settle"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "clone", "-q", str(remote), str(live))
    for d in (live,):
        git(d, "config", "user.email", "t@t"); git(d, "config", "user.name", "t")
    (live / "state").mkdir(); (live / "data").mkdir()
    base = {"version": 2, "games": {}, "open": [pos("E1", "t1")], "closed": []}
    (live / "state" / "state.json").write_text(json.dumps(base))
    (live / "data" / "trades_nba_q1.csv").write_text("variant,team\n")
    git(live, "add", "."); git(live, "commit", "-q", "-m", "base"); git(live, "push", "-q", "origin", "HEAD:main")
    git(tmp_path, "clone", "-q", str(remote), str(settle))
    git(settle, "config", "user.email", "t@t"); git(settle, "config", "user.name", "t")

    # settle run: closes E1 and pushes first
    st = json.loads((settle / "state" / "state.json").read_text())
    st["closed"] = [{**st["open"][0], "won": True, "pnl": 20.0}]; st["open"] = []
    (settle / "state" / "state.json").write_text(json.dumps(st))
    (settle / "data" / "trades_nba_q1.csv").write_text("variant,team\nA,BOS-E1\n")
    git(settle, "commit", "-qam", "settle"); git(settle, "push", "-q", "origin", "HEAD:main")

    # live run (started earlier): still has E1 open, adds E2, then saves
    lv = json.loads((live / "state" / "state.json").read_text())
    lv["open"].append(pos("E2", "t2"))
    lv["games"] = {"E2": {"entered": {"A": 1}}}
    (live / "state" / "state.json").write_text(json.dumps(lv))
    (live / "data" / "trades_nba_q1.csv").write_text("variant,team\nA,BOS-OTHER\n")
    monkeypatch.setattr(save, "ROOT", live)
    assert save.main("live run") == 0

    git(settle, "pull", "-q", "origin", "main")
    final = json.loads((settle / "state" / "state.json").read_text())
    assert [p["event"] for p in final["open"]] == ["E2"]          # E1 stays closed, E2 kept
    assert [p["event"] for p in final["closed"]] == ["E1"] and final["games"]["E2"]
    assert (settle / "data" / "trades_nba_q1.csv").read_text() == "variant,team\nA,BOS-E1\nA,BOS-OTHER\n"


def test_old_format_merges_with_new_format():
    old = {"games": {}, "open": [{"event": "E", "opened_at": "t", "team": "OKC"}], "closed": []}
    new = {"version": 2, "games": {}, "open": [], "closed": []}
    m = save.merge_state(old, new)
    assert m["version"] == 2 and m["open"][0]["variant"] == "old"
