"""RPC e APIs publicas reais — Ethereum, BNB Smart Chain, Bitcoin."""

from __future__ import annotations

ETH_RPCS = [
    "https://ethereum.publicnode.com",
    "https://rpc.ankr.com/eth",
    "https://cloudflare-eth.com",
    "https://eth.llamarpc.com",
]

BSC_RPCS = [
    "https://bsc-dataseed.binance.org",
    "https://bsc-dataseed1.binance.org",
    "https://rpc.ankr.com/bsc",
]

BTC_API = "https://blockstream.info/api"

CHAIN_META = {
    "ethereum": {"chain_id": 1, "symbol": "ETH", "decimals": 18, "coin_type": 60},
    "bsc": {"chain_id": 56, "symbol": "BNB", "decimals": 18, "coin_type": 60},
    "bitcoin": {"chain_id": 0, "symbol": "BTC", "decimals": 8, "coin_type": 0},
}