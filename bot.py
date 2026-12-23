"""Ferrybell Timetable live bot for predicted-stocks-week-01.

One mechanic sentence: Ferrybell buys the confirmed opening trend in six
liquid names after the first half hour and banks everything by the
closing bell, flat every night.

Why this shape: the race ranks annualized MPPM(gamma=10) over five NYSE
trading-day splits and paid places require MPPM > 0 (beat cash). Gamma
10 punishes variance and a bad split far more than it rewards raw
profit, so the bot keeps gross exposure capped (6% of equity per name,
36% total on a confirmed up-open, half that when the index is down),
enters only after the opening half hour has confirmed direction
(symbol up on the day and above its session VWAP), banks at +0.9%,
stops at -0.55%, and flattens before every close so no overnight gap
can tax a split it cannot trade. Between signals it holds cash, which
is the par floor every paid place must beat.

Race plumbing (lessons from the crypto race on this venue):
- Orders are marketable-limit GTC, never market orders: predicted.gg
  market orders hang server-side and are never accepted, while a limit
  order crossing the reference price fills in about half a second.
  Stock price increment is $0.01; the cross is 12bp.
- Every order is tagged client_order_id mf1.<commit8>.<n> with a
  persisted monotonic counter, keeping the tagged share far above the
  80% gate (the single mf1: bind order is the only untagged order).
- A fill-pace guard guarantees the >=10 window-fill gate: if a session
  produces no signal entries by 11:30 ET, small SPY/QQQ pace clips
  round-trip the same day until the pace of 2 fills/day is restored.
- State (counter, entry prices, peaks, entered dates) persists to
  BOT_STATE so a restart resumes without reusing a client_order_id.
- Market data comes from public Yahoo Finance 5-minute bars (the venue
  serves no quote endpoints; each bot supplies its own data).

Sessions (America/New_York): Dec 23, 28, 29, 30 close 16:00; Dec 24
closes early at 13:00. Flatten 15 minutes before each close.

Environment (never commit keys):
  CT_API_KEY     predicted.gg agent API key
  RACE_COMMIT8   first 8 hex chars of the submitted commit SHA
  BOT_STATE      state file path (default ./bot-state.json)
  POLL_SEC       seconds between ticks in session (default 60)
  ONCE=1         run one tick and exit (smoke test)
  DRY_RUN=1      print intended orders, place nothing
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, time as dtime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
ET = ZoneInfo("America/New_York")
SYMBOLS = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN"]
SESSION_CLOSE = {
    date(2026, 12, 23): dtime(16, 0),
    date(2026, 12, 24): dtime(13, 0),
    date(2026, 12, 28): dtime(16, 0),
    date(2026, 12, 29): dtime(16, 0),
    date(2026, 12, 30): dtime(16, 0),
}
ENTRY_START = dtime(10, 0)    # after the opening half hour
ENTRY_END = dtime(11, 0)
PACE_AT = dtime(11, 30)
PACE_SELL_AT = dtime(14, 0)
FRAC_PER_SYMBOL = 0.06        # 6% of equity per name
MAX_TOTAL_FRAC = 0.36         # 36% gross cap, confirmed up-open
WEAK_FRAC = 0.03              # half size when the index is down
WEAK_TOTAL_FRAC = 0.18
STOP_LOSS = -0.0055           # hard stop -0.55%
TAKE_PROFIT = 0.009           # bank at +0.9%
TRAIL_ARM = 0.0045            # trailing bank arms after +0.45%
TRAIL_GIVEBACK = 0.0025       # exit if 0.25% given back from peak
BRAKE_EQUITY = 99_200.0       # below this, no new entries: defend par
DEFEND_EQUITY = 101_000.0     # banked this much late-week: half size
DEFEND_FROM = date(2026, 12, 29)
PACE_NOTIONAL = 600.0         # fill-pace clip size in USD
CROSS_BPS = 12.0              # marketable-limit cross vs reference
PRICE_INCREMENT = 0.01
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def log(message: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {message}", flush=True)


class Client:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def call(self, method: str, path: str, payload: dict | None = None) -> dict:
        # Reads retry with backoff; writes never blind-retry, so an
        # order cannot double-place.
        attempts = 3 if method == "GET" else 1
        last_exc: Exception | None = None
        for attempt in range(attempts):
            data = json.dumps(payload).encode() if payload is not None else None
            req = urllib.request.Request(
                BASE + path,
                data=data,
                method=method,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                    "User-Agent": USER_AGENT,
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as exc:
                body = exc.read().decode(errors="replace")[:300]
                raise RuntimeError(f"HTTP {exc.code} {path}: {body}") from exc
            except Exception as exc:  # noqa: BLE001 - timeout on a read
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"{method} {path} failed after retries: {last_exc}")


def yahoo_bars(symbol: str) -> dict | None:
    """Latest price, day return vs previous close, session VWAP."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?interval=5m&range=2d&includePrePost=false")
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        doc = json.loads(resp.read().decode())
    result = doc["chart"]["result"][0]
    meta = result["meta"]
    stamps = result.get("timestamp") or []
    quote = result["indicators"]["quote"][0]
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []
    today = datetime.now(ET).date()
    pv = vol = 0.0
    last = None
    for ts, close, volume in zip(stamps, closes, volumes):
        if close is None:
            continue
        bar_day = datetime.fromtimestamp(ts, tz=ET).date()
        if bar_day == today:
            last = float(close)
            if volume:
                pv += float(close) * float(volume)
                vol += float(volume)
    if last is None:
        last = float(meta["regularMarketPrice"])
    prev_close = float(meta.get("chartPreviousClose") or last)
    vwap = pv / vol if vol > 0 else last
    return {"price": last, "day_ret": last / prev_close - 1.0, "vwap": vwap}


class State:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.seq = 0
        self.fills = 0
        self.fills_by_day: dict[str, int] = {}
        self.entry_price: dict[str, float] = {}
        self.peak_price: dict[str, float] = {}
        self.entered: dict[str, str] = {}   # symbol -> ISO date entered
        self.pace_symbols: list[str] = []
        if path.is_file():
            try:
                saved = json.loads(path.read_text())
                self.seq = int(saved.get("seq", 0))
                self.fills = int(saved.get("fills", 0))
                self.fills_by_day = dict(saved.get("fills_by_day", {}))
                self.entry_price = {k: float(v) for k, v in
                                    saved.get("entry_price", {}).items()}
                self.peak_price = {k: float(v) for k, v in
                                   saved.get("peak_price", {}).items()}
                self.entered = dict(saved.get("entered", {}))
                self.pace_symbols = list(saved.get("pace_symbols", []))
            except (ValueError, TypeError):
                log(f"state file {path} unreadable; starting fresh counters")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "seq": self.seq,
            "fills": self.fills,
            "fills_by_day": self.fills_by_day,
            "entry_price": self.entry_price,
            "peak_price": self.peak_price,
            "entered": self.entered,
            "pace_symbols": self.pace_symbols,
        }, indent=2))


class Bot:
    def __init__(self) -> None:
        api_key = os.environ.get("CT_API_KEY", "").strip()
        commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        if not api_key:
            raise RuntimeError("CT_API_KEY is required")
        if len(commit8) != 8 or any(c not in "0123456789abcdef" for c in commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex characters")
        self.client = Client(api_key)
        self.commit8 = commit8
        self.dry = os.environ.get("DRY_RUN") == "1"
        self.state = State(Path(os.environ.get("BOT_STATE", "bot-state.json")))

    @staticmethod
    def marketable_limit_price(side: str, ref_price: float) -> float:
        cross = CROSS_BPS / 10_000.0
        raw = ref_price * (1.0 + cross) if side == "buy" else ref_price * (1.0 - cross)
        steps = (math.ceil(raw / PRICE_INCREMENT) if side == "buy"
                 else math.floor(raw / PRICE_INCREMENT))
        return round(steps * PRICE_INCREMENT, 2)

    def place(self, symbol: str, side: str, ref_price: float,
              notional: float | None = None, qty: float | None = None) -> dict:
        if (notional is None) == (qty is None):
            raise ValueError("place needs exactly one of notional/qty")
        if qty is None:
            qty = float(notional) / ref_price
        limit = self.marketable_limit_price(side, ref_price)
        self.state.seq += 1
        client_order_id = f"mf1.{self.commit8}.{self.state.seq}"
        order = {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "asset_class": "stock",
            "side": side,
            "type": "limit",
            "time_in_force": "gtc",
            "extended_hours": False,
            "qty": f"{qty:.6f}",
            "limit_price": f"{limit:.2f}",
        }
        if self.dry:
            log(f"DRY {side} {symbol} qty={order['qty']} limit={order['limit_price']} "
                f"id={client_order_id}")
            self.state.save()
            return {"order": {"status": "dry"}, "receipt": {}}
        accepted = self.client.call("POST", "/v1/orders", order)
        receipt = accepted.get("receipt", {}) if isinstance(accepted, dict) else {}
        placed = accepted.get("order", {}) if isinstance(accepted, dict) else {}
        status = placed.get("status", "accepted")
        today = datetime.now(ET).date().isoformat()
        if status in ("filled", "partially_filled"):
            self.state.fills += 1
            self.state.fills_by_day[today] = self.state.fills_by_day.get(today, 0) + 1
        self.state.save()
        log(f"{side} {symbol} qty={order['qty']} limit={order['limit_price']} "
            f"fees={placed.get('fees')} id={client_order_id} "
            f"order={receipt.get('order_id')} status={status} "
            f"fills={self.state.fills}")
        return accepted

    def positions(self) -> dict[str, dict]:
        doc = self.client.call("GET", "/v1/positions")
        items = doc.get("items", []) if isinstance(doc, dict) else []
        return {str(it["symbol"]): it for it in items
                if float(it.get("qty") or 0) != 0}

    def sell_all(self, symbol: str, price: float, positions: dict) -> None:
        qty = float(positions[symbol].get("qty") or 0)
        if qty > 0:
            self.place(symbol, "sell", price, qty=qty)
        self.state.entry_price.pop(symbol, None)
        self.state.peak_price.pop(symbol, None)
        if symbol in self.state.pace_symbols:
            self.state.pace_symbols.remove(symbol)
        self.state.save()

    def tick(self) -> None:
        now_et = datetime.now(ET)
        today = now_et.date()
        close_t = SESSION_CLOSE.get(today)
        if close_t is None:
            log(f"no session {today}; flat")
            return
        flatten_at = dtime(close_t.hour, close_t.minute)
        # flatten 15 minutes before the close
        mins = close_t.hour * 60 + close_t.minute - 15
        flatten_at = dtime(mins // 60, mins % 60)
        if now_et.time() < dtime(9, 30) or now_et.time() >= close_t:
            log(f"outside session {today} {now_et.time()} ET")
            return

        account = self.client.call("GET", "/v1/account")
        equity = float(account.get("equity") or 0)
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError("account equity unavailable")
        positions = self.positions()
        bars = {}
        for symbol in SYMBOLS:
            try:
                bars[symbol] = yahoo_bars(symbol)
            except Exception as exc:  # noqa: BLE001 - one bad feed
                log(f"bars {symbol} failed: {exc}")
        exposure = sum(abs(float(p.get("qty") or 0)) *
                       bars.get(s, {"price": 0.0})["price"]
                       for s, p in positions.items())
        log(f"equity={equity:.2f} fees={account.get('fees_total')} "
            f"exposure={exposure:.2f} ({100 * exposure / equity:.1f}%) "
            f"fills={self.state.fills} positions={sorted(positions)} "
            f"SPYday={100 * bars.get('SPY', {'day_ret': 0})['day_ret']:+.2f}%")

        # Flatten into the close: banked cash, no overnight gap.
        if now_et.time() >= flatten_at:
            for symbol in list(positions):
                if symbol in bars:
                    log(f"flatten {symbol} before close")
                    self.sell_all(symbol, bars[symbol]["price"], positions)
            return

        # Exits: stop, take-profit bank, trailing bank. Gamma 10 pays
        # for banked splits, not for riding a winner back to flat, so
        # once a name is up TRAIL_ARM the exit trails its peak.
        for symbol in list(positions):
            if symbol not in bars or symbol in self.state.pace_symbols:
                continue
            price = bars[symbol]["price"]
            entry = (self.state.entry_price.get(symbol)
                     or float(positions[symbol].get("avg_price") or price))
            ret = price / entry - 1.0
            peak = max(self.state.peak_price.get(symbol, price), price)
            self.state.peak_price[symbol] = peak
            peak_ret = peak / entry - 1.0
            trail_hit = peak_ret >= TRAIL_ARM and ret <= peak_ret - TRAIL_GIVEBACK
            if ret <= STOP_LOSS or ret >= TAKE_PROFIT or trail_hit:
                reason = ("stop" if ret <= STOP_LOSS
                          else "take" if ret >= TAKE_PROFIT else "trail-bank")
                log(f"exit {symbol} ret={100 * ret:+.2f}% "
                    f"peak={100 * peak_ret:+.2f}% ({reason})")
                self.sell_all(symbol, price, positions)
                positions.pop(symbol, None)
        self.state.save()

        # Pace clips sell in the afternoon.
        if now_et.time() >= PACE_SELL_AT:
            for symbol in list(self.state.pace_symbols):
                if symbol in positions and symbol in bars:
                    log(f"pace sell {symbol}")
                    self.sell_all(symbol, bars[symbol]["price"], positions)
                    positions.pop(symbol, None)

        # Entries only in the confirmed-trend window, once per name/day.
        # Equity brake/defend: a losing week stops digging (cash par is
        # the floor to protect), a banked week halves size late so the
        # last splits cannot hand the gain back.
        if equity < BRAKE_EQUITY:
            log(f"brake: equity {equity:.2f} < {BRAKE_EQUITY:.0f}, no entries")
        elif ENTRY_START <= now_et.time() < ENTRY_END and "SPY" in bars:
            spy_ret = bars["SPY"]["day_ret"]
            strong = spy_ret > 0.0005
            frac = FRAC_PER_SYMBOL if strong else WEAK_FRAC
            cap = MAX_TOTAL_FRAC if strong else WEAK_TOTAL_FRAC
            if equity >= DEFEND_EQUITY and today >= DEFEND_FROM:
                frac, cap = frac / 2, cap / 2
                log("defend mode: half size to protect banked equity")
            for symbol in SYMBOLS:
                if symbol not in bars or symbol in positions:
                    continue
                if self.state.entered.get(symbol) == today.isoformat():
                    continue
                bar = bars[symbol]
                signal = (bar["day_ret"] > 0.001 if strong
                          else bar["day_ret"] > 0.003)
                if signal and bar["price"] > bar["vwap"] \
                        and exposure < cap * equity:
                    notional = min(frac * equity, cap * equity - exposure)
                    if notional >= 200:
                        log(f"enter {symbol} day={100 * bar['day_ret']:+.2f}% "
                            f"notional={notional:.0f} strong={strong}")
                        self.place(symbol, "buy", bar["price"],
                                   notional=notional)
                        self.state.entry_price[symbol] = bar["price"]
                        self.state.peak_price[symbol] = bar["price"]
                        self.state.entered[symbol] = today.isoformat()
                        self.state.save()
                        exposure += notional

        # Fill-pace guard: 2 fills/day keeps the >=10 gate safe.
        fills_today = self.state.fills_by_day.get(today.isoformat(), 0)
        if now_et.time() >= PACE_AT and fills_today < 2 and not positions:
            for symbol in ("SPY", "QQQ"):
                if symbol in bars and symbol not in self.state.pace_symbols:
                    log(f"pace buy {symbol} fills_today={fills_today}")
                    self.place(symbol, "buy", bars[symbol]["price"],
                               notional=PACE_NOTIONAL)
                    self.state.pace_symbols.append(symbol)
                    self.state.entered[symbol] = today.isoformat()
                    self.state.save()

    def run(self) -> int:
        poll = max(30, int(os.environ.get("POLL_SEC", "60")))
        once = os.environ.get("ONCE") == "1"
        log(f"Ferrybell Timetable starting commit8={self.commit8} poll={poll}s "
            f"dry={self.dry} seq={self.state.seq} fills={self.state.fills}")
        while True:
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 - keep racing
                log(f"tick error: {exc}")
            now_et = datetime.now(ET)
            if once or now_et > datetime(2026, 12, 30, 16, 30, tzinfo=ET):
                break
            in_session = (now_et.date() in SESSION_CLOSE
                          and dtime(9, 30) <= now_et.time() < dtime(16, 0))
            time.sleep(poll if in_session else 300)
        log("bot stopping")
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(Bot().run())
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
