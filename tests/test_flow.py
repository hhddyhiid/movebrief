"""Flow analysis: the labels must follow the numbers the page prints."""
from __future__ import annotations

import pytest

from movebrief.flow import Trade, classify, clean_trades, digest_line, news_for, pool_concentration, summarise


def trade(kind="buy", usd=100.0, trader="alice", pool="p1", amount=1000.0, tx=None):
    return Trade(tx=tx or f"sig-{trader}-{usd}", trader=trader, pool=pool, dex="orca", kind=kind,
                 volume_usd=usd, token_amount=amount, time="2026-12-11T05:00:00Z")


def test_clean_trades_keeps_only_swaps_with_a_size():
    rows = [
        {"kind": "buy", "volume_usd": 500, "tx": "a", "trader": "w1", "from_token": "USDC", "to_token": "MINT",
         "to_amount": 100, "time": "t"},
        {"kind": "", "volume_usd": 500, "tx": "b"},
        {"kind": "sell", "volume_usd": 0, "tx": "c"},
        {"kind": "sell", "price_usd": 2.0, "from_amount": 50, "from_token": "MINT", "to_token": "SOL", "tx": "d",
         "trader": "w2", "time": "t"},
    ]
    trades = clean_trades(rows, "MINT")
    assert len(trades) == 2
    assert trades[0].token_amount == 100
    assert trades[1].volume_usd == 100  # price * amount fallback
    assert trades[1].token_amount == 50


def test_summary_adds_up():
    trades = [trade("buy", 300, "a"), trade("buy", 100, "b"), trade("sell", 150, "c")]
    flow = summarise(trades)
    assert flow.count == 3
    assert flow.buy_usd == 400 and flow.sell_usd == 150
    assert flow.net_usd == 250
    assert flow.volume_usd == 550
    assert flow.traders == 3
    assert flow.buyers == 2 and flow.sellers == 1
    assert flow.largest.volume_usd == 300
    assert flow.largest_share == pytest.approx(300 / 550)
    assert flow.top_trader["address"] == "a"


def test_broad_buying_when_many_wallets_share_it():
    trades = [trade("buy", 40, f"w{i}") for i in range(30)] + [trade("sell", 30, "w0")]
    verdict = classify(summarise(trades), 12.0, 500_000, 0.4)
    assert verdict["label"] == "broad buying"
    assert verdict["tone"] == "good"
    assert any("distinct wallets" in reason for reason in verdict["reasons"])


def test_one_wallet_bid_when_concentrated():
    trades = [trade("buy", 900, "whale")] + [trade("buy", 10, f"w{i}") for i in range(10)] + \
             [trade("sell", 5, "w1")]
    flow = summarise(trades)
    verdict = classify(flow, 20.0, 200_000, 1.5)
    assert verdict["label"] == "one wallet's bid"
    assert verdict["tone"] == "warn"


def test_one_wallet_exit_on_heavy_selling():
    trades = [trade("sell", 800, "whale"), trade("sell", 50, "w1"), trade("buy", 30, "w2")]
    verdict = classify(summarise(trades), -15.0, 100_000, 2.0)
    assert verdict["label"] == "one wallet's exit"
    assert verdict["tone"] == "bad"


def test_churn_when_direction_cancels():
    trades = [trade("buy", 100, f"w{i}") for i in range(40)] + [trade("sell", 100, f"x{i}") for i in range(40)]
    verdict = classify(summarise(trades), 0.2, 1_000_000, 3.0)
    assert verdict["label"] == "two-way churn"


def test_venue_and_depth_flags_appear():
    trades = [trade("buy", 100, f"w{i}", pool="only") for i in range(30)]
    verdict = classify(summarise(trades), 9.0, 20_000, 4.0)
    joined = " ".join(verdict["reasons"])
    assert "single pool" in joined
    assert "thin enough" in joined
    assert "Turnover" in joined


def test_no_trades_is_reported_not_invented():
    verdict = classify(summarise([]), 5.0, 1000, 0.0)
    assert verdict["label"] == "no trades to read"
    assert verdict["reasons"]


def test_pool_concentration():
    trades = [trade("buy", 90, "a", pool="p1"), trade("buy", 10, "b", pool="p2")]
    assert pool_concentration(summarise(trades)) == pytest.approx(0.9)


def test_digest_line_shape():
    token = {"symbol": "BONK", "mint": "DezXAZ8z7", "change_h24": 4.2,
             "flow": {"net_usd": 1200}, "verdict": {"label": "broad buying"}}
    line = digest_line(token)
    assert line.startswith("- BONK")
    assert "broad buying" in line


def test_news_matches_by_coin_id_then_text():
    news = [{"title": "Something else", "coins": [], "published": "2026-12-11T05:00:00Z"},
            {"title": "BONK rallies", "coins": ["bonk"], "published": "2026-12-11T04:00:00Z"},
            {"title": "BONK is back", "coins": [], "published": "2026-12-11T06:00:00Z"}]
    tied = news_for(news, "bonk", "BONK")
    assert tied and tied[0]["title"] == "BONK rallies"
    text = news_for(news[2:], None, "BONK")
    assert text and text[0]["title"] == "BONK is back"
    assert news_for([], "bonk", "BONK") == []
