# options-watch

Weekly Monday check on option positions, sent to the *updates* Telegram bot.

- Positions: `options_watch/positions.json` (contracts, fill price, targets). Empty list = no message.
- Runs: `.github/workflows/options-weekly.yml`, Mondays ~10:47am ET (or Actions → Run workflow).
- Prices from Yahoo Finance; last week's values in `options_watch/state.json`.
- Secrets: `UPDATES_TELEGRAM_BOT_TOKEN`, `UPDATES_TELEGRAM_CHAT_ID`.

```bash
pip install requests yfinance pytest
python -m options_watch.watch
pytest -q
```
