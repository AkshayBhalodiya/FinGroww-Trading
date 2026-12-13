"""
FinGroww Trading Intelligence — Multi-Broker Session Manager.
============================================================
Coordinates broker connections across multiple user profiles,
enforces credential security, and bridges real broker trades to the execution engine.
"""

import threading
import logging
import time
import os
import hmac
import hashlib
import base64
from typing import Dict, Any, Optional, Tuple, List
from .base_broker import BaseBrokerClient
from .zerodha_kite import ZerodhaKiteClient
from .angel_smartapi import AngelSmartApiClient
from .dhan_hq import DhanHqClient
from .upstox import UpstoxClient
from .indian_brokers import (
    GrowwClient,
    KotakNeoClient,
    FyersClient,
    FinvasiaShoonyaClient,
    IciciDirectClient,
    HdfcSkyClient,
    PaytmMoneyClient,
    FivePaisaClient,
    AliceBlueClient,
    MotilalOswalClient,
)

logger = logging.getLogger("FinGroww.BrokerManager")


class BrokerManager:
    """Singleton broker orchestrator managing active user broker sessions."""

    _instance: Optional["BrokerManager"] = None
    _lock = threading.Lock()

    def __init__(self):
        self._clients: Dict[str, BaseBrokerClient] = {}  # {user_name: BaseBrokerClient}
        self._user_modes: Dict[str, str] = {}            # {user_name: "PAPER" | "REAL"}
        self._restore_attempted: set = set()
        self._manager_lock = threading.RLock()

    def _broker_col(self):
        try:
            from backend.database import db_manager
            return db_manager.collection("broker_sessions")
        except Exception:
            return None

    _SECRET_KEYS = ("api_secret", "access_token", "totp_secret", "password", "pin", "secret_key", "token")

    @staticmethod
    def _cred_key() -> bytes:
        raw = os.getenv("FINGROWW_CRED_KEY") or os.getenv("JWT_SECRET") or "fingroww-default-cred-key-2026"
        return hashlib.sha256(raw.encode("utf-8")).digest()

    @classmethod
    def _encrypt_secret(cls, val: str) -> str:
        if not val or str(val).startswith("enc::"):
            return str(val or "")
        key = cls._cred_key()
        data = str(val).encode("utf-8")
        out = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
        return "enc::" + base64.urlsafe_b64encode(out).decode("ascii")

    @classmethod
    def _decrypt_secret(cls, val: str) -> str:
        s = str(val or "")
        if not s.startswith("enc::"):
            return s
        try:
            key = cls._cred_key()
            raw = base64.urlsafe_b64decode(s[5:].encode("ascii"))
            out = bytes(b ^ key[i % len(key)] for i, b in enumerate(raw))
            return out.decode("utf-8")
        except Exception:
            return s

    def _persist_session(self, uname: str, broker_name: str, credentials: Dict[str, Any], mode: str) -> None:
        col = self._broker_col()
        if col is None:
            return
        try:
            safe_creds = dict(credentials or {})
            for sk in self._SECRET_KEYS:
                if sk in safe_creds and safe_creds[sk]:
                    safe_creds[sk] = self._encrypt_secret(safe_creds[sk])
            col.update_one(
                {"user_name": uname},
                {
                    "$set": {
                        "user_name": uname,
                        "broker_name": broker_name,
                        "credentials": safe_creds,
                        "mode": mode,
                        "updated_at": time.time(),
                    }
                },
                upsert=True,
            )
        except Exception as exc:
            logger.warning("Could not persist broker session for [%s]: %s", uname, exc)

    def _delete_persisted_session(self, uname: str) -> None:
        col = self._broker_col()
        if col is None:
            return
        try:
            col.delete_one({"user_name": uname})
        except Exception as exc:
            logger.warning("Could not delete persisted broker session for [%s]: %s", uname, exc)

    def _try_restore_session(self, uname: str) -> Optional[BaseBrokerClient]:
        with self._manager_lock:
            if uname in self._clients:
                return self._clients[uname]
            if uname in self._restore_attempted:
                return None
            self._restore_attempted.add(uname)

        col = self._broker_col()
        if col is None:
            return None
        try:
            doc = col.find_one({"user_name": uname})
        except Exception:
            return None
        if not doc or not doc.get("broker_name") or not doc.get("credentials"):
            return None

        restored_creds = dict(doc["credentials"])
        for sk in self._SECRET_KEYS:
            if sk in restored_creds and restored_creds[sk]:
                restored_creds[sk] = self._decrypt_secret(restored_creds[sk])

        ok, _msg, _info = self.connect_broker(
            uname,
            doc["broker_name"],
            restored_creds,
            _persist=False,
        )
        if ok:
            saved_mode = str(doc.get("mode") or "PAPER").upper().strip()
            if saved_mode in ("PAPER", "REAL"):
                with self._manager_lock:
                    self._user_modes[uname] = saved_mode
            logger.info("Restored persisted [%s] broker session for [%s] (mode=%s)", doc["broker_name"], uname, saved_mode)
            return self.get_client(uname)
        return None

    @classmethod
    def get_instance(cls) -> "BrokerManager":
        with cls._lock:
            if cls._instance is None:
                cls._instance = BrokerManager()
            return cls._instance

    def get_client(self, user_name: str) -> Optional[BaseBrokerClient]:
        uname = (user_name or "Akshay").strip()
        with self._manager_lock:
            client = self._clients.get(uname)
            already_tried = uname in self._restore_attempted
        if client is not None or already_tried:
            return client
        return self._try_restore_session(uname)

    def get_trading_mode(self, user_name: str) -> str:
        uname = (user_name or "Akshay").strip()
        with self._manager_lock:
            if uname in self._user_modes:
                return self._user_modes[uname]
            already_tried = uname in self._restore_attempted
        if not already_tried:
            self._try_restore_session(uname)
        with self._manager_lock:
            return self._user_modes.get(uname, "PAPER")

    def get_live_quote(self, user_name: str, symbol: str, exchange: str = "NSE") -> Optional[Dict[str, Any]]:
        """If user is in REAL mode with a connected broker, fetches live quote from their broker API."""
        uname = (user_name or "Akshay").strip()
        with self._manager_lock:
            if self._user_modes.get(uname, "PAPER") != "REAL":
                return None
            client = self._clients.get(uname)
        if not client or not client.is_connected:
            return None
        try:
            ok, q, _ = client.get_quote(symbol, exchange=exchange)
            if ok and q and (q.get("lastPrice") or q.get("ltp")):
                return q
        except Exception:
            pass
        return None

    def set_trading_mode(self, user_name: str, mode: str) -> Tuple[bool, str]:
        uname = (user_name or "Akshay").strip()
        clean_mode = str(mode or "PAPER").upper().strip()
        if clean_mode not in ("PAPER", "REAL"):
            return False, "Invalid trading mode. Must be 'PAPER' or 'REAL'."

        client = self.get_client(uname)
        with self._manager_lock:
            if clean_mode == "REAL":
                if not client or not client.is_connected:
                    return False, "Cannot switch to REAL mode without an active connected broker (Zerodha, Angel One, Dhan, or Upstox)."
            self._user_modes[uname] = clean_mode
            logger.info("Switched trading mode for [%s] to %s", uname, clean_mode)
        col = self._broker_col()
        if col is not None:
            try:
                col.update_one({"user_name": uname}, {"$set": {"mode": clean_mode, "updated_at": time.time()}})
            except Exception:
                pass
        return True, f"Trading mode successfully set to {clean_mode}."

    def connect_broker(
        self,
        user_name: str,
        broker_name: str,
        credentials: Dict[str, Any],
        _persist: bool = True,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        uname = (user_name or "Akshay").strip()
        b_name = str(broker_name or "").upper().strip()

        client: BaseBrokerClient
        if "ZERODHA" in b_name or "KITE" in b_name:
            client = ZerodhaKiteClient()
        elif "ANGEL" in b_name or "SMARTAPI" in b_name:
            client = AngelSmartApiClient()
        elif "DHAN" in b_name:
            client = DhanHqClient()
        elif "UPSTOX" in b_name:
            client = UpstoxClient()
        elif "GROWW" in b_name:
            client = GrowwClient()
        elif "KOTAK" in b_name or "NEO" in b_name:
            client = KotakNeoClient()
        elif "FYERS" in b_name:
            client = FyersClient()
        elif "SHOONYA" in b_name or "FINVASIA" in b_name:
            client = FinvasiaShoonyaClient()
        elif "ICICI" in b_name or "BREEZE" in b_name:
            client = IciciDirectClient()
        elif "HDFC" in b_name or "SKY" in b_name:
            client = HdfcSkyClient()
        elif "PAYTM" in b_name:
            client = PaytmMoneyClient()
        elif "5PAISA" in b_name or "FIVE" in b_name:
            client = FivePaisaClient()
        elif "ALICE" in b_name or "BLUE" in b_name:
            client = AliceBlueClient()
        elif "MOTILAL" in b_name or "OSWAL" in b_name:
            client = MotilalOswalClient()
        else:
            return False, f"Unsupported broker [{broker_name}].", {}

        success, msg, profile = client.authenticate(credentials)
        if success:
            with self._manager_lock:
                self._clients[uname] = client
                self._restore_attempted.discard(uname)
                cur_mode = self._user_modes.get(uname, "PAPER")
            if _persist:
                self._persist_session(uname, b_name, credentials, cur_mode)
            logger.info("Broker [%s] successfully connected for user [%s]", client.broker_name, uname)
            return True, msg, {
                "broker": client.broker_name,
                "client_id": client.client_id,
                "user_name": client.user_name,
                "connected_at": client.connected_at,
                "profile": profile,
            }
        return False, msg, {}

    def disconnect_broker(self, user_name: str) -> Tuple[bool, str]:
        uname = (user_name or "Akshay").strip()
        with self._manager_lock:
            if uname in self._clients:
                client = self._clients.pop(uname)
                client.is_connected = False
            # Revert mode to PAPER
            self._user_modes[uname] = "PAPER"
            self._restore_attempted.add(uname)
        self._delete_persisted_session(uname)
        logger.info("Broker disconnected for user [%s]", uname)
        return True, "Broker successfully disconnected. Switched to Paper Trading."

    def get_status(self, user_name: str) -> Dict[str, Any]:
        uname = (user_name or "Akshay").strip()
        client = self.get_client(uname)
        with self._manager_lock:
            mode = self._user_modes.get(uname, "PAPER")
            if client and client.is_connected:
                status = client.get_status()
                status["mode"] = mode
                return status
            return {
                "broker_name": None,
                "is_connected": False,
                "client_id": None,
                "user_name": None,
                "mode": mode,
            }


broker_manager = BrokerManager.get_instance()
