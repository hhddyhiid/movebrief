"""Stubs and fixtures for the MoveBrief tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from movebrief.coingecko import Cache, CoinGecko  # noqa: E402
from movebrief.engine import Sources  # noqa: E402
from movebrief.http import UpstreamError  # noqa: E402
from movebrief.solana import SolanaRpc  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
SIG = "n1DhPPM2wGzd5JVN6mHmY6ws8ryJvg3Mx5pYDLJUHU1VtEQgxCSxo4LWb8582wQPieYBnowthCWM9cTWska9qAD"


class StubHttp:
    def __init__(self, gecko: dict, fail: str | None = None):
        self.gecko = gecko
        self.fail = fail
        self.calls = 0

    def get_json(self, url, params=None, *, headers=None, source=""):
        self.calls += 1
        if self.fail and self.fail in url:
            raise UpstreamError(f"stub failure on {url}", source="stub", status=503)
        g = self.gecko
        if "/trades" in url:
            for pool, payload in g["pool_trades"].items():
                if pool in url:
                    return payload
            raise UpstreamError(f"stub has no trades for {url}", source="stub")
        if "/pools" in url and "/tokens/" in url:
            return g["pools"]
        if "/trending_pools" in url:
            return g["trending"]
        if "/token_price/" in url:
            return g["price"]
        if url.endswith("/info"):
            return g["info"]
        if "/news" in url:
            return g["news"]
        raise UpstreamError(f"unhandled url {url}", source="stub")

    def post_json(self, url, payload, *, headers=None, source=""):
        raise UpstreamError("no rpc in this stub", source="stub")


class StubSolana(SolanaRpc):
    def __init__(self, rpc: dict, fail: bool = False):
        super().__init__(http=None)  # type: ignore[arg-type]
        self.rpc = rpc
        self.fail = fail
        self.calls = []

    def call(self, method, params):
        self.calls.append(method)
        if self.fail:
            raise UpstreamError(f"stub refuses {method}", source="stub", status=429)
        if method == "getSlot":
            return self.rpc["slot"]
        if method == "getTransaction":
            signature = params[0]
            if signature in self.rpc.get("txs", {}):
                return self.rpc["txs"][signature]
            raise UpstreamError(f"stub has no transaction {signature[:10]}", source="stub")
        raise UpstreamError(f"stub has no {method}", source="stub")


@pytest.fixture(scope="session")
def gecko_data():
    return json.loads((FIXTURES / "gecko_bonk.json").read_text())


@pytest.fixture(scope="session")
def rpc_data():
    data = json.loads((FIXTURES / "rpc_txs.json").read_text())
    return {"txs": data["txs"], "slot": data["slot"]}


@pytest.fixture
def sources(gecko_data, rpc_data):
    return Sources(CoinGecko(StubHttp(gecko_data), Cache(ttl=0), api_key="test"),
                   StubSolana(rpc_data))
