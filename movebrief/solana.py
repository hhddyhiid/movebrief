"""Solana RPC: verify a trade that CoinGecko reports, on the chain itself."""
from __future__ import annotations

from typing import Any

from .config import SOLANA_RPCS
from .http import JsonClient, UpstreamError


class SolanaRpc:
    def __init__(self, http: JsonClient, endpoints: tuple[str, ...] = SOLANA_RPCS):
        self.http = http
        self.endpoints = endpoints or ("https://api.mainnet-beta.solana.com",)

    def call(self, method: str, params: list[Any]) -> Any:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        error: Exception | None = None
        for endpoint in self.endpoints:
            try:
                data = self.http.post_json(endpoint, payload, source=f"solana:{method}")
            except UpstreamError as exc:
                error = exc
                continue
            if isinstance(data, dict) and data.get("error"):
                err = data["error"]
                error = UpstreamError(f"{method}: {err.get('message', err)}", source=f"solana:{method}",
                                     status=err.get("code"))
                continue
            return data.get("result")
        raise error or UpstreamError(f"{method} unreachable", source=f"solana:{method}")

    def slot(self) -> int:
        return int(self.call("getSlot", []) or 0)

    def transaction(self, signature: str) -> dict[str, Any]:
        result = self.call("getTransaction", [signature, {"encoding": "jsonParsed",
                                                          "maxSupportedTransactionVersion": 1}])
        if not result:
            raise UpstreamError(f"transaction {signature[:12]}… not found on chain", source="solana:getTransaction")
        return result

    def trade_delta(self, signature: str, mint: str) -> dict[str, Any]:
        """What moved, on chain, for this mint in this transaction.

        A swap touches several token accounts (the pool's vault, the trader's account,
        sometimes a router's). The reported trade size should equal the largest single
        movement of this mint, whatever account it sits in, so that movement is what
        MoveBrief checks. The signer is read from the transaction's first account key.
        """
        tx = self.transaction(signature)
        meta = tx.get("meta") or {}
        pre = {row.get("accountIndex"): row for row in (meta.get("preTokenBalances") or [])}
        post = {row.get("accountIndex"): row for row in (meta.get("postTokenBalances") or [])}
        deltas: list[dict[str, Any]] = []
        for index in set(pre) | set(post):
            before = pre.get(index) or {}
            after = post.get(index) or {}
            row = after or before
            if row.get("mint") != mint:
                continue
            before_amount = ((before.get("uiTokenAmount") or {}).get("uiAmount")) or 0.0
            after_amount = ((after.get("uiTokenAmount") or {}).get("uiAmount")) or 0.0
            delta = after_amount - before_amount
            if delta:
                deltas.append({"account_index": index, "owner": row.get("owner", ""), "delta": delta})
        deltas.sort(key=lambda row: abs(row["delta"]), reverse=True)
        biggest = deltas[0] if deltas else {"delta": 0.0, "owner": "", "account_index": None}
        keys = (((tx.get("transaction") or {}).get("message") or {}).get("accountKeys") or [])
        signer = ""
        if keys:
            first = keys[0]
            signer = first.get("pubkey", "") if isinstance(first, dict) else str(first)
        return {"slot": tx.get("slot"), "blockTime": tx.get("blockTime"), "delta": biggest["delta"],
                "accounts": len(deltas), "biggest_owner": biggest["owner"], "signer": signer,
                "fee_sol": ((meta.get("fee") or 0) / 1_000_000_000),
                "signature": signature, "err": meta.get("err")}
