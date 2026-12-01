"""Commit and push the bot's state without losing anything when two runs overlap.

  python -m bot.save "commit message"

Plain `git pull --rebase` fails when two runs (e.g. a live run and a settle run) both
changed state/*.json. Instead: remember our files, reset to the latest remote, merge our
changes into theirs (positions by key, trade rows by content), commit, push. Retries.
"""
from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
import time
from pathlib import Path

from . import strategy

ROOT = Path(__file__).resolve().parent.parent


def sh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=ROOT, check=check, capture_output=True, text=True)


def pos_key(p: dict) -> str:
    return f'{p.get("event")}|{p.get("variant", "old")}|{p.get("lot", 1)}|{p.get("opened_at")}'


def merge_state(ours: dict, theirs: dict) -> dict:
    ours, theirs = strategy.migrate(ours), strategy.migrate(theirs)
    closed = {pos_key(p): p for p in theirs.get("closed", [])}
    for p in ours.get("closed", []):
        closed.setdefault(pos_key(p), p)
    open_ = {}
    for p in theirs.get("open", []) + ours.get("open", []):
        k = pos_key(p)
        if k not in closed:
            open_.setdefault(k, p)
    games = dict(theirs.get("games", {}))
    games.update(ours.get("games", {}))          # our run has the freshest per-game data
    out = {**theirs, **{k: v for k, v in ours.items() if k not in ("open", "closed", "games")}}
    out.update(games=games, open=list(open_.values()), closed=list(closed.values()))
    return out


def merge_csv(ours: str, theirs: str) -> str:
    def rows(text: str) -> tuple[list[str], list[list[str]]]:
        r = list(csv.reader(io.StringIO(text)))
        return (r[0], r[1:]) if r else ([], [])
    h1, r1 = rows(theirs)
    h2, r2 = rows(ours)
    header = h1 or h2
    seen = {tuple(x) for x in r1}
    merged = r1 + [x for x in r2 if tuple(x) not in seen]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(merged)
    return buf.getvalue()


def merge_file(path: Path, ours: str, theirs: str) -> str:
    if path.suffix == ".csv":
        return merge_csv(ours, theirs)
    a, b = json.loads(ours), json.loads(theirs)
    if "open" in a or "open" in b:
        return json.dumps(merge_state(a, b), indent=1, default=str)
    return json.dumps({**b, **a})


def tracked_files() -> dict[Path, str]:
    files = list((ROOT / "state").glob("*.json")) + list((ROOT / "data").glob("*.csv"))
    return {p.relative_to(ROOT): p.read_text() for p in files}


def main(message: str) -> int:
    mine = tracked_files()
    for attempt in range(6):
        sh("git", "fetch", "-q", "origin", "main")
        sh("git", "reset", "-q", "--hard", "origin/main")
        for rel, ours in mine.items():
            path = ROOT / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.read_text() != ours:
                path.write_text(merge_file(path, ours, path.read_text()))
            elif not path.exists():
                path.write_text(ours)
        sh("git", "add", "state", "data")
        if sh("git", "diff", "--cached", "--quiet", check=False).returncode == 0:
            print("nothing to save")
            return 0
        sh("git", "commit", "-q", "-m", message)
        if sh("git", "push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            print(f"saved ({'first try' if attempt == 0 else f'after {attempt} retries'})")
            return 0
        time.sleep(5 + 5 * attempt)
    print("could not push state after 6 tries")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "save state"))
