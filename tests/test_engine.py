"""The assembled brief, the digest, and the chain verification, on captured data."""
from __future__ import annotations

import pytest

from movebrief.coingecko import Cache, CoinGecko
from movebrief.engine import BriefError, Sources, build_brief, digest, render_digest
from movebrief.solana import SolanaRpc
from conftest import BONK, SIG, StubHttp, StubSolana


def test_brief_has_the_numbers_the_page_prints(sources):
    brief = build_brief(BONK, sources)
    assert brief["ok"]
    assert brief["token"]["symbol"]
    assert brief["market"]["price_usd"] > 0
    assert brief["flow"]["count"] > 0
    assert brief["flow"]["volume_usd"] > 0
    assert brief["verdict"]["reasons"]
    assert 0 <= brief["flow"]["buy_share"] <= 1


def test_brief_is_stable_across_reads(sources):
    first = build_brief(BONK, sources)
    second = build_brief(BONK, sources)
    assert first["flow"] == second["flow"]
    assert first["verdict"] == second["verdict"]


def test_chain_verification_matches_the_indexed_trade(sources):
    brief = build_brief(BONK, sources)
    assert brief["chain"], "the biggest trades should be checked on chain"
    verified = [row for row in brief["chain"] if row["verified"]]
    assert verified, brief["chain"]
    checked = verified[0]
    assert checked["slot"]
    assert checked["settled_token_amount"] is not None
    assert checked["difference_pct"] is not None
    assert abs(checked["difference_pct"]) < 2


def test_chain_failure_is_reported_not_fatal(gecko_data, rpc_data):
    sources = Sources(CoinGecko(StubHttp(gecko_data), Cache(ttl=0), api_key="k"),
                      StubSolana(rpc_data, fail=True))
    brief = build_brief(BONK, sources)
    assert brief["ok"]
    assert brief["chain"][0]["verified"] is False
    assert "chain read failed" in brief["chain"][0]["note"]


def test_brief_rejects_an_unknown_token(gecko_data, rpc_data):
    class Empty(StubHttp):
        def get_json(self, url, params=None, *, headers=None, source=""):
            if url.endswith("/info"):
                return {"data": {"attributes": {}}}
            return super().get_json(url, params, headers=headers, source=source)

    sources = Sources(CoinGecko(Empty(gecko_data), Cache(ttl=0), api_key="k"), StubSolana(rpc_data))
    with pytest.raises(BriefError):
        build_brief("11111111111111111111111111111111", sources)


def test_trade_failure_degrades_to_an_empty_flow(gecko_data, rpc_data):
    sources = Sources(CoinGecko(StubHttp(gecko_data, fail="/trades"), Cache(ttl=0), api_key="k"),
                      StubSolana(rpc_data))
    brief = build_brief(BONK, sources)
    assert brief["ok"]
    assert brief["flow"]["count"] == 0
    assert brief["verdict"]["label"] == "no trades to read"
    assert brief["market"]["reserve_usd"] > 0


def test_digest_briefs_several_tokens(sources):
    data = digest(sources, force=True)
    assert data["ok"]
    assert data["summary"]["count"] >= 2
    assert data["text"].startswith("MOVE BRIEF")
    assert len(data["summary"]["movers"]) == data["summary"]["count"]


def test_digest_text_names_each_token(sources):
    data = digest(sources, force=True)
    for mover in data["summary"]["movers"]:
        assert mover["symbol"] in data["text"]


def test_digest_handles_a_token_that_cannot_be_briefed():
    text = render_digest([])
    assert "No Solana token moved" in text


def test_digest_cache_returns_the_same_object(sources):
    first = digest(sources, force=True)
    second = digest(sources)
    assert first["generated_at"] == second["generated_at"]


def test_pools_table_shares_add_to_one(sources):
    brief = build_brief(BONK, sources)
    total = sum(pool["share"] for pool in brief["pools"])
    assert 0 < total <= 1.001


def test_top_traders_are_ordered(sources):
    brief = build_brief(BONK, sources)
    volumes = [t["buy"] + t["sell"] for t in brief["traders"]]
    assert volumes == sorted(volumes, reverse=True)
    assert all(0 <= t["share"] <= 1 for t in brief["traders"])
