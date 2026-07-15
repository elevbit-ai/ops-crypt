"""
OpS Crypt 1.3 — Carteiras HD reais ETH / BSC / BTC
Joaquim Pedro de Morais Filho | USAcomment.com
"""

from __future__ import annotations

import os
import sys

import webview

from crypt_engine import CryptEngine, OPS_CREATOR, OPS_SITE, OPS_VERSION


def resource_path(relative_path: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative_path)


_engine = CryptEngine()


class CryptApi:
    def ping(self) -> dict:
        return {"ok": True}

    def info(self) -> dict:
        return _engine.info()

    def get_progress(self) -> dict:
        return _engine.get_progress()

    def generate_mnemonic(self, words: int = 24) -> dict:
        return {"ok": True, "mnemonic": _engine.generate_mnemonic(words)}

    def derive_wallets(self, mnemonic: str, count: int, treasury_index: int = 0) -> dict:
        try:
            wallets = _engine.derive_wallets(mnemonic, count, treasury_index)
            return {"ok": True, "wallets": wallets, "count": len(wallets)}
        except Exception as exc:  # noqa: BLE001
            from crypt_engine import _classify_exception

            return _classify_exception(exc, "Derivacao de carteiras HD")

    def save_vault(self, password: str) -> dict:
        return _engine.save_vault(password)

    def unlock_vault(self, password: str) -> dict:
        return _engine.unlock_vault(password)

    def get_balances(self, indices: list | None = None) -> dict:
        return _engine.get_balances(indices)

    def export_wallets(self, include_secrets: bool, password: str | None = None) -> dict:
        return _engine.export_wallets(include_secrets, password)

    def export_wallets_to_folder(
        self, folder: str, include_secrets: bool, password: str | None = None
    ) -> dict:
        return _engine.export_wallets_to_folder(folder, include_secrets, password)

    def pick_folder(self) -> dict:
        try:
            if not webview.windows:
                return {"ok": False, "error": "Janela do app nao disponivel."}
            result = webview.windows[0].create_file_dialog(webview.FOLDER_DIALOG)
            if result and len(result) > 0:
                return {"ok": True, "folder": result[0]}
            return {"ok": False, "error": "Nenhuma pasta selecionada.", "error_code": "CANCELLED"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    def fund_workers(self, network: str) -> dict:
        return _engine.fund_workers(network)

    def send_native(self, from_index: int, to_address: str, amount: str, network: str) -> dict:
        return _engine.send_native(from_index, to_address, amount, network)

    def set_auto_config(self, config: dict) -> dict:
        return _engine.set_auto_config(config)

    def start_automation(self) -> dict:
        return _engine.start_automation()

    def stop_automation(self) -> dict:
        return _engine.stop_automation()

    def get_treasury(self) -> dict:
        return _engine.get_treasury()

    def distribute_tokens(
        self, network: str, contract: str, amount_per_wallet: str, max_wallets: int = 200
    ) -> dict:
        return _engine.distribute_tokens(network, contract, amount_per_wallet, max_wallets)

    def collect_wallets(
        self,
        network: str,
        to_address: str,
        from_index: int = 0,
        to_index: int | None = None,
        mode: str = "native",
        contract: str = "",
        indices: list | None = None,
    ) -> dict:
        return _engine.collect_wallets(
            network, to_address, from_index, to_index, mode, contract, indices
        )

    def collect_to_treasury(
        self,
        network: str,
        indices: list | None = None,
        mode: str = "native",
        contract: str = "",
        select_all: bool = False,
    ) -> dict:
        return _engine.collect_to_treasury(network, indices, mode, contract, select_all)

    def set_treasury_index(self, index: int) -> dict:
        return _engine.set_treasury_index(index)

    def set_treasury_external(self, address: str) -> dict:
        return _engine.set_treasury_external(address)

    def set_treasury_btc_external(self, address: str) -> dict:
        return _engine.set_treasury_btc_external(address)

    def export_keys_js(self, password: str) -> dict:
        return _engine.export_keys_js(password)

    def export_keys_js_to_folder(self, folder: str, password: str) -> dict:
        return _engine.export_keys_js_to_folder(folder, password)

    def import_keys_js(self, js_content: str, password: str) -> dict:
        return _engine.import_keys_js(js_content, password)

    def meta(self) -> dict:
        return {
            "version": OPS_VERSION,
            "creator": OPS_CREATOR,
            "site": OPS_SITE,
        }


def main() -> None:
    api = CryptApi()
    webview.create_window(
        f"OpS Crypt {OPS_VERSION} | {OPS_CREATOR}",
        resource_path(os.path.join("app", "index.html")),
        js_api=api,
        width=1100,
        height=760,
        min_size=(900, 600),
        resizable=True,
        text_select=True,
    )
    webview.start()


if __name__ == "__main__":
    main()