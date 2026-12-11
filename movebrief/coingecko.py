"""CoinGecko reads for MoveBrief: trending pools, token data, trades and news."""
from __future__ import annotations

import threading
import time
from typing import Any

from .config import CACHE_TTL, COINGECKO_API_KEY, COINGECKO_BASE, SOL_MINT, USDC_MINT
from .http import JsonClient, UpstreamError


class Cache:
    def __init__(self, ttl: float = CACHE_TTL):
        self.ttl = ttl
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            hit = self._data.get(key)
            if not hit:
                return None
            stamp, value = hit
            if time.time() - stamp > self.ttl:
                self._data.pop(key, None)
                return None
            return value

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.time(), value)


def _float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


class CoinGecko:
    def __init__(self, http: JsonClient, cache: Cache | None = None, api_key: str = ""):
        self.http = http
        self.cache = cache or Cache()
        self.api_key = api_key or COINGECKO_API_KEY

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise UpstreamError("no CoinGecko API key configured", source="coingecko")
        return {"x-cg-pro-api-key": self.api_key, "accept": "application/json"}

    def _get(self, path: str, params: dict[str, Any] | None = None, ttl: float = 0) -> Any:
        key = f"{path}|{sorted((params or {}).items())}"
        if ttl:
            hit = self.cache.get(key)
            if hit is not None:
                return hit
        payload = self.http.get_json(f"{COINGECKO_BASE}{path}", params, headers=self._headers(),
                                     source=f"coingecko{path}")
        if ttl:
            self.cache.put(key, payload)
        return payload

    def ping(self) -> str:
        return self._get("/ping").get("gecko_says", "")

    def trending_pools(self, duration: str = "24h") -> list[dict[str, Any]]:
        data = self._get("/onchain/networks/solana/trending_pools", {"duration": duration, "page": 1},
                         ttl=CACHE_TTL)
        rows = []
        for item in data.get("data", []):
            attrs = item.get("attributes", {}) or {}
            rel = item.get("relationships", {}) or {}
            base = ((rel.get("base_token", {}).get("data") or {}).get("id", "") or "").split("_", 1)[-1]
            quote = ((rel.get("quote_token", {}).get("data") or {}).get("id", "") or "").split("_", 1)[-1]
            rows.append({
                "address": attrs.get("address", ""),
                "name": attrs.get("name", ""),
                "dex": ((rel.get("dex", {}).get("data") or {}).get("id", "") or ""),
                "base_token": base,
                "quote_token": quote,
                "base_price_usd": _float(attrs.get("base_token_price_usd")),
                "reserve_usd": _float(attrs.get("reserve_in_usd")),
                "volume_h24": _float((attrs.get("volume_usd") or {}).get("h24")),
                "change_h24": _float((attrs.get("price_change_percentage") or {}).get("h24")),
                "change_h1": _float((attrs.get("price_change_percentage") or {}).get("h1")),
                "tx_h24": (attrs.get("transactions") or {}).get("h24", {}) or {},
                "created_at": attrs.get("pool_created_at", ""),
            })
        return rows

    def token_pools(self, mint: str, pages: int = 1) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for page in range(1, pages + 1):
            data = self._get(f"/onchain/networks/solana/tokens/{mint}/pools", {"page": page}, ttl=CACHE_TTL)
            for item in data.get("data", []):
                attrs = item.get("attributes", {}) or {}
                rel = item.get("relationships", {}) or {}
                rows.append({
                    "address": attrs.get("address", ""),
                    "name": attrs.get("name", ""),
                    "dex": ((rel.get("dex", {}).get("data") or {}).get("id", "") or ""),
                    "reserve_usd": _float(attrs.get("reserve_in_usd")),
                    "volume_h24": _float((attrs.get("volume_usd") or {}).get("h24")),
                    "base_price_usd": _float(attrs.get("base_token_price_usd")),
                    "change_h24": _float((attrs.get("price_change_percentage") or {}).get("h24")),
                    "change_h1": _float((attrs.get("price_change_percentage") or {}).get("h1")),
                    "change_m5": _float((attrs.get("price_change_percentage") or {}).get("m5")),
                    "tx_h24": (attrs.get("transactions") or {}).get("h24", {}) or {},
                    "created_at": attrs.get("pool_created_at", ""),
                })
        rows.sort(key=lambda row: row["volume_h24"] or 0, reverse=True)
        return rows

    def token_info(self, mint: str) -> dict[str, Any]:
        return (self._get(f"/onchain/networks/solana/tokens/{mint}/info", ttl=CACHE_TTL).get("data", {})
                .get("attributes", {}) or {})

    def token_price(self, mint: str) -> float | None:
        data = self._get(f"/onchain/simple/networks/solana/token_price/{mint}", ttl=CACHE_TTL)
        prices = (((data.get("data") or {}).get("attributes") or {}).get("token_prices") or {})
        return _float(prices.get(mint))

    def pool_trades(self, pool: str, min_volume_usd: int = 100) -> list[dict[str, Any]]:
        """The latest trades in one pool, above a USD floor.

        The pool-level endpoint takes the floor as `trade_volume_in_usd_greater_than`
        and returns a day or more of trades; the token-level endpoint ignores the
        parameter and returns only the token's busiest venue, so MoveBrief reads pools.
        """
        data = self._get(f"/onchain/networks/solana/pools/{pool}/trades",
                         {"trade_volume_in_usd_greater_than": min_volume_usd}, ttl=60)
        rows = []
        for item in data.get("data", []):
            attrs = item.get("attributes", {}) or {}
            rows.append({
                "pool": attrs.get("pool_address", ""),
                "dex": attrs.get("pool_dex", ""),
                "block": attrs.get("block_number"),
                "time": attrs.get("block_timestamp", ""),
                "tx": attrs.get("tx_hash", ""),
                "trader": attrs.get("tx_from_address", ""),
                "kind": attrs.get("kind", ""),
                "from_token": attrs.get("from_token_address", ""),
                "to_token": attrs.get("to_token_address", ""),
                "from_amount": _float(attrs.get("from_token_amount")),
                "to_amount": _float(attrs.get("to_token_amount")),
                "price_usd": _float(attrs.get("price_from_in_usd")),
                "volume_usd": _float(attrs.get("volume_in_usd")),
            })
        return rows

    def news(self, page: int = 1) -> list[dict[str, Any]]:
        data = self._get("/news", {"page": page}, ttl=CACHE_TTL)
        items = data if isinstance(data, list) else data.get("data", [])
        rows = []
        for item in items:
            attrs = item.get("attributes", item) or {}
            rows.append({
                "title": attrs.get("title", ""),
                "description": attrs.get("description", ""),
                "url": attrs.get("url", ""),
                "source": (attrs.get("news_site") or attrs.get("source_name") or attrs.get("source") or ""),
                "author": attrs.get("author", ""),
                "published": attrs.get("created_at") or attrs.get("updated_at") or attrs.get("posted_at") or "",
                "coins": attrs.get("related_coin_ids") or [],
            })
        return rows

    def search(self, query: str) -> dict[str, Any]:
        return self._get("/search", {"query": query}, ttl=CACHE_TTL)


def is_stable(mint: str) -> bool:
    return mint in (USDC_MINT, SOL_MINT)
