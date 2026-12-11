"""Trade-flow analysis: pure functions over rows from CoinGecko's trades endpoint.

Everything that becomes a sentence on the page is computed here, from rows the page
also prints, so a reader can re-derive it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable


@dataclass
class Trade:
    tx: str
    trader: str
    pool: str
    dex: str
    kind: str          # buy / sell, in the token's own terms
    volume_usd: float
    token_amount: float
    time: str
    block: int | None = None


@dataclass
class Flow:
    count: int = 0
    buy_count: int = 0
    sell_count: int = 0
    buy_usd: float = 0.0
    sell_usd: float = 0.0
    net_usd: float = 0.0
    volume_usd: float = 0.0
    traders: int = 0
    buyers: int = 0
    sellers: int = 0
    largest: Trade | None = None
    largest_share: float = 0.0
    top_trader: dict[str, Any] = field(default_factory=dict)
    window_start: str = ""
    window_end: str = ""
    pool_volume: dict[str, float] = field(default_factory=dict)

    @property
    def buy_share(self) -> float:
        return (self.buy_usd / self.volume_usd) if self.volume_usd else 0.0


def clean_trades(rows: Iterable[dict[str, Any]], mint: str) -> list[Trade]:
    """Keep only rows that are a swap of this token, with a USD size we can trust."""
    trades = []
    for row in rows:
        kind = (row.get("kind") or "").lower()
        if kind not in ("buy", "sell"):
            continue
        volume = row.get("volume_usd")
        if volume is None:
            # the endpoint usually gives price_from_in_usd * from_token_amount; fall back to it
            price = row.get("price_usd") or 0.0
            volume = (row.get("from_amount") or 0.0) * price
        try:
            volume = float(volume)
        except (TypeError, ValueError):
            continue
        if volume <= 0:
            continue
        # the token side: for a buy the token is what arrived, for a sell what left
        amount = 0.0
        if row.get("to_token") == mint:
            amount = row.get("to_amount") or 0.0
        elif row.get("from_token") == mint:
            amount = row.get("from_amount") or 0.0
        trades.append(Trade(tx=row.get("tx", ""), trader=row.get("trader", ""), pool=row.get("pool", ""),
                            dex=row.get("dex", ""), kind=kind, volume_usd=volume,
                            token_amount=float(amount or 0.0), time=row.get("time", ""),
                            block=row.get("block")))
    return trades


def summarise(trades: list[Trade]) -> Flow:
    if not trades:
        return Flow()
    buys = [t for t in trades if t.kind == "buy"]
    sells = [t for t in trades if t.kind == "sell"]
    buy_usd = sum(t.volume_usd for t in buys)
    sell_usd = sum(t.volume_usd for t in sells)
    by_trader: dict[str, dict[str, float]] = {}
    pools: dict[str, float] = {}
    for trade in trades:
        entry = by_trader.setdefault(trade.trader, {"buy": 0.0, "sell": 0.0, "count": 0})
        entry[trade.kind] = entry.get(trade.kind, 0.0) + trade.volume_usd
        entry["count"] += 1
        pools[trade.pool] = pools.get(trade.pool, 0.0) + trade.volume_usd
    largest = max(trades, key=lambda t: t.volume_usd)
    total = buy_usd + sell_usd
    top_address, top = max(by_trader.items(), key=lambda item: item[1]["buy"] + item[1]["sell"])
    top_volume = top["buy"] + top["sell"]
    times = [t.time for t in trades if t.time]
    return Flow(
        count=len(trades), buy_count=len(buys), sell_count=len(sells),
        buy_usd=buy_usd, sell_usd=sell_usd, net_usd=buy_usd - sell_usd, volume_usd=total,
        traders=len(by_trader),
        buyers=len([t for t in by_trader.values() if t["buy"] > 0]),
        sellers=len([t for t in by_trader.values() if t["sell"] > 0]),
        largest=largest, largest_share=(largest.volume_usd / total) if total else 0.0,
        top_trader={"address": top_address, "buy": top["buy"], "sell": top["sell"],
                    "share": (top_volume / total) if total else 0.0, "trades": top["count"]},
        window_start=min(times) if times else "", window_end=max(times) if times else "",
        pool_volume=pools,
    )


def pool_concentration(flow: Flow) -> float:
    if not flow.pool_volume or not flow.volume_usd:
        return 0.0
    return max(flow.pool_volume.values()) / flow.volume_usd


def classify(flow: Flow, change_h24: float | None, reserve_usd: float | None,
             turnover: float | None) -> dict[str, Any]:
    """A label and the reasons for it. The label is MoveBrief's, not a CoinGecko field."""
    reasons: list[str] = []
    if not flow.count:
        return {"label": "no trades to read", "tone": "neutral",
                "reasons": ["CoinGecko returned no trades for this token in its recent window."]}
    net_share = (flow.net_usd / flow.volume_usd) if flow.volume_usd else 0.0
    concentration = pool_concentration(flow)
    reasons.append(
        f"{flow.count} trades in the window: {flow.buy_count} buys for ${flow.buy_usd:,.0f} against "
        f"{flow.sell_count} sells for ${flow.sell_usd:,.0f}, so the net is ${flow.net_usd:+,.0f} "
        f"({net_share * 100:+.1f}% of volume).")
    reasons.append(
        f"{flow.traders} distinct wallets traded; the largest single trade was ${flow.largest.volume_usd:,.0f} "
        f"({flow.largest_share * 100:.1f}% of volume)." if flow.largest else "")
    reasons.append(
        f"The busiest wallet did ${flow.top_trader['buy'] + flow.top_trader['sell']:,.0f} "
        f"({flow.top_trader['share'] * 100:.1f}% of volume) across {flow.top_trader['trades']} trades.")

    if abs(net_share) < 0.05 and flow.count > 30:
        label, tone = "two-way churn", "neutral"
        reasons.append("Buys and sells nearly cancel out: this is volume without direction, not accumulation.")
    elif net_share > 0:
        if flow.top_trader["share"] >= 0.35 or flow.largest_share >= 0.30:
            label, tone = "one wallet's bid", "warn"
            reasons.append("A single wallet or trade is carrying the buying, so the move depends on that one actor.")
        elif flow.traders >= 25 and flow.buyers >= flow.traders * 0.6:
            label, tone = "broad buying", "good"
            reasons.append("The buying is spread across many wallets rather than one order.")
        else:
            label, tone = "buying, thin participation", "warn"
            reasons.append("The net flow is upward, but from few participants.")
    else:
        if flow.top_trader["share"] >= 0.35 or flow.largest_share >= 0.30:
            label, tone = "one wallet's exit", "bad"
            reasons.append("One wallet or trade accounts for most of the selling: this is distribution, not a market.")
        elif flow.sellers >= 15:
            label, tone = "broad selling", "bad"
            reasons.append(f"{flow.sellers} distinct wallets sold in the sampled window "
                           f"(of {flow.traders} that traded); the busiest wallet carried "
                           f"{flow.top_trader['share'] * 100:.0f}% of gross volume.")
        else:
            label, tone = "selling, thin participation", "warn"
            reasons.append("The net flow is downward, from few participants.")

    if concentration >= 0.7:
        reasons.append(f"{concentration * 100:.0f}% of the traded volume went through a single pool, "
                       f"so this is one venue's book, not the token's whole market.")
    if turnover is not None and turnover >= 1.0:
        reasons.append(f"Turnover was {turnover:.1f}x the pool's liquidity in 24h: the move came with real volume, "
                       f"but thin depth amplifies it.")
    if reserve_usd is not None and reserve_usd < 50_000:
        reasons.append(f"Pool liquidity is ${reserve_usd:,.0f}, thin enough that a few thousand dollars move the price.")
    if change_h24 is not None:
        reasons.append(f"CoinGecko's 24h price change for the token is {change_h24:+.2f}%.")
    return {"label": label, "tone": tone, "reasons": [r for r in reasons if r]}


def digest_line(token: dict[str, Any]) -> str:
    """One line of the shareable digest."""
    change = token.get("change_h24")
    change_text = f"{change:+.1f}%" if change is not None else "n/a"
    flow = token.get("flow") or {}
    net = flow.get("net_usd")
    net_text = f"${net:+,.0f}" if net is not None else "n/a"
    return (f"- {token.get('symbol') or token.get('name')} ({token.get('mint', '')[:6]}…): "
            f"{change_text} in 24h, net flow {net_text}, verdict: {token.get('verdict', {}).get('label', 'n/a')}")


def news_for(news: Iterable[dict[str, Any]], coin_id: str | None, symbol: str | None) -> list[dict[str, Any]]:
    """Headlines CoinGecko itself ties to this coin, newest first, capped at three."""
    matched = []
    for item in news:
        coins = item.get("coins") or []
        if coin_id and coin_id in coins:
            matched.append(item)
    if not matched and symbol:
        needle = symbol.lower()
        for item in news:
            text = f"{item.get('title', '')} {item.get('description', '')}".lower()
            if needle and len(needle) > 2 and needle in text.split():
                matched.append(item)
    matched.sort(key=lambda item: item.get("published", ""), reverse=True)
    return matched[:3]
