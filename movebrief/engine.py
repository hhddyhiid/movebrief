"""Assemble briefs and the daily digest."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from . import flow as flowmod
from .coingecko import Cache, CoinGecko, is_stable
from .config import (BRIEF_TOKENS, DIGEST_TTL, MAX_TX_CHECKS, SOL_MINT, TRADE_FLOOR, TRADE_POOLS,
                     TRADE_ROWS, USDC_MINT)
from .http import JsonClient, UpstreamError
from .solana import SolanaRpc


class BriefError(ValueError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def short(address: str, head: int = 5, tail: int = 4) -> str:
    if not address:
        return ""
    return f"{address[:head]}…{address[-tail:]}" if len(address) > head + tail + 1 else address


class Sources:
    def __init__(self, gecko: CoinGecko, solana: SolanaRpc):
        self.gecko = gecko
        self.solana = solana

    @classmethod
    def live(cls) -> "Sources":
        http = JsonClient()
        return cls(CoinGecko(http, Cache()), SolanaRpc(http))


def _weighted_change(pools: list[dict[str, Any]], key: str = "change_h24") -> float | None:
    total = sum((p.get("volume_h24") or 0) for p in pools if p.get(key) is not None)
    if not total:
        values = [p.get(key) for p in pools if p.get(key) is not None]
        return sum(values) / len(values) if values else None
    return sum((p.get(key) or 0) * (p.get("volume_h24") or 0) for p in pools if p.get(key) is not None) / total


def build_brief(mint: str, sources: Sources, *, with_chain: bool = True) -> dict[str, Any]:
    from .solana import SolanaRpc  # local import keeps the type obvious

    gecko = sources.gecko
    info = gecko.token_info(mint)
    if not info or not info.get("symbol"):
        raise BriefError("CoinGecko has no token info for that mint; MoveBrief only briefs tokens it can name.")
    price = gecko.token_price(mint)
    pools = [p for p in gecko.token_pools(mint) if (p.get("volume_h24") or 0) > 0 or (p.get("reserve_usd") or 0) > 0]
    if not pools:
        raise BriefError("CoinGecko lists no live pool for this token, so there is no market to explain.")
    reserve_usd = sum((p.get("reserve_usd") or 0) for p in pools)
    volume_usd = sum((p.get("volume_h24") or 0) for p in pools)
    turnover = (volume_usd / reserve_usd) if reserve_usd else None
    change_h24 = _weighted_change(pools, "change_h24")
    change_h1 = _weighted_change(pools, "change_h1")

    raw_trades: list[dict[str, Any]] = []
    for pool in sorted(pools, key=lambda p: p.get("volume_h24") or 0, reverse=True)[:TRADE_POOLS]:
        try:
            raw_trades.extend(gecko.pool_trades(pool["address"], TRADE_FLOOR))
        except UpstreamError:
            continue
    seen_rows: set[tuple] = set()
    deduped = []
    for row in raw_trades:
        key = (row.get("tx"), row.get("pool"), row.get("kind"))
        if key in seen_rows:
            continue
        seen_rows.add(key)
        deduped.append(row)
    trades = flowmod.clean_trades(deduped, mint)
    trades.sort(key=lambda t: t.time, reverse=True)
    trades = trades[:TRADE_ROWS]
    flow = flowmod.summarise(trades)
    verdict = flowmod.classify(flow, change_h24, reserve_usd, turnover)

    news_items = []
    try:
        news_items = flowmod.news_for(gecko.news(), info.get("coingecko_coin_id"), info.get("symbol"))
    except UpstreamError:
        news_items = []

    chain_checks = []
    if with_chain and MAX_TX_CHECKS:
        biggest = sorted(trades, key=lambda t: t.volume_usd, reverse=True)[:MAX_TX_CHECKS]
        for trade in biggest:
            chain_checks.append(_verify_trade(sources.solana, trade, mint))

    pool_rows = []
    for pool in pools[:8]:
        pool_rows.append({
            "address": pool["address"], "name": pool["name"], "dex": pool["dex"],
            "reserve_usd": pool.get("reserve_usd"), "volume_h24": pool.get("volume_h24"),
            "change_h24": pool.get("change_h24"), "change_h1": pool.get("change_h1"),
            "change_m5": pool.get("change_m5"),
            "share": ((pool.get("volume_h24") or 0) / volume_usd) if volume_usd else 0.0,
            "created_at": pool.get("created_at", ""),
            "tx_h24": pool.get("tx_h24") or {},
        })

    traders = []
    seen: dict[str, dict[str, float]] = {}
    for trade in trades:
        row = seen.setdefault(trade.trader, {"buy": 0.0, "sell": 0.0, "count": 0})
        row[trade.kind] = row.get(trade.kind, 0.0) + trade.volume_usd
        row["count"] += 1
    for address, row in sorted(seen.items(), key=lambda item: item[1]["buy"] + item[1]["sell"], reverse=True)[:5]:
        traders.append({"address": address, "buy": row["buy"], "sell": row["sell"], "count": row["count"],
                        "share": ((row["buy"] + row["sell"]) / flow.volume_usd) if flow.volume_usd else 0.0})

    return {
        "ok": True,
        "mint": mint,
        "token": {
            "name": info.get("name", ""), "symbol": info.get("symbol", ""),
            "image": (info.get("image") or {}).get("large", ""),
            "coingecko_coin_id": info.get("coingecko_coin_id"),
            "gt_score": info.get("gt_score"), "decimals": info.get("decimals"),
            "holders": (info.get("holders") or {}),
        },
        "market": {
            "price_usd": price, "change_h24": change_h24, "change_h1": change_h1,
            "reserve_usd": reserve_usd, "volume_h24": volume_usd, "turnover": turnover,
            "pools": len(pools),
        },
        "flow": {
            "count": flow.count, "buy_count": flow.buy_count, "sell_count": flow.sell_count,
            "buy_usd": flow.buy_usd, "sell_usd": flow.sell_usd, "net_usd": flow.net_usd,
            "volume_usd": flow.volume_usd, "traders": flow.traders, "buyers": flow.buyers,
            "sellers": flow.sellers, "buy_share": flow.buy_share,
            "largest": ({"tx": flow.largest.tx, "volume_usd": flow.largest.volume_usd,
                         "kind": flow.largest.kind, "trader": flow.largest.trader,
                         "time": flow.largest.time, "pool": flow.largest.pool}
                        if flow.largest else None),
            "largest_share": flow.largest_share, "top_trader": flow.top_trader,
            "window_start": flow.window_start, "window_end": flow.window_end,
            "pool_volume": flow.pool_volume,
        },
        "verdict": verdict,
        "pools": pool_rows,
        "traders": traders,
        "news": news_items,
        "chain": chain_checks,
        "window": {"pools_read": min(TRADE_POOLS, len(pools)), "floor_usd": TRADE_FLOOR,
                   "rows": len(trades)},
        "fetched": {"at": now_iso(), "slot": _slot(sources.solana)},
        "attribution": ["Data provided by CoinGecko", "On-chain data provided by GeckoTerminal",
                        "Trade settlement verified against the Solana RPC"],
    }


def _verify_trade(solana: SolanaRpc, trade, mint: str) -> dict[str, Any]:
    row = {"tx": trade.tx, "volume_usd": trade.volume_usd, "kind": trade.kind,
           "trader": trade.trader, "expected_token_amount": trade.token_amount,
           "queried": trade.token_amount, "verified": False}
    try:
        delta = solana.trade_delta(trade.tx, mint)
    except UpstreamError as exc:
        row["note"] = f"chain read failed: {exc}"
        return row
    row.update({"slot": delta["slot"], "block_time": delta["blockTime"],
                "chain_delta": delta["delta"], "fee_sol": delta["fee_sol"],
                "signer": delta["signer"], "signer_matches": delta["signer"] == trade.trader,
                "tx_error": delta["err"]})
    settled = abs(delta["delta"])
    row["settled_token_amount"] = settled
    if trade.token_amount and settled:
        row["difference_pct"] = (settled / trade.token_amount - 1) * 100
        row["verified"] = abs(settled / trade.token_amount - 1) <= 0.02
    else:
        row["difference_pct"] = None
        row["verified"] = False
    return row


def _slot(solana: SolanaRpc) -> int | None:
    try:
        return solana.slot()
    except UpstreamError:
        return None


_digest_cache: dict[str, Any] = {}


def digest(sources: Sources, *, force: bool = False) -> dict[str, Any]:
    cached = _digest_cache.get("value")
    if cached and not force and time.time() - cached["_stamp"] < DIGEST_TTL:
        return cached
    rows = sources.gecko.trending_pools("24h")
    picked: list[dict[str, Any]] = []
    seen_tokens: set[str] = set()
    for row in rows:
        mint = row.get("base_token") or ""
        if not mint or mint in seen_tokens or is_stable(mint):
            continue
        seen_tokens.add(mint)
        picked.append(row)
        if len(picked) >= BRIEF_TOKENS:
            break
    briefs = []
    for row in picked:
        try:
            brief = build_brief(row["base_token"], sources)
        except (BriefError, UpstreamError) as exc:
            briefs.append({"ok": False, "mint": row["base_token"], "token": {"symbol": row["name"]},
                           "error": str(exc)})
            continue
        briefs.append(brief)
    good = [b for b in briefs if b.get("ok")]
    net = sum((b["flow"]["net_usd"] or 0) for b in good)
    buys = sum(1 for b in good if (b["flow"]["net_usd"] or 0) > 0)
    value = {
        "ok": True,
        "generated_at": now_iso(),
        "tokens": briefs,
        "summary": {
            "count": len(good),
            "net_usd": net,
            "up": buys,
            "down": len(good) - buys,
            "movers": [{"symbol": b["token"]["symbol"], "mint": b["mint"],
                        "change_h24": b["market"]["change_h24"],
                        "net_usd": b["flow"]["net_usd"],
                        "label": b["verdict"]["label"],
                        "tone": b["verdict"]["tone"]} for b in good],
        },
        "text": render_digest(good),
        "_stamp": time.time(),
    }
    _digest_cache["value"] = value
    return value


def when_utc(iso: str) -> str:
    """'2026-12-11T13:41:02Z' -> '11 Dec 13:41'."""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime("%d %b %H:%M")
    except (ValueError, AttributeError):
        return iso or ""


def render_digest(briefs: list[dict[str, Any]]) -> str:
    if not briefs:
        return "No Solana token moved enough in the last 24 hours to brief."
    lines = [f"MOVE BRIEF — {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')}",
             f"{len(briefs)} Solana tokens that moved, and what moved them.", ""]
    for brief in briefs:
        change = brief["market"].get("change_h24")
        change_text = f"{change:+.1f}%" if change is not None else "flat"
        net = brief["flow"].get("net_usd") or 0
        flow = brief["flow"]
        window = ""
        if flow.get("window_start"):
            window = f"  Sampled {when_utc(flow['window_start'])} → {when_utc(flow['window_end'])} UTC, the latest {flow['count']} trades CoinGecko returned."
        lines.append(f"{brief['token']['symbol']} {change_text} in 24h — {brief['verdict']['label']}{window}")
        sign = "-" if net < 0 else "+"
        lines.append(
            f"  {flow['count']} trades, {flow['traders']} wallets, "
            f"net {sign}${abs(net):,.0f} (buy ${flow['buy_usd']:,.0f} / sell ${flow['sell_usd']:,.0f}), "
            f"liquidity ${brief['market']['reserve_usd']:,.0f}.")
        pools = brief.get("pools") or []
        if pools:
            top = max(pools, key=lambda p: p.get("share") or 0)
            lines.append(f"  Largest sampled pool: {top.get('name')} ({top.get('dex')}), "
                         f"{(top.get('share') or 0) * 100:.0f}% of sampled USD volume.")
        trader = flow.get("top_trader") or {}
        if trader.get("address"):
            lines.append(f"  Busiest address: {trader['address']}, bought ${trader.get('buy', 0):,.0f}, "
                         f"sold ${trader.get('sell', 0):,.0f}, {trader.get('share', 0) * 100:.0f}% of sampled volume.")
        # reasons[0] restates the counts above and the busiest-wallet line repeats the address line;
        # the rest add what the structured lines do not say.
        extra = [r for r in brief["verdict"]["reasons"][1:] if "busiest wallet did" not in r]
        for reason in extra[:2]:
            lines.append(f"  · {reason}")
        lines.append("")
    lines.append("Verdicts and flow figures are MoveBrief's own calculations over the sampled trades shown above; "
                 "market, pool and trade data come from CoinGecko, and the largest trades are compared with the "
                 "Solana chain. The window is a sample, not a day. Not financial advice.")
    return "\n".join(lines)
