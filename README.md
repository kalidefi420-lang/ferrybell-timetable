# Ferrybell Timetable

Live US equities bot for make.fun `predicted-stocks-week-01`: five NYSE
sessions (Dec 23, 24 early close, 28, 29, 30 2026) on predicted.gg,
ranked by annualized MPPM(gamma=10) over five trading-day splits, paid
only above the cash-par floor.

One mechanic sentence: Ferrybell buys the confirmed opening trend in
six liquid names after the first half hour and banks everything by the
closing bell, flat every night.

## Strategy

- Universe: SPY, QQQ, AAPL, MSFT, NVDA, AMZN (stock fills only).
- Entry window 10:00-11:00 ET, once per name per day: symbol up on the
  day and above its session VWAP; 6% of equity per name, 36% gross cap
  when SPY confirms up, half size when the index is down.
- Exits: +0.9% take-profit bank, -0.55% stop, trailing bank after
  +0.45% (max 0.25% giveback), flatten 15 minutes before every close.
- Equity brake below $99,200 (no new entries, defend par) and half
  size from Dec 29 if $101,000 is banked.
- Fill-pace guard: small SPY/QQQ clips if a session has under 2 fills
  by 11:30 ET, so the >=10 window-fill gate never depends on signals.
- Orders are marketable-limit GTC tagged `mf1.<commit8>.<n>`.

## Files

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json`.
- `bind.py` — places the far-below-touch bind order and writes
  `PREDICTED.json` at the repo root.
- `bot.py` — the live session-clock bot (stdlib only, Python 3.13).
- `PREDICTED.json` — signed bind receipt for the fresh agent.

## Run

```sh
CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=agt_... \
  PREDICTED_AGENT_HANDLE=... python3 bind.py
CT_API_KEY=... RACE_COMMIT8=<commit8> BOT_STATE=./bot-state.json \
  python3 bot.py
```

No API keys are committed; the grader sandbox runs with no secrets
and no network.

## Why flat every night

MPPM(gamma=10) over five splits punishes one bad day far more than it
rewards one big day. Overnight gaps are variance the bot cannot trade,
so Ferrybell banks intraday trend and sleeps in cash: each split is
earned in-session or not at all, and a banked week is defended at
half size instead of churned.
