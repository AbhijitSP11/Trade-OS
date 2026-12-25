"""API for the paper desk (simulated orders only), alerts and inbox, breadth and heatmap, the
explorer, seasonality, stock comparison, replay practice, Monte Carlo and saved screens.
Registered by api.create_app(). Nothing here can reach a broker."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from .config import Settings

SYMBOL = r"^[A-Za-z0-9&._-]{1,30}$"


class PaperBuy(BaseModel):
    symbol: str = Field(..., pattern=SYMBOL)
    source: str = Field("manual", max_length=20)
    note: str = Field("", max_length=500)
    ignore_stale: bool = False


class DividendPaid(BaseModel):
    amount: float = Field(..., gt=0, le=1e9)
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")


class ActionEntry(BaseModel):
    symbol: str = Field(..., max_length=30)
    kind: str
    ex_date: str
    source: str = Field(..., max_length=300)
    ratio: float | None = None
    amount: float | None = None
    cost_pct: float | None = None
    new_symbol: str | None = Field(None, max_length=30)
    books: list[str] | None = None


class PaperSettle(BaseModel):
    price: float = Field(..., ge=0, le=1_000_000)
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    why: str = Field(..., min_length=3, max_length=300)


class PaperResolve(BaseModel):
    action: str = Field(..., pattern="^(split|correction|real)$")
    shares_per_share: float | None = Field(None, gt=0, le=1000)
    ex_date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class PaperSell(BaseModel):
    position: str = Field(..., max_length=40)
    note: str = Field("", max_length=500)


class AlertIn(BaseModel):
    kind: str = Field(..., max_length=20)
    symbol: str | None = Field(None, max_length=30)
    level: float | None = None
    pct: float | None = None
    ratio: float | None = None
    screen: str | None = Field(None, max_length=60)
    note: str = Field("", max_length=300)


class Toggle(BaseModel):
    active: bool


class ReadIn(BaseModel):
    ids: list[str] | None = None


class Condition(BaseModel):
    field: str = Field(..., max_length=40)
    op: str = Field(..., pattern=r"^(>=|<=|==)$")
    value: float | bool


class ExploreIn(BaseModel):
    conditions: list[Condition] = Field(..., min_length=1, max_length=8)
    universe: str = Field("nifty500", pattern="^(nifty500|all)$")
    symbols: list[str] | None = Field(None, max_length=50)
    sector: str | None = Field(None, max_length=120)
    start: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    include_holdout: bool = False
    cooldown: int = Field(10, ge=0, le=250)


class TimeMachineIn(BaseModel):
    symbol: str = Field(..., pattern=SYMBOL)
    entry: float | None = Field(None, gt=0)
    stop_pct: float | None = Field(None, gt=0, lt=0.9)
    target_pct: float | None = Field(None, gt=0, lt=10)
    horizon: int | None = Field(None, ge=1, le=250)
    as_of: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    lookback: int = Field(750, ge=120, le=5000)


class DealIn(BaseModel):
    symbol: str | None = Field(None, pattern=SYMBOL)
    blind: bool = True


class StepIn(BaseModel):
    n: int = Field(1, ge=1, le=120)


class CallIn(BaseModel):
    action: str = Field(..., pattern="^(buy|avoid)$")
    stop_pct: float | None = Field(None, gt=0, le=50)
    target_pct: float | None = Field(None, gt=0, le=200)
    note: str = Field("", max_length=500)


class ScreenCondition(BaseModel):
    field: str = Field(..., max_length=40)
    op: str = Field(..., pattern=r"^(>=|<=|==|>|<|crosses_above|crosses_below)$")
    value: bool | float | str


class ScreenIn(BaseModel):
    id: str = Field(..., max_length=41)
    label: str = Field(..., max_length=80)
    description: str = Field("", max_length=300)
    conditions: list[ScreenCondition] = Field(..., min_length=1, max_length=12)
    sort: str | None = Field(None, max_length=40)
    descending: bool = True


class BuyRule(BaseModel):
    field: str = Field(..., max_length=40)
    op: str = Field(..., max_length=20)
    value: bool | float | str
    weight: float = 1.0
    must: bool = False
    label: str | None = Field(None, max_length=120)


class BuyRuleSet(BaseModel):
    id: str = Field("", max_length=41)
    label: str = Field("My buy rules", max_length=80)
    description: str = Field("", max_length=300)
    buy_at: float = 100
    rules: list[BuyRule] = Field(..., min_length=1, max_length=20)


class VerdictCheck(BaseModel):
    symbol: str = Field(..., pattern=SYMBOL)
    draft: BuyRuleSet


def register(app: FastAPI, st: Settings, records) -> None:
    # ---- paper desk ---------------------------------------------------------------------
    from .paper import desk

    def _desk(fn, *a, **k):
        try:
            return fn(*a, **k)
        except desk.DeskError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/reconcile")
    def reconcile_all():
        from .accounting import reconcile
        return reconcile.everything(st)

    @app.post("/api/paper/dividends/{event}/paid")
    def paper_dividend_paid(event: str, req: DividendPaid):
        return _desk(desk.dividend_paid, st, event, req.amount, req.date)

    @app.get("/api/actions")
    def actions_list(symbols: str = ""):
        from .data import actions, entered
        want = [s for s in symbols.upper().split(",") if s]
        a = actions.recorded(st, want or None)
        if not want:
            a = a[a["problem"] != ""]
        return {"listed": [{**r, "ex_date": str(r["ex_date"].date()), "value": None if r["value"] != r["value"] else r["value"]}
                           for r in a.sort_values("ex_date", ascending=False).head(100).to_dict("records")], "entered": entered.load(st)[::-1]}

    @app.post("/api/actions")
    def actions_add(req: ActionEntry):
        from .data import entered
        try:
            return entered.add(st, req.model_dump())
        except entered.ActionError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/actions/{entry_id}/drop")
    def actions_drop(entry_id: str):
        from .data import entered
        try:
            return entered.drop(st, entry_id)
        except entered.ActionError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/paper")
    def paper():
        return _desk(desk.view, st)

    @app.get("/api/paper/preview/{symbol}")
    def paper_preview(symbol: str):
        return _desk(desk.preview_buy, st, symbol)

    @app.post("/api/paper/buy")
    def paper_buy(req: PaperBuy):
        return _desk(desk.place_buy, st, req.symbol, req.source, req.note, req.ignore_stale)

    @app.post("/api/paper/positions/{position_id}/resolve")
    def paper_resolve(position_id: str, req: PaperResolve):
        return _desk(desk.resolve, st, position_id, req.action, req.shares_per_share, req.ex_date)

    @app.post("/api/paper/positions/{position_id}/settle")
    def paper_settle(position_id: str, req: PaperSettle):
        return _desk(desk.settle, st, position_id, req.price, req.date, req.why)

    @app.post("/api/paper/positions/{position_id}/no-trade")
    def paper_no_trade(position_id: str):
        return _desk(desk.confirm_no_trade, st, position_id)

    @app.post("/api/paper/sell")
    def paper_sell(req: PaperSell):
        return _desk(desk.place_sell, st, req.position, req.note)

    @app.post("/api/paper/orders/{order_id}/cancel")
    def paper_cancel(order_id: str):
        return _desk(desk.cancel, st, order_id)

    # ---- alerts and inbox ----------------------------------------------------------------
    from .alerts import inbox

    @app.get("/api/alerts")
    def alerts():
        from .screener.custom import all_screens
        return {"rules": [{**r, "text": inbox.describe(r)} for r in inbox.rules(st)], "settings": inbox.settings(st),
                "kinds": [{"id": k, "label": v} for k, v in inbox.KINDS.items()],
                "screens": [{"id": p.id, "label": p.label} for p in all_screens(st)]}

    @app.post("/api/alerts")
    def alert_add(req: AlertIn):
        try:
            r = inbox.add_rule(st, req.model_dump())
        except inbox.AlertError as e:
            raise HTTPException(400, str(e)) from None
        return {**r, "text": inbox.describe(r)}

    @app.post("/api/alerts/{rule_id}/toggle")
    def alert_toggle(rule_id: str, req: Toggle):
        if not inbox.toggle_rule(st, rule_id, req.active):
            raise HTTPException(404, "no such alert")
        return {"ok": True}

    @app.post("/api/alerts/{rule_id}/drop")
    def alert_drop(rule_id: str):
        if not inbox.drop_rule(st, rule_id):
            raise HTTPException(404, "no such alert")
        return {"ok": True}

    @app.get("/api/inbox")
    def inbox_list():
        items = sorted(inbox.inbox(st), key=lambda i: (i["date"], i["created"]), reverse=True)
        return {"unread": sum(1 for i in items if not i["read"]), "items": items[:500]}

    @app.post("/api/inbox/read")
    def inbox_read(req: ReadIn):
        return {"marked": inbox.mark_read(st, req.ids)}

    @app.post("/api/inbox/check")
    def inbox_check():
        r = inbox.run(st)
        return {"new": len(r["new"]), "unread": r["unread"]}

    # ---- market -------------------------------------------------------------------------
    @app.get("/api/breadth")
    def breadth_():
        from .market.breadth import breadth
        return breadth(st)

    @app.get("/api/heatmap")
    def heatmap_(period: str = Query("1d", pattern="^(1d|1w|1m|3m)$")):
        from .market.breadth import heatmap
        return heatmap(st, period)

    # ---- explorer, seasonality, compare ---------------------------------------------------
    @app.get("/api/explore/fields")
    def explore_fields():
        from .explore.behaviour import EXAMPLES, FIELDS
        from .data.bars import sector_of
        return {"fields": [{"id": k, "label": v} for k, v in FIELDS.items()], "examples": EXAMPLES,
                "sectors": sorted(set(sector_of(st).values()))}

    @app.post("/api/explore")
    def explore_(req: ExploreIn):
        from .explore.behaviour import ExploreError, explore
        try:
            return explore(st, [c.model_dump() for c in req.conditions], universe=req.universe, symbols=req.symbols,
                           sector=req.sector, start=req.start, end=req.end, include_holdout=req.include_holdout,
                           cooldown=req.cooldown)
        except ExploreError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/regime")
    def regime_():
        from .market import regime
        try:
            return {**regime.today(st), "last_test": regime.last_test(st)}
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/levels/{symbol}")
    def levels_(symbol: str):
        import re as _re
        if not _re.match(SYMBOL, symbol):
            raise HTTPException(400, "bad symbol")
        from .screener.levels import levels_for
        return levels_for(st, symbol)

    @app.post("/api/time-machine")
    def time_machine_(req: TimeMachineIn):
        from .explore.timemachine import TimeMachineError, run
        try:
            return run(st, req.symbol, entry=req.entry, stop_pct=req.stop_pct, target_pct=req.target_pct,
                       horizon=req.horizon, as_of=req.as_of, lookback=req.lookback)
        except TimeMachineError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/seasonality")
    def seasonality_(symbol: str | None = Query(None, pattern=SYMBOL), sector: str | None = Query(None, max_length=120)):
        from .explore.compare import CompareError, seasonality
        try:
            return seasonality(st, symbol, sector)
        except CompareError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/compare-stocks")
    def compare_stocks(symbols: str = Query(..., max_length=200), period: str = Query("1y", pattern="^(3m|6m|1y|3y|5y|max)$")):
        from .explore.compare import CompareError, compare
        try:
            return compare(st, symbols.split(","), period)
        except CompareError as e:
            raise HTTPException(400, str(e)) from None

    # ---- replay -------------------------------------------------------------------------
    from .practice import replay

    def _hand(fn, *a, **k):
        try:
            return fn(*a, **k)
        except replay.ReplayError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/replay")
    def replay_home():
        return {"open_hand": replay.open_hand(st), "scorecard": replay.scorecard(st)}

    @app.post("/api/replay/deal")
    def replay_deal(req: DealIn):
        return _hand(replay.deal, st, req.symbol, req.blind)

    @app.get("/api/replay/{hand_id}")
    def replay_view(hand_id: str):
        return _hand(replay.view, st, hand_id)

    @app.post("/api/replay/{hand_id}/step")
    def replay_step(hand_id: str, req: StepIn):
        return _hand(replay.step, st, hand_id, req.n)

    @app.post("/api/replay/{hand_id}/call")
    def replay_call(hand_id: str, req: CallIn):
        return _hand(replay.call, st, hand_id, req.action, req.stop_pct, req.target_pct, req.note)

    # ---- Monte Carlo, screens -----------------------------------------------------------
    @app.get("/api/reports/{report_id}/montecarlo")
    def montecarlo(report_id: str):
        from . import runs
        from .backtest.montecarlo import monte_carlo
        try:
            d = runs.report_dir(st, report_id)
        except Exception:  # noqa: BLE001
            raise HTTPException(404, "report not found") from None
        return monte_carlo(runs.read_csv(d / "trades.csv"), int(st.section("portfolio").get("max_positions", 5)))

    @app.get("/api/screens/fields")
    def screen_fields():
        from .screener.custom import FIELDS, FUNDAMENTAL_FIELDS
        from .screener.extra import CROSSABLE

        def group(k: str) -> str:
            if k in FUNDAMENTAL_FIELDS:
                return "Company numbers"
            if k.startswith("w_"):
                return "Weekly"
            if k.startswith("cdl_"):
                return "Candles"
            if k.startswith("deliv_"):
                return "Delivery"
            return "Price and indicators"
        return [{"id": k, "kind": kind, "label": label.replace(" (company numbers)", ""), "crossable": k in CROSSABLE,
                 "group": group(k)} for k, (kind, label) in FIELDS.items()]

    @app.post("/api/screens")
    def screen_save(req: ScreenIn):
        from .screener.custom import ScreenError, save, to_dict
        try:
            return to_dict(save(st, req.model_dump()), True)
        except ScreenError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/screens/{screen_id}/drop")
    def screen_drop(screen_id: str):
        from .screener.custom import drop
        if not drop(st, screen_id):
            raise HTTPException(404, "no saved screen with that id")
        return {"ok": True}

    # ---- buy verdict (Stock lookup) -------------------------------------------------------
    @app.get("/api/verdict/{symbol}")
    def verdict(symbol: str, rules: str | None = Query(None, max_length=41)):
        from .verdict import stock_verdict
        try:
            return stock_verdict(st, symbol, set_id=rules)
        except KeyError:
            raise HTTPException(404, f"no stored prices for {symbol.upper()}") from None

    @app.post("/api/verdict/check")
    def verdict_check(req: VerdictCheck):
        """Score an unsaved rule set, so the bar moves while you edit."""
        from .verdict import RuleError, rule_verdict, check_set, stock_row
        row = stock_row(st, req.symbol)
        if row is None:
            raise HTTPException(404, f"no stored prices for {req.symbol.upper()}")
        try:
            return rule_verdict(row, check_set(req.draft.model_dump(), need_id=False))
        except RuleError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/buy-rules")
    def buy_rules():
        from .verdict import rule_sets
        return rule_sets(st)

    @app.post("/api/buy-rules")
    def buy_rules_save(req: BuyRuleSet):
        from .verdict import RuleError, save_set
        try:
            return save_set(st, req.model_dump())
        except RuleError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/buy-rules/{set_id}/drop")
    def buy_rules_drop(set_id: str):
        from .verdict import drop_set
        if not drop_set(st, set_id):
            raise HTTPException(404, "no saved rule set with that id")
        return {"ok": True}
