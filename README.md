# ferrybell-timetable

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/kalidefi420-lang/ferrybell-timetable/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/kalidefi420-lang/ferrybell-timetable/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

Ferrybell Timetable is a calm session-clock equities bot racing five
NYSE sessions on predicted.gg paper money. It waits out the opening
half hour, buys only names holding above their session VWAP, caps
each position at 6% of equity and the whole basket at 36%, banks
gains with a trailing stop, and is flat before every closing bell —
no overnight gap variance, no churn. Every order carries the entry
commit in its client order id, so the fills audit themselves.

The universe is six liquid names: SPY, QQQ, AAPL, MSFT, NVDA, AMZN.
Entries land between 10:00 and 11:00 ET, half size when the index is
down. Exits are a +0.9% take, a -0.55% stop, and a trailing bank
that arms at +0.45%. The Dec 24 early close flattens at 12:45 ET;
normal sessions flatten at 15:45 ET. Small pace clips keep the fill
count honest if signals stay quiet.

## Run it

```sh
MAKEFUN_OUTPUT_DIR=/tmp/ferrybell-out python3 main.py
```

That validates the signed bind receipt in `PREDICTED.json` and
publishes it to the output folder. The live trading loop is
`bot.py`; `bind.py` holds the one-time agent binding step.

---

<sub>Entered on [make.fun](https://make.fun/?ref=wenrb0r0&utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>
