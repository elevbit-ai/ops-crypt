"""
OpS Crypt — Motor real de carteiras HD (BIP39/BIP44)
Ethereum, BNB Smart Chain, Bitcoin — mainnet via RPC/API publicos.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests
from cryptography.fernet import Fernet, InvalidToken
from eth_account import Account
from eth_account.hdaccount.deterministic import HDPath
from mnemonic import Mnemonic
from pycoin.coins.tx_utils import create_signed_tx
from pycoin.symbols.btc import network as BTC_NETWORK
from web3 import Web3

from networks import BSC_RPCS, BTC_API, CHAIN_META, ETH_RPCS
from progress import finish as progress_finish
from progress import get_state as get_progress_state
from progress import log as progress_log
from progress import start as progress_start
from progress import update as progress_update
from vault import _derive_key, load_vault, save_vault, vault_exists

Account.enable_unaudited_hdwallet_features()

OPS_VERSION = "1.3.0"
OPS_CREATOR = "Joaquim Pedro de Morais Filho"
OPS_SITE = "USAcomment.com"

ERC20_ABI = [
    {
        "constant": False,
        "inputs": [
            {"name": "_to", "type": "address"},
            {"name": "_value", "type": "uint256"},
        ],
        "name": "transfer",
        "outputs": [{"name": "", "type": "bool"}],
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [{"name": "_owner", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"name": "balance", "type": "uint256"}],
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [],
        "name": "decimals",
        "outputs": [{"name": "", "type": "uint8"}],
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [],
        "name": "symbol",
        "outputs": [{"name": "", "type": "string"}],
        "type": "function",
    },
]

_auto_thread: threading.Thread | None = None
_auto_stop = threading.Event()
_auto_status: dict[str, Any] = {"running": False, "last_run": None, "last_message": ""}


def _connect_web3(rpcs: list[str]) -> Web3:
    last_err = None
    for url in rpcs:
        try:
            w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 25}))
            if w3.is_connected():
                return w3
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    raise ConnectionError(f"Nenhum RPC respondeu: {last_err}")


def _norm_mnemonic(mnemonic: str) -> str:
    """Normaliza mnemonic: remove BOM, quebras de linha e espacos extras."""
    text = mnemonic.replace("\ufeff", "").strip().lower()
    text = re.sub(r"[^a-z\s]", " ", text)
    words = [w for w in text.split() if w]
    return " ".join(words)


def _norm_priv(key: str) -> str:
    k = key.strip().lower()
    return k if k.startswith("0x") else f"0x{k}"


def _err(code: str, title: str, detail: str, hint: str = "") -> dict[str, Any]:
    return {
        "ok": False,
        "error": title,
        "error_code": code,
        "error_detail": detail,
        "error_hint": hint,
        "alert": f"{title}\n\n{detail}" + (f"\n\nDica: {hint}" if hint else ""),
    }


def _classify_exception(exc: Exception, context: str) -> dict[str, Any]:
    msg = str(exc).lower()
    raw = str(exc)
    if "insufficient" in msg or "saldo" in msg or "funds" in msg:
        return _err(
            "INSUFFICIENT_BALANCE",
            "Saldo insuficiente",
            f"{context}\n\nDetalhe tecnico: {raw}",
            "Deposite fundos na carteira tesouraria (ou operacional para gas) antes da operacao.",
        )
    if "nonce" in msg:
        return _err(
            "NONCE_ERROR",
            "Erro de nonce na rede",
            f"{context}\n\nDetalhe: {raw}",
            "Aguarde confirmacao da transacao anterior ou tente novamente.",
        )
    if "connection" in msg or "rpc" in msg or "timeout" in msg or "respondeu" in msg:
        return _err(
            "RPC_ERROR",
            "Falha de conexao com a blockchain",
            f"{context}\n\nDetalhe: {raw}",
            "Verifique sua internet. RPC publicos podem estar sobrecarregados — tente em alguns minutos.",
        )
    if "gas" in msg or "intrinsic" in msg:
        return _err(
            "GAS_ERROR",
            "Erro de gas / taxa",
            f"{context}\n\nDetalhe: {raw}",
            "A carteira precisa de saldo nativo (ETH/BNB/BTC) para pagar taxas de rede.",
        )
    if "utxo" in msg or "no spendable" in msg:
        return _err(
            "NO_UTXO",
            "Sem UTXOs Bitcoin disponiveis",
            f"{context}\n\nDetalhe: {raw}",
            "Envie BTC para a carteira e aguarde pelo menos 1 confirmacao na mainnet.",
        )
    return _err("OPERATION_FAILED", "Falha na operacao", f"{context}\n\nDetalhe: {raw}")


@dataclass
class WalletEntry:
    index: int
    role: str
    ethereum: str
    bsc: str
    bitcoin: str
    eth_priv: str
    btc_wif: str


class CryptEngine:
    def __init__(self) -> None:
        self.mnemonic: str | None = None
        self.wallet_count = 10
        self.treasury_index = 0
        self.treasury_external: str | None = None
        self.treasury_btc_external: str | None = None
        self.wallets: list[WalletEntry] = []
        self.keys_unlocked = False
        self.auto_config: dict[str, Any] = {
            "enabled": False,
            "interval_sec": 300,
            "min_native": {"ethereum": 0.001, "bsc": 0.001, "bitcoin": 0.00001},
            "fund_native": {"ethereum": 0.002, "bsc": 0.002, "bitcoin": 0.00002},
            "networks": ["ethereum", "bsc"],
            "token": {
                "enabled": False,
                "contract": "",
                "amount_per_wallet": "1",
                "network": "bsc",
                "max_wallets": 200,
            },
        }

    def info(self) -> dict[str, Any]:
        treasury = None
        if self.wallets and 0 <= self.treasury_index < len(self.wallets):
            treasury = self._wallet_dict(self.wallets[self.treasury_index], include_keys=self.keys_unlocked)
        collect_dest = self.get_collect_destination()
        return {
            "version": OPS_VERSION,
            "creator": OPS_CREATOR,
            "site": OPS_SITE,
            "vault_exists": vault_exists(),
            "wallet_count": len(self.wallets),
            "treasury_index": self.treasury_index,
            "treasury_external": self.treasury_external,
            "treasury_btc_external": self.treasury_btc_external,
            "collect_destination": collect_dest,
            "btc_collect_destination": self.get_btc_collect_destination(),
            "treasury": treasury,
            "keys_unlocked": self.keys_unlocked,
            "auto": _auto_status,
            "networks": list(CHAIN_META.keys()),
        }

    def get_collect_destination(self) -> str | None:
        if self.treasury_external and Web3.is_address(self.treasury_external):
            return Web3.to_checksum_address(self.treasury_external)
        if self.wallets and 0 <= self.treasury_index < len(self.wallets):
            return self.wallets[self.treasury_index].ethereum
        return None

    def get_btc_collect_destination(self) -> str | None:
        if self.treasury_btc_external:
            try:
                return BTC_NETWORK.parse.address(self.treasury_btc_external)
            except Exception:  # noqa: BLE001
                return self.treasury_btc_external
        if self.wallets and 0 <= self.treasury_index < len(self.wallets):
            return self.wallets[self.treasury_index].bitcoin
        return None

    def set_treasury_btc_external(self, address: str) -> dict:
        address = address.strip()
        if not address:
            self.treasury_btc_external = None
            return {
                "ok": True,
                "treasury_btc_external": None,
                "btc_collect_destination": self.get_btc_collect_destination(),
            }
        try:
            parsed = BTC_NETWORK.parse.address(address)
        except Exception as exc:  # noqa: BLE001
            return _err(
                "INVALID_BTC_ADDRESS",
                "Endereco Bitcoin invalido",
                str(exc),
                "Use endereco mainnet valido (bc1..., 1..., ou 3...).",
            )
        self.treasury_btc_external = parsed
        return {
            "ok": True,
            "treasury_btc_external": parsed,
            "btc_collect_destination": parsed,
        }

    def get_progress(self) -> dict:
        return {"ok": True, "progress": get_progress_state()}

    def set_treasury_index(self, index: int) -> dict:
        if not self.wallets:
            return {"ok": False, "error": "Nenhuma carteira carregada."}
        index = int(index)
        if index < 0 or index >= len(self.wallets):
            return {"ok": False, "error": f"Indice invalido. Use 0 a {len(self.wallets) - 1}."}
        self.treasury_index = index
        for w in self.wallets:
            w.role = "tesouraria" if w.index == index else "operacional"
        treasury = self._wallet_dict(self.wallets[index], include_keys=self.keys_unlocked)
        return {"ok": True, "treasury_index": index, "treasury": treasury}

    def set_treasury_external(self, address: str) -> dict:
        address = address.strip()
        if not address:
            self.treasury_external = None
            return {"ok": True, "treasury_external": None, "collect_destination": self.get_collect_destination()}
        if not Web3.is_address(address):
            return {"ok": False, "error": "Endereco EVM invalido para tesouraria externa."}
        self.treasury_external = Web3.to_checksum_address(address)
        return {
            "ok": True,
            "treasury_external": self.treasury_external,
            "collect_destination": self.treasury_external,
        }

    def generate_mnemonic(self, words: int = 24) -> str:
        strength = {12: 128, 15: 160, 18: 192, 21: 224, 24: 256}.get(int(words), 256)
        return Mnemonic("english").generate(strength=strength)

    def derive_wallets(self, mnemonic: str, count: int, treasury_index: int = 0) -> list[dict]:
        progress_start("Derivar Carteiras HD", f"Preparando {count} carteiras BIP44")
        try:
            mnemonic = _norm_mnemonic(mnemonic)
            mnemo = Mnemonic("english")
            if not mnemo.check(mnemonic):
                raise ValueError("Mnemonic BIP39 invalido. Verifique as 12/24 palavras.")

            count = max(1, int(count))
            treasury_index = max(0, min(int(treasury_index), count - 1))
            progress_log("Mnemonic validado — gerando seed BIP39")
            progress_update(2, "Seed BIP39", "Convertendo mnemonic em seed de 512 bits")

            seed = mnemo.to_seed(mnemonic)
            btc_root = BTC_NETWORK.keys.bip32_seed(seed)
            progress_update(5, "HD Root", "Raiz BIP32 criada para ETH/BSC (m/44'/60') e BTC (m/44'/0')")

            entries: list[WalletEntry] = []
            for i in range(count):
                try:
                    progress_update(
                        5 + (90 * (i + 1) / count),
                        f"Derivando carteira #{i}",
                        f"Path EVM m/44'/60'/0'/0/{i} + BTC m/44'/0'/0'/0/{i}",
                    )
                    evm_key = HDPath(f"m/44'/60'/0'/0/{i}").derive(seed)
                    evm = Account.from_key(evm_key)
                    btc_node = btc_root.subkey_for_path(f"44'/0'/0'/0/{i}")
                except Exception as exc:  # noqa: BLE001
                    raise ValueError(f"Erro ao derivar carteira #{i}: {exc}") from exc

                role = "tesouraria" if i == treasury_index else "operacional"
                entries.append(
                    WalletEntry(
                        index=i,
                        role=role,
                        ethereum=Web3.to_checksum_address(evm.address),
                        bsc=Web3.to_checksum_address(evm.address),
                        bitcoin=btc_node.address(),
                        eth_priv=_norm_priv(evm.key.hex()),
                        btc_wif=btc_node.wif(),
                    )
                )
                if i % max(1, count // 20) == 0 or i == count - 1:
                    progress_log(f"Carteira #{i} — EVM {entries[-1].ethereum[:10]}... BTC {entries[-1].bitcoin[:10]}...")

            self.mnemonic = mnemonic
            self.wallet_count = count
            self.treasury_index = treasury_index
            self.wallets = entries
            self.keys_unlocked = True
            progress_finish(True)
            return [self._wallet_dict(w, include_keys=True) for w in entries]
        except Exception as exc:  # noqa: BLE001
            progress_finish(False, str(exc))
            raise

    def _wallet_dict(self, w: WalletEntry, include_keys: bool = False) -> dict:
        row = {
            "index": w.index,
            "role": w.role,
            "ethereum": w.ethereum,
            "bsc": w.bsc,
            "bitcoin": w.bitcoin,
        }
        if include_keys:
            row["eth_private_key"] = w.eth_priv
            row["btc_wif"] = w.btc_wif
        return row

    def get_treasury(self) -> dict:
        if not self.wallets:
            return {"ok": False, "error": "Nenhuma carteira carregada."}
        t = self.wallets[self.treasury_index]
        return {"ok": True, "treasury": self._wallet_dict(t, include_keys=self.keys_unlocked)}

    def save_vault(self, password: str) -> dict:
        if not self.mnemonic:
            return {"ok": False, "error": "Gere ou importe um mnemonic antes."}
        save_vault(
            {
                "mnemonic": self.mnemonic,
                "wallet_count": self.wallet_count,
                "treasury_index": self.treasury_index,
                "treasury_external": self.treasury_external,
                "treasury_btc_external": self.treasury_btc_external,
                "auto_config": self.auto_config,
            },
            password,
        )
        return {"ok": True}

    def unlock_vault(self, password: str) -> dict:
        data = load_vault(password)
        if not data:
            return {"ok": False, "error": "Cofre vazio ou senha incorreta."}
        self.auto_config = data.get("auto_config", self.auto_config)
        self.treasury_external = data.get("treasury_external")
        self.treasury_btc_external = data.get("treasury_btc_external")
        wallets = self.derive_wallets(
            data["mnemonic"],
            data.get("wallet_count", 10),
            data.get("treasury_index", 0),
        )
        return {"ok": True, "wallets": wallets, "treasury": wallets[self.treasury_index]}

    def _encrypt_bundle(self, data: dict, password: str) -> str:
        f = Fernet(_derive_key(password))
        payload = f.encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        return base64.urlsafe_b64encode(payload).decode("ascii")

    def _decrypt_bundle(self, payload_b64: str, password: str) -> dict:
        f = Fernet(_derive_key(password))
        try:
            raw = f.decrypt(base64.urlsafe_b64decode(payload_b64.encode("ascii")))
        except InvalidToken as exc:
            raise ValueError("Senha incorreta ou arquivo JS corrompido.") from exc
        return json.loads(raw.decode("utf-8"))

    def _wallets_from_bundle(self, rows: list[dict]) -> list[WalletEntry]:
        entries: list[WalletEntry] = []
        for row in rows:
            entries.append(
                WalletEntry(
                    index=int(row["index"]),
                    role=str(row.get("role", "operacional")),
                    ethereum=Web3.to_checksum_address(row["ethereum"]),
                    bsc=Web3.to_checksum_address(row.get("bsc", row["ethereum"])),
                    bitcoin=str(row["bitcoin"]),
                    eth_priv=_norm_priv(row["eth_private_key"]),
                    btc_wif=str(row["btc_wif"]),
                )
            )
        entries.sort(key=lambda w: w.index)
        return entries

    def export_keys_js(self, password: str) -> dict:
        if not self.wallets:
            return {"ok": False, "error": "Nenhuma carteira para exportar."}
        if not password or len(password) < 8:
            return {"ok": False, "error": "Senha minima de 8 caracteres para criptografar o JS."}
        if not self.keys_unlocked:
            return {"ok": False, "error": "Desbloqueie o cofre ou derive carteiras com chaves antes de exportar JS."}

        bundle = {
            "version": OPS_VERSION,
            "creator": OPS_CREATOR,
            "wallet_count": len(self.wallets),
            "treasury_index": self.treasury_index,
            "treasury_external": self.treasury_external,
            "wallets": [self._wallet_dict(w, include_keys=True) for w in self.wallets],
        }
        encrypted = self._encrypt_bundle(bundle, password)
        js = (
            "/* OpS Crypt — Pacote de chaves criptografado | "
            f"{OPS_CREATOR} | {OPS_SITE} */\n"
            "window.OPS_CRYPT_KEYS = {\n"
            f'  "version": "{OPS_VERSION}",\n'
            '  "encrypted": true,\n'
            f'  "wallet_count": {len(self.wallets)},\n'
            f'  "treasury_index": {self.treasury_index},\n'
            f'  "payload": "{encrypted}"\n'
            "};\n"
        )
        return {"ok": True, "js": js, "filename": "ops_crypt_keys.js"}

    def import_keys_js(self, js_content: str, password: str) -> dict:
        if not js_content or not password:
            return {"ok": False, "error": "Informe o arquivo JS e a senha de desbloqueio."}
        match = re.search(r'"payload"\s*:\s*"([^"]+)"', js_content)
        if not match:
            match = re.search(r"payload\s*:\s*['\"]([^'\"]+)['\"]", js_content)
        if not match:
            return {"ok": False, "error": "Arquivo JS invalido — payload criptografado nao encontrado."}
        try:
            data = self._decrypt_bundle(match.group(1), password)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        rows = data.get("wallets")
        if not isinstance(rows, list) or not rows:
            return {"ok": False, "error": "Pacote JS sem carteiras."}

        self.wallets = self._wallets_from_bundle(rows)
        self.wallet_count = len(self.wallets)
        self.treasury_index = int(data.get("treasury_index", 0))
        self.treasury_external = data.get("treasury_external")
        self.treasury_btc_external = data.get("treasury_btc_external")
        if self.treasury_index >= len(self.wallets):
            self.treasury_index = 0
        for w in self.wallets:
            w.role = "tesouraria" if w.index == self.treasury_index else "operacional"
        self.mnemonic = None
        self.keys_unlocked = True
        wallets = [self._wallet_dict(w, include_keys=True) for w in self.wallets]
        return {
            "ok": True,
            "wallets": wallets,
            "count": len(wallets),
            "treasury": wallets[self.treasury_index],
            "treasury_external": self.treasury_external,
            "treasury_btc_external": self.treasury_btc_external,
            "collect_destination": self.get_collect_destination(),
            "btc_collect_destination": self.get_btc_collect_destination(),
        }

    def get_balances(self, indices: list[int] | None = None) -> dict:
        if not self.wallets:
            return _err("NO_WALLETS", "Nenhuma carteira", "Derive ou importe carteiras.")
        indices = indices or [w.index for w in self.wallets]
        progress_start("Consultar Saldos", f"{len(indices)} carteira(s) — mainnet real")
        try:
            progress_update(5, "Conectando RPC Ethereum", ETH_RPCS[0])
            eth_w3 = _connect_web3(ETH_RPCS)
            progress_update(15, "Conectando RPC BSC", BSC_RPCS[0])
            bsc_w3 = _connect_web3(BSC_RPCS)
            progress_log("RPC ETH/BSC conectados — consultando Blockstream para BTC")

            out = []
            total = len(indices)
            for n, i in enumerate(indices):
                w = next((x for x in self.wallets if x.index == i), None)
                if not w:
                    continue
                pct = 20 + (75 * (n + 1) / max(total, 1))
                progress_update(pct, f"Saldo carteira #{i}", f"ETH + BNB + BTC on-chain")
                eth_bal = eth_w3.eth.get_balance(w.ethereum)
                bsc_bal = bsc_w3.eth.get_balance(w.bsc)
                btc_bal = self._btc_balance_sats(w.bitcoin)
                out.append(
                    {
                        "index": i,
                        "role": w.role,
                        "ethereum": {"address": w.ethereum, "balance": str(Web3.from_wei(eth_bal, "ether"))},
                        "bsc": {"address": w.bsc, "balance": str(Web3.from_wei(bsc_bal, "ether"))},
                        "bitcoin": {"address": w.bitcoin, "balance": str(Decimal(btc_bal) / Decimal(1e8))},
                    }
                )
            progress_finish(True)
            return {"ok": True, "balances": out}
        except Exception as exc:  # noqa: BLE001
            progress_finish(False, str(exc))
            return _classify_exception(exc, "Consulta de saldos on-chain")

    def _btc_balance_sats(self, address: str) -> int:
        r = requests.get(f"{BTC_API}/address/{address}", timeout=25)
        r.raise_for_status()
        data = r.json()
        funded = data.get("chain_stats", {}).get("funded_txo_sum", 0)
        spent = data.get("chain_stats", {}).get("spent_txo_sum", 0)
        return int(funded - spent)

    def _btc_fetch_utxos(self, address: str) -> list[dict]:
        progress_log(f"Blockstream API — consultando UTXOs de {address}")
        r = requests.get(f"{BTC_API}/address/{address}/utxo", timeout=30)
        r.raise_for_status()
        utxos = r.json()
        progress_log(f"{len(utxos)} UTXO(s) encontrado(s) — saldo confirmado on-chain")
        return utxos

    def _btc_broadcast(self, tx_hex: str) -> str:
        progress_log("Broadcast TX Bitcoin via Blockstream mainnet")
        r = requests.post(f"{BTC_API}/tx", data=tx_hex, timeout=45)
        if r.status_code != 200:
            raise ValueError(r.text or f"Broadcast rejeitado (HTTP {r.status_code})")
        txid = r.text.strip()
        progress_log(f"TX Bitcoin aceita pela rede — txid: {txid}")
        return txid

    def _btc_send_native(
        self,
        wif: str,
        to_address: str,
        amount_sats: int | None = None,
        sweep: bool = False,
    ) -> dict[str, Any]:
        try:
            BTC_NETWORK.parse.address(to_address)
        except Exception as exc:  # noqa: BLE001
            return _err(
                "INVALID_BTC_ADDRESS",
                "Endereco Bitcoin destino invalido",
                str(exc),
                "Use endereco mainnet valido (bc1..., 1..., 3...).",
            )

        key = BTC_NETWORK.parse.wif(wif)
        from_addr = key.address()
        utxos = self._btc_fetch_utxos(from_addr)
        if not utxos:
            return _err(
                "NO_UTXO",
                "Carteira Bitcoin sem saldo",
                f"Nenhum UTXO confirmado em {from_addr}.",
                "Envie BTC real para esta carteira e aguarde confirmacao antes de operar.",
            )

        spendables = [
            BTC_NETWORK.tx.Spendable(
                coin_value=u["value"],
                script=BTC_NETWORK.script_for_address(from_addr),
                tx_hash=u["txid"],
                tx_out_index=u["vout"],
            )
            for u in utxos
        ]
        total_in = sum(u["value"] for u in utxos)

        if sweep or amount_sats is None:
            payables = [to_address]
            progress_log(f"Sweep BTC: {total_in} sats → {to_address} (taxa standard)")
        else:
            if total_in < amount_sats:
                btc_bal = Decimal(total_in) / Decimal(1e8)
                need = Decimal(amount_sats) / Decimal(1e8)
                return _err(
                    "INSUFFICIENT_BALANCE",
                    "Saldo BTC insuficiente",
                    f"Disponivel: {btc_bal} BTC ({total_in} sats). Necessario: {need} BTC ({amount_sats} sats) + taxa.",
                    "Reduza o valor ou envie mais BTC para a carteira origem.",
                )
            payables = [(to_address, amount_sats)]
            if total_in > amount_sats:
                payables.append((from_addr, 0))
            progress_log(f"Envio BTC: {amount_sats} sats de {from_addr} → {to_address}")

        try:
            tx = create_signed_tx(BTC_NETWORK, spendables, payables, wifs=[wif], fee="standard")
            tx_hex = tx.as_hex()
            txid = self._btc_broadcast(tx_hex)
            sent = total_in if sweep or amount_sats is None else amount_sats
            return {
                "ok": True,
                "tx": txid,
                "network": "bitcoin",
                "from": from_addr,
                "to": to_address,
                "amount_sats": sent,
                "amount_btc": str(Decimal(sent) / Decimal(1e8)),
            }
        except ValueError as exc:
            return _classify_exception(exc, f"Falha ao montar/enviar TX Bitcoin de {from_addr}")
        except Exception as exc:  # noqa: BLE001
            return _classify_exception(exc, "Erro na transacao Bitcoin mainnet")

    def export_wallets(self, include_secrets: bool, password: str | None = None) -> dict:
        if not self.wallets:
            return _err("NO_WALLETS", "Nenhuma carteira carregada", "Derive ou importe carteiras antes de exportar.")
        if include_secrets and not self.keys_unlocked:
            if password:
                data = load_vault(password)
                if not data:
                    return _err("VAULT_PASSWORD", "Senha do cofre incorreta", "Nao foi possivel desbloquear para exportar chaves.")
                self.derive_wallets(data["mnemonic"], data["wallet_count"], data["treasury_index"])
            else:
                return _err(
                    "KEYS_LOCKED",
                    "Chaves bloqueadas",
                    "Desbloqueie o cofre ou importe o JS com senha antes de exportar chaves privadas.",
                )

        rows = [self._wallet_dict(w, include_keys=include_secrets) for w in self.wallets]
        return {
            "ok": True,
            "export": {
                "creator": OPS_CREATOR,
                "version": OPS_VERSION,
                "treasury_index": self.treasury_index,
                "treasury_external": self.treasury_external,
                "treasury_btc_external": self.treasury_btc_external,
                "wallet_count": len(rows),
                "mnemonic_hint": "chaves por indice HD — backup do mnemonic recomendado",
                "wallets": rows,
            },
        }

    def export_wallets_to_folder(
        self, folder: str, include_secrets: bool, password: str | None = None
    ) -> dict:
        progress_start("Exportar Carteiras", f"Destino: {folder}")
        try:
            folder_path = Path(folder).expanduser().resolve()
            folder_path.mkdir(parents=True, exist_ok=True)
            progress_update(10, "Validando pasta", str(folder_path))
            progress_log(f"Pasta destino verificada: {folder_path}")

            progress_update(25, "Montando JSON", f"{len(self.wallets)} carteiras")
            result = self.export_wallets(include_secrets, password)
            if not result.get("ok"):
                progress_finish(False, result.get("error", "erro"))
                return result

            stamp = time.strftime("%Y%m%d_%H%M%S")
            label = "FULL" if include_secrets else "addresses"
            filename = f"ops_crypt_wallets_{label}_{stamp}.json"
            out_path = folder_path / filename
            progress_update(60, "Gravando arquivo", filename)
            out_path.write_text(
                json.dumps(result["export"], indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            progress_log(f"Arquivo salvo: {out_path} ({out_path.stat().st_size} bytes)")

            summary_path = folder_path / f"ops_crypt_export_summary_{stamp}.txt"
            summary = (
                f"OpS Crypt Export — {OPS_VERSION}\n"
                f"Data: {time.strftime('%d/%m/%Y %H:%M:%S')}\n"
                f"Carteiras: {len(self.wallets)}\n"
                f"Tesouraria indice: {self.treasury_index}\n"
                f"Chaves incluidas: {'sim' if include_secrets else 'nao'}\n"
                f"Arquivo: {filename}\n"
            )
            summary_path.write_text(summary, encoding="utf-8")
            progress_update(100, "Exportacao concluida", str(out_path))
            progress_finish(True)
            return {
                "ok": True,
                "path": str(out_path),
                "summary_path": str(summary_path),
                "files": [str(out_path), str(summary_path)],
                "wallet_count": len(self.wallets),
            }
        except OSError as exc:
            progress_finish(False, str(exc))
            return _err(
                "EXPORT_IO",
                "Erro ao gravar na pasta",
                str(exc),
                "Verifique permissoes de escrita e se o caminho existe.",
            )
        except Exception as exc:  # noqa: BLE001
            progress_finish(False, str(exc))
            return _classify_exception(exc, "Falha na exportacao para pasta")

    def export_keys_js_to_folder(self, folder: str, password: str) -> dict:
        progress_start("Exportar JS Criptografado", folder)
        try:
            result = self.export_keys_js(password)
            if not result.get("ok"):
                progress_finish(False, result.get("error"))
                return result
            folder_path = Path(folder).expanduser().resolve()
            folder_path.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            out_path = folder_path / f"ops_crypt_keys_{stamp}.js"
            progress_update(70, "Gravando JS", out_path.name)
            out_path.write_text(result["js"], encoding="utf-8")
            progress_finish(True)
            return {"ok": True, "path": str(out_path), "files": [str(out_path)]}
        except Exception as exc:  # noqa: BLE001
            progress_finish(False, str(exc))
            return _classify_exception(exc, "Falha ao exportar JS para pasta")

    def _w3_for_network(self, network: str) -> Web3:
        rpcs = ETH_RPCS if network == "ethereum" else BSC_RPCS
        return _connect_web3(rpcs)

    def _token_contract(self, w3: Web3, contract: str):
        return w3.eth.contract(address=Web3.to_checksum_address(contract), abi=ERC20_ABI)

    def fund_workers(self, network: str) -> dict:
        if not self.wallets:
            return _err("NO_WALLETS", "Sem carteiras", "Carregue ou derive carteiras primeiro.")
        if not self.keys_unlocked:
            return _err("KEYS_LOCKED", "Chaves bloqueadas", "Desbloqueie cofre ou importe JS com senha.")

        sym = CHAIN_META.get(network, {}).get("symbol", network.upper())
        progress_start(f"Abastecer {sym}", f"Rede mainnet: {network}")
        treasury = self.wallets[self.treasury_index]
        results = []
        try:
            if network == "bitcoin":
                min_sats = int(Decimal(str(self.auto_config["min_native"]["bitcoin"])) * Decimal(1e8))
                fund_sats = int(Decimal(str(self.auto_config["fund_native"]["bitcoin"])) * Decimal(1e8))
                targets = [w for w in self.wallets if w.index != self.treasury_index]
                total = len(targets)
                for idx, w in enumerate(targets):
                    pct = 10 + (85 * (idx + 1) / max(total, 1))
                    progress_update(pct, f"BTC carteira #{w.index}", w.bitcoin)
                    bal = self._btc_balance_sats(w.bitcoin)
                    if bal >= min_sats:
                        results.append({"index": w.index, "status": "ok", "message": f"saldo {bal} sats suficiente"})
                        continue
                    sent = self._btc_send_native(treasury.btc_wif, w.bitcoin, fund_sats)
                    if not sent.get("ok"):
                        sent["index"] = w.index
                        sent["status"] = "error"
                        results.append(sent)
                        continue
                    results.append(
                        {
                            "index": w.index,
                            "status": "funded",
                            "tx": sent["tx"],
                            "amount_btc": sent["amount_btc"],
                            "network": "bitcoin",
                        }
                    )
                errors = [r for r in results if r.get("status") == "error"]
                progress_finish(len(errors) == 0, errors[0].get("error") if errors else None)
                return {
                    "ok": len(errors) == 0,
                    "partial": bool(errors) and bool([r for r in results if r.get("status") == "funded"]),
                    "network": "bitcoin",
                    "results": results,
                    "alert": self._summarize_results(results, "Abastecimento BTC"),
                }

            if network in ("ethereum", "bsc"):
                w3 = self._w3_for_network(network)
                progress_log(f"RPC conectado — chain {CHAIN_META[network]['chain_id']}")
                chain_id = CHAIN_META[network]["chain_id"]
                min_amt = Decimal(str(self.auto_config["min_native"][network]))
                fund_amt = Decimal(str(self.auto_config["fund_native"][network]))
                treasury_acct = Account.from_key(treasury.eth_priv)
                treas_bal = w3.eth.get_balance(treasury_acct.address)
                progress_log(f"Tesouraria {treasury_acct.address} — saldo {Web3.from_wei(treas_bal, 'ether')} {sym}")
                if treas_bal == 0:
                    progress_finish(False, "tesouraria vazia")
                    return _err(
                        "TREASURY_EMPTY",
                        f"Tesouraria sem {sym}",
                        f"Endereco {treasury_acct.address} tem saldo zero.",
                        f"Envie {sym} real para a tesouraria antes de abastecer operacionais.",
                    )
                nonce = w3.eth.get_transaction_count(treasury_acct.address)
                targets = [w for w in self.wallets if w.index != self.treasury_index]
                total = len(targets)

                for idx, w in enumerate(targets):
                    pct = 10 + (85 * (idx + 1) / max(total, 1))
                    progress_update(pct, f"{sym} carteira #{w.index}", w.ethereum)
                    if w.index == self.treasury_index:
                        continue
                    bal = Decimal(str(w3.from_wei(w3.eth.get_balance(w.ethereum), "ether")))
                    if bal >= min_amt:
                        results.append({"index": w.index, "status": "ok", "message": "saldo suficiente"})
                        continue
                    try:
                        tx = {
                            "to": w.ethereum,
                            "value": w3.to_wei(fund_amt, "ether"),
                            "gas": 21000,
                            "gasPrice": w3.eth.gas_price,
                            "nonce": nonce,
                            "chainId": chain_id,
                        }
                        signed = treasury_acct.sign_transaction(tx)
                        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                        nonce += 1
                        progress_log(f"TX enviada #{w.index}: {tx_hash.hex()}")
                        results.append(
                            {
                                "index": w.index,
                                "status": "funded",
                                "tx": tx_hash.hex(),
                                "amount": str(fund_amt),
                                "network": network,
                            }
                        )
                    except Exception as exc:  # noqa: BLE001
                        err = _classify_exception(exc, f"Falha ao abastecer carteira #{w.index}")
                        err["index"] = w.index
                        err["status"] = "error"
                        results.append(err)

                errors = [r for r in results if r.get("status") == "error"]
                progress_finish(len(errors) == 0)
                return {
                    "ok": len(errors) == 0,
                    "partial": bool(errors) and any(r.get("status") == "funded" for r in results),
                    "treasury_private_key": treasury.eth_priv,
                    "results": results,
                    "alert": self._summarize_results(results, f"Abastecimento {sym}"),
                }
            progress_finish(False, "rede invalida")
            return _err("UNSUPPORTED_NETWORK", "Rede nao suportada", f"Rede '{network}' invalida.", "Use ethereum, bsc ou bitcoin.")
        except Exception as exc:  # noqa: BLE001
            progress_finish(False, str(exc))
            return _classify_exception(exc, f"Abastecimento {network}")

    def _summarize_results(self, results: list[dict], title: str) -> str:
        ok = sum(1 for r in results if r.get("status") in ("funded", "collected", "sent", "ok"))
        skip = sum(1 for r in results if r.get("status") == "skip")
        err = [r for r in results if r.get("status") == "error" or r.get("error_code")]
        lines = [f"{title}", f"Sucesso/OK: {ok} | Ignorados: {skip} | Erros: {len(err)}"]
        for e in err[:5]:
            lines.append(f"  #{e.get('index', '?')}: {e.get('error', e.get('error_detail', 'erro'))}")
        if len(err) > 5:
            lines.append(f"  ... e mais {len(err) - 5} erros (veja log)")
        return "\n".join(lines)

    def distribute_tokens(
        self,
        network: str,
        contract: str,
        amount_per_wallet: str,
        max_wallets: int = 200,
    ) -> dict:
        """Tesouraria distribui token ERC-20/BEP-20 para carteiras operacionais."""
        if not self.wallets:
            return _err("NO_WALLETS", "Sem carteiras", "Carregue carteiras primeiro.")
        if not self.keys_unlocked:
            return _err("KEYS_LOCKED", "Chaves bloqueadas", "Desbloqueie cofre ou importe JS.")
        if not contract or not Web3.is_address(contract):
            return _err("INVALID_CONTRACT", "Contrato token invalido", "Informe endereco 0x... valido.")

        progress_start("Distribuir Token", f"{network} — {contract}")
        try:
            max_wallets = max(1, min(int(max_wallets), len(self.wallets)))
            w3 = self._w3_for_network(network)
            token = self._token_contract(w3, contract)
            decimals = token.functions.decimals().call()
            amount_wei = int(Decimal(amount_per_wallet) * (10 ** decimals))
            treasury = self.wallets[self.treasury_index]
            treasury_acct = Account.from_key(treasury.eth_priv)
            token_bal = token.functions.balanceOf(treasury_acct.address).call()
            progress_log(f"Tesouraria token balance: {token_bal} (raw)")
            if token_bal < amount_wei:
                progress_finish(False, "saldo token insuficiente")
                return _err(
                    "INSUFFICIENT_TOKEN",
                    "Tesouraria sem tokens suficientes",
                    f"Saldo: {token_bal} | Necessario minimo: {amount_wei} por carteira.",
                    "Envie tokens para a tesouraria antes de distribuir.",
                )
            nonce = w3.eth.get_transaction_count(treasury_acct.address)
            chain_id = CHAIN_META[network]["chain_id"]
            results = []
            targets = [w for w in self.wallets if w.index != self.treasury_index][:max_wallets]
            total = len(targets)

            for idx, w in enumerate(targets):
                progress_update(10 + (85 * (idx + 1) / max(total, 1)), f"Token → #{w.index}", w.ethereum)
                try:
                    tx = token.functions.transfer(w.ethereum, amount_wei).build_transaction(
                        {
                            "from": treasury_acct.address,
                            "nonce": nonce,
                            "gasPrice": w3.eth.gas_price,
                            "chainId": chain_id,
                        }
                    )
                    try:
                        tx["gas"] = w3.eth.estimate_gas(tx)
                    except Exception:  # noqa: BLE001
                        tx["gas"] = 100_000
                    signed = treasury_acct.sign_transaction(tx)
                    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                    nonce += 1
                    results.append(
                        {
                            "index": w.index,
                            "to": w.ethereum,
                            "status": "sent",
                            "tx": tx_hash.hex(),
                            "amount": amount_per_wallet,
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    err = _classify_exception(exc, f"Distribuicao token carteira #{w.index}")
                    err["index"] = w.index
                    err["status"] = "error"
                    results.append(err)

            errors = [r for r in results if r.get("status") == "error"]
            progress_finish(len(errors) == 0)
            return {
                "ok": len(errors) == 0,
                "partial": bool(errors) and any(r.get("status") == "sent" for r in results),
                "treasury_private_key": treasury.eth_priv,
                "contract": contract,
                "network": network,
                "distributed": sum(1 for r in results if r.get("status") == "sent"),
                "results": results,
                "alert": self._summarize_results(results, "Distribuicao Token"),
            }
        except Exception as exc:  # noqa: BLE001
            progress_finish(False, str(exc))
            return _classify_exception(exc, "Distribuicao de token")

    def collect_wallets(
        self,
        network: str,
        to_address: str,
        from_index: int = 0,
        to_index: int | None = None,
        mode: str = "native",
        contract: str = "",
        indices: list[int] | None = None,
    ) -> dict:
        """
        Coleta fundos das carteiras selecionadas para to_address.
        Use indices para lista explicita ou from_index/to_index para intervalo.
        mode: native | token
        """
        if not self.wallets:
            return _err("NO_WALLETS", "Sem carteiras", "Carregue carteiras primeiro.")
        if not self.keys_unlocked:
            return _err("KEYS_LOCKED", "Chaves bloqueadas", "Desbloqueie cofre ou importe JS.")

        if indices:
            target_set = {int(i) for i in indices}
        else:
            from_index = max(0, int(from_index))
            if to_index is None:
                to_index = len(self.wallets) - 1
            to_index = min(int(to_index), len(self.wallets) - 1)
            target_set = set(range(from_index, to_index + 1))

        progress_start("Coletar Fundos", f"{network} — {len(target_set)} carteira(s)")

        if network == "bitcoin":
            if mode == "token":
                progress_finish(False, "btc token nao suportado")
                return _err("UNSUPPORTED", "Token em BTC nao suportado", "Use modo nativo para Bitcoin.")
            results = []
            targets = [w for w in self.wallets if w.index in target_set and w.index != self.treasury_index]
            total = len(targets)
            for idx, w in enumerate(targets):
                progress_update(10 + (85 * (idx + 1) / max(total, 1)), f"Coleta BTC #{w.index}", w.bitcoin)
                bal = self._btc_balance_sats(w.bitcoin)
                if bal <= 0:
                    results.append({
                        "index": w.index,
                        "status": "skip",
                        "message": "saldo BTC zero — nenhum UTXO confirmado",
                        "alert": f"Carteira #{w.index} ({w.bitcoin}): sem saldo Bitcoin na mainnet.",
                    })
                    continue
                sent = self._btc_send_native(w.btc_wif, to_address, sweep=True)
                if not sent.get("ok"):
                    sent["index"] = w.index
                    sent["status"] = "error"
                    results.append(sent)
                    continue
                results.append({
                    "index": w.index,
                    "status": "collected",
                    "tx": sent["tx"],
                    "amount_btc": sent["amount_btc"],
                    "network": "bitcoin",
                })
            errors = [r for r in results if r.get("status") == "error"]
            progress_finish(len(errors) == 0)
            return {
                "ok": len(errors) == 0,
                "partial": bool(errors) and any(r.get("status") == "collected" for r in results),
                "mode": "native",
                "to": to_address,
                "network": "bitcoin",
                "selected": len(target_set),
                "results": results,
                "alert": self._summarize_results(results, "Coleta BTC"),
            }

        if not Web3.is_address(to_address):
            progress_finish(False, "destino invalido")
            return _err("INVALID_ADDRESS", "Endereco EVM destino invalido", f"'{to_address}' nao e um 0x valido.")

        to_address = Web3.to_checksum_address(to_address)
        w3 = self._w3_for_network(network)
        chain_id = CHAIN_META[network]["chain_id"]
        results = []

        if mode == "token":
            if not contract or not Web3.is_address(contract):
                return {"ok": False, "error": "Contrato token obrigatorio."}
            token = self._token_contract(w3, contract)
            for w in self.wallets:
                if w.index not in target_set:
                    continue
                if w.index == self.treasury_index:
                    continue
                bal = token.functions.balanceOf(w.ethereum).call()
                if bal <= 0:
                    results.append({
                        "index": w.index,
                        "status": "skip",
                        "message": "saldo token zero",
                        "alert": f"Carteira #{w.index}: sem tokens neste contrato.",
                    })
                    continue
                acct = Account.from_key(w.eth_priv)
                nonce = w3.eth.get_transaction_count(acct.address)
                tx = token.functions.transfer(to_address, bal).build_transaction(
                    {
                        "from": acct.address,
                        "nonce": nonce,
                        "gasPrice": w3.eth.gas_price,
                        "chainId": chain_id,
                    }
                )
                try:
                    tx["gas"] = w3.eth.estimate_gas(tx)
                except Exception:  # noqa: BLE001
                    tx["gas"] = 100_000
                signed = acct.sign_transaction(tx)
                tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                results.append({"index": w.index, "status": "collected", "tx": tx_hash.hex(), "amount_raw": str(bal)})
        else:
            for w in self.wallets:
                if w.index not in target_set:
                    continue
                if w.index == self.treasury_index:
                    continue
                acct = Account.from_key(w.eth_priv)
                bal = w3.eth.get_balance(acct.address)
                gas_price = w3.eth.gas_price
                gas_limit = 21000
                cost = gas_price * gas_limit
                if bal <= cost:
                    bal_eth = Web3.from_wei(bal, "ether")
                    cost_eth = Web3.from_wei(cost, "ether")
                    results.append({
                        "index": w.index,
                        "status": "skip",
                        "message": "saldo insuficiente para gas",
                        "alert": (
                            f"Carteira #{w.index}: saldo {bal_eth} ETH/BNB insuficiente para gas "
                            f"(necessario ~{cost_eth}). Abasteça antes de coletar."
                        ),
                    })
                    continue
                send_val = bal - cost
                tx = {
                    "to": to_address,
                    "value": send_val,
                    "gas": gas_limit,
                    "gasPrice": gas_price,
                    "nonce": w3.eth.get_transaction_count(acct.address),
                    "chainId": chain_id,
                }
                signed = acct.sign_transaction(tx)
                tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                results.append(
                    {
                        "index": w.index,
                        "status": "collected",
                        "tx": tx_hash.hex(),
                        "amount": str(Web3.from_wei(send_val, "ether")),
                    }
                )

        progress_finish(True)
        return {
            "ok": True,
            "mode": mode,
            "to": to_address,
            "selected": len(target_set),
            "results": results,
            "alert": self._summarize_results(results, "Coleta EVM"),
        }

    def collect_to_treasury(
        self,
        network: str,
        indices: list[int] | None = None,
        mode: str = "native",
        contract: str = "",
        select_all: bool = False,
    ) -> dict:
        """Coleta carteiras selecionadas (ou todas operacionais) para a tesouraria configurada."""
        if network == "bitcoin":
            dest = self.get_btc_collect_destination()
            if not dest:
                return _err(
                    "NO_TREASURY_BTC",
                    "Tesouraria Bitcoin nao configurada",
                    "Defina indice tesouraria ou endereco BTC externo.",
                )
        else:
            dest = self.get_collect_destination()
            if not dest:
                return _err(
                    "NO_TREASURY",
                    "Tesouraria EVM nao configurada",
                    "Defina indice tesouraria ou endereco 0x externo.",
                )
        if select_all or not indices:
            indices = [w.index for w in self.wallets if w.index != self.treasury_index]
        elif indices:
            indices = [i for i in indices if i != self.treasury_index]
        if not indices:
            return _err("NO_SELECTION", "Nenhuma carteira selecionada", "Marque carteiras na aba Carteiras.")
        result = self.collect_wallets(network, dest, mode=mode, contract=contract, indices=indices)
        if result.get("ok") or result.get("partial"):
            result["treasury_destination"] = dest
        return result

    def send_native(self, from_index: int, to_address: str, amount: str, network: str) -> dict:
        w = next((x for x in self.wallets if x.index == from_index), None)
        if not w:
            return _err("INVALID_WALLET", "Carteira origem invalida", f"Indice {from_index} nao existe.")
        if not self.keys_unlocked:
            return _err("KEYS_LOCKED", "Chaves bloqueadas", "Desbloqueie cofre ou importe JS.")

        progress_start("Envio Nativo", f"{network} — carteira #{from_index}")
        try:
            if network == "bitcoin":
                amount_sats = int(Decimal(amount) * Decimal(1e8))
                progress_log(f"Enviando {amount} BTC ({amount_sats} sats)")
                result = self._btc_send_native(w.btc_wif, to_address, amount_sats)
                progress_finish(result.get("ok", False), result.get("error"))
                return result

            if network in ("ethereum", "bsc"):
                w3 = self._w3_for_network(network)
                acct = Account.from_key(w.eth_priv)
                bal = w3.eth.get_balance(acct.address)
                value = w3.to_wei(Decimal(amount), "ether")
                gas_cost = w3.eth.gas_price * 21000
                if bal < value + gas_cost:
                    sym = CHAIN_META[network]["symbol"]
                    progress_finish(False, "saldo insuficiente")
                    return _err(
                        "INSUFFICIENT_BALANCE",
                        f"Saldo {sym} insuficiente",
                        f"Disponivel: {Web3.from_wei(bal, 'ether')} {sym}. "
                        f"Necessario: {amount} + gas ~{Web3.from_wei(gas_cost, 'ether')}.",
                        f"Deposite mais {sym} na carteira #{from_index}.",
                    )
                tx = {
                    "to": Web3.to_checksum_address(to_address),
                    "value": value,
                    "gas": 21000,
                    "gasPrice": w3.eth.gas_price,
                    "nonce": w3.eth.get_transaction_count(acct.address),
                    "chainId": CHAIN_META[network]["chain_id"],
                }
                signed = acct.sign_transaction(tx)
                tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
                progress_finish(True)
                return {
                    "ok": True,
                    "tx": tx_hash.hex(),
                    "network": network,
                    "from_private_key": w.eth_priv,
                    "alert": f"TX enviada com sucesso!\nHash: {tx_hash.hex()}",
                }
            progress_finish(False, "rede invalida")
            return _err("UNSUPPORTED_NETWORK", "Rede invalida", "Use ethereum, bsc ou bitcoin.")
        except Exception as exc:  # noqa: BLE001
            progress_finish(False, str(exc))
            return _classify_exception(exc, f"Envio nativo carteira #{from_index}")

    def set_auto_config(self, config: dict) -> dict:
        if "token" in config and isinstance(config["token"], dict):
            self.auto_config.setdefault("token", {}).update(config["token"])
            config = {k: v for k, v in config.items() if k != "token"}
        self.auto_config.update(config)
        return {"ok": True, "auto_config": self.auto_config}

    def start_automation(self) -> dict:
        global _auto_thread
        if _auto_status["running"]:
            return {"ok": True, "message": "Automacao ja ativa."}
        if not self.wallets:
            return {"ok": False, "error": "Carregue carteiras antes."}
        _auto_stop.clear()
        _auto_status["running"] = True

        def _loop() -> None:
            while not _auto_stop.is_set():
                try:
                    msgs = []
                    for net in self.auto_config.get("networks", []):
                        res = self.fund_workers(net)
                        msgs.append(res)
                    tok = self.auto_config.get("token", {})
                    if tok.get("enabled") and tok.get("contract"):
                        dres = self.distribute_tokens(
                            tok.get("network", "bsc"),
                            tok["contract"],
                            str(tok.get("amount_per_wallet", "1")),
                            int(tok.get("max_wallets", 200)),
                        )
                        msgs.append(dres)
                    _auto_status["last_message"] = json.dumps(msgs, ensure_ascii=False)[:800]
                    _auto_status["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
                except Exception as exc:  # noqa: BLE001
                    _auto_status["last_message"] = f"erro: {exc}"
                _auto_stop.wait(self.auto_config.get("interval_sec", 300))

        _auto_thread = threading.Thread(target=_loop, daemon=True)
        _auto_thread.start()
        return {"ok": True}

    def stop_automation(self) -> dict:
        _auto_stop.set()
        _auto_status["running"] = False
        return {"ok": True}