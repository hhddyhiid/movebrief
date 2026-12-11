"""Environment configuration. The CoinGecko key is read from the environment only."""
from __future__ import annotations

import os

COINGECKO_BASE = os.getenv("COINGECKO_BASE", "https://pro-api.coingecko.com/api/v3").rstrip("/")
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()
SOLANA_RPCS = tuple(url.strip() for url in os.getenv("SOLANA_RPCS", "https://api.mainnet-beta.solana.com").split(",") if url.strip())
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))
CACHE_TTL = float(os.getenv("CACHE_TTL", "90"))
DIGEST_TTL = float(os.getenv("DIGEST_TTL", "300"))
BRIEF_TOKENS = max(1, min(8, int(os.getenv("BRIEF_TOKENS", "5"))))
TRADE_ROWS = max(50, min(1000, int(os.getenv("TRADE_ROWS", "400"))))
TRADE_POOLS = max(1, min(6, int(os.getenv("TRADE_POOLS", "3"))))
TRADE_FLOOR = max(1, int(os.getenv("TRADE_FLOOR", "100")))
MAX_TX_CHECKS = max(0, min(6, int(os.getenv("MAX_TX_CHECKS", "2"))))
DB_PATH = os.getenv("DB_PATH", "data/movebrief.db")
PORT = int(os.getenv("PORT", "8812"))
HOST = os.getenv("HOST", "127.0.0.1")

SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
