"""
BaseTradingAgent: Standardized execution, tool-permission, timeout, data-validation,
EventBus emission, and MongoDB/local persistence contract for all 12 FinGroww agents.
"""

from __future__ import annotations

import concurrent.futures
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, FrozenSet, List, Optional

from agents.schemas import AgentInput, AgentOutput, AgentStatus, EvidenceItem, TradeDecisionType

logger = logging.getLogger("FinGroww.BaseAgent")


class BaseTradingAgent:
    """Base class enforcing permissions, timeouts, data freshness, and audit persistence."""

    agent_id: str = "base_agent"
    agent_name: str = "Base Trading Agent"
    allowed_tools: FrozenSet[str] = frozenset()
    timeout_sec: float = 5.0

    def __init__(self, bus: Any = None, db: Any = None):
        self.bus = bus
        self.db = db
        self.last_status: AgentStatus = "OK"
        self.last_duration_ms: float = 0.0
        self.run_count: int = 0
        self.error_count: int = 0

    def use_tool(self, tool_name: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Invoke a tool only if explicitly granted in self.allowed_tools."""
        if tool_name not in self.allowed_tools:
            raise PermissionError(
                f"Agent '{self.agent_id}' is not permitted to use tool '{tool_name}'."
            )
        return fn(*args, **kwargs)

    @staticmethod
    def validate_quote(quote: Optional[Dict[str, Any]], max_stale_sec: float = 120.0) -> bool:
        """Reject None, non-positive prices, or stale quotes beyond max_stale_sec."""
        if not quote or not isinstance(quote, dict):
            return False
        try:
            ltp = float(quote.get("lastPrice") or 0.0)
        except (TypeError, ValueError):
            return False
        if ltp <= 0.0:
            return False
        fetched_at = quote.get("fetched_at") or quote.get("exchange_timestamp")
        if fetched_at is not None:
            try:
                age = time.time() - float(fetched_at)
                if age > max_stale_sec:
                    return False
            except (TypeError, ValueError):
                return False
        return True

    @staticmethod
    def validate_candles(candles: Optional[List[Dict[str, Any]]], min_count: int = 15) -> bool:
        """Reject incomplete or undersized OHLCV candle arrays."""
        if not candles or not isinstance(candles, list) or len(candles) < min_count:
            return False
        for c in candles[-min_count:]:
            if not isinstance(c, dict):
                return False
            if not all(k in c for k in ("o", "h", "l", "c", "v", "t")):
                return False
            try:
                if float(c["c"]) <= 0.0:
                    return False
            except (TypeError, ValueError):
                return False
        return True

    def build_output(
        self,
        inp: AgentInput,
        status: AgentStatus = "OK",
        decision: TradeDecisionType = "HOLD",
        confidence: Optional[float] = None,
        evidence: Optional[List[EvidenceItem]] = None,
        warnings: Optional[List[str]] = None,
        payload: Optional[Dict[str, Any]] = None,
        **extra: Any,
    ) -> AgentOutput:
        return AgentOutput(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            trace_id=inp.trace_id,
            symbol=inp.symbol,
            status=status,
            decision=decision,
            confidence=confidence,
            evidence=evidence or [],
            warnings=warnings or [],
            payload=payload or {},
            **extra,
        )

    def _execute(self, inp: AgentInput) -> AgentOutput:
        raise NotImplementedError("Subclasses must implement _execute(inp)")

    def run(self, inp: AgentInput) -> AgentOutput:
        """Run _execute with timeout protection, error handling, EventBus & DB logging."""
        t0 = time.perf_counter()
        started_iso = datetime.now(timezone.utc).isoformat()
        self.run_count += 1
        out: AgentOutput
        err_msg: Optional[str] = None

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(self._execute, inp)
        try:
            out = fut.result(timeout=self.timeout_sec)
        except concurrent.futures.TimeoutError:
            fut.cancel()
            self.error_count += 1
            err_msg = f"Agent {self.agent_id} timed out after {self.timeout_sec}s"
            logger.warning(err_msg)
            out = self.build_output(
                inp=inp,
                status="TIMEOUT",
                decision="NO_TRADE",
                confidence=None,
                warnings=[err_msg],
            )
        except Exception as exc:
            self.error_count += 1
            err_msg = f"Agent {self.agent_id} error: {exc}"
            logger.exception(err_msg)
            out = self.build_output(
                inp=inp,
                status="ERROR",
                decision="NO_TRADE",
                confidence=None,
                warnings=[err_msg],
            )
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        out.duration_ms = elapsed_ms
        self.last_status = out.status
        self.last_duration_ms = elapsed_ms

        self._persist_run(inp, out, started_iso, err_msg)
        if self.bus is not None:
            try:
                self.bus.emit(
                    event_type=f"AGENT_{out.status}",
                    sender_agent=self.agent_name,
                    payload={
                        "agent_id": self.agent_id,
                        "trace_id": inp.trace_id,
                        "symbol": inp.symbol,
                        "decision": out.decision,
                        "confidence": out.confidence,
                        "duration_ms": elapsed_ms,
                    },
                )
            except Exception:
                pass
        return out

    def _persist_run(self, inp: AgentInput, out: AgentOutput, started_iso: str, err_msg: Optional[str]) -> None:
        try:
            db_mgr = self.db
            if db_mgr is None:
                from backend.database import db_manager
                db_mgr = db_manager
            if not getattr(db_mgr, "_initialized", False):
                db_mgr.init()

            exec_id = f"exec_{uuid.uuid4().hex[:12]}"
            finished_iso = datetime.now(timezone.utc).isoformat()
            db_mgr.collection("agent_executions").insert_one({
                "execution_id": exec_id,
                "trace_id": inp.trace_id,
                "agent_id": self.agent_id,
                "user_id": inp.user_id,
                "status": out.status,
                "duration_ms": out.duration_ms,
                "timeout_ms": int(self.timeout_sec * 1000),
                "error": err_msg,
                "started_at": started_iso,
                "finished_at": finished_iso,
            })
            db_mgr.collection("agent_outputs").insert_one({
                "output_id": f"out_{uuid.uuid4().hex[:12]}",
                "execution_id": exec_id,
                "trace_id": inp.trace_id,
                "agent_id": self.agent_id,
                "symbol": inp.symbol,
                "decision": out.decision,
                "confidence": out.confidence,
                "score_breakdown": out.score_breakdown.model_dump() if out.score_breakdown else None,
                "evidence": [e.model_dump() for e in out.evidence],
                "created_at": finished_iso,
            })
        except Exception as exc:
            logger.debug("Persistence skipped for %s: %s", self.agent_id, exc)
