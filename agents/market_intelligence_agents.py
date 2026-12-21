"""
Agents 1-4: Market Master, Sector Intelligence, News & Event, and Stock Scanner.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from agents.base_agent import BaseTradingAgent
from agents.schemas import AgentInput, AgentOutput, EvidenceItem


SECTOR_BASKETS: Dict[str, List[str]] = {
    "IT": ["TCS", "INFY", "WIPRO", "HCLTECH"],
    "BANKING": ["HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK"],
    "ENERGY": ["RELIANCE", "ONGC", "NTPC"],
    "AUTO": ["MARUTI", "TATAMOTORS", "M&M"],
}


class MarketMasterAgent(BaseTradingAgent):
    """Agent 1: Evaluates overall NSE/BSE market status, benchmark trend, and regime."""

    agent_id = "market_master"
    agent_name = "Market Master Agent"
    allowed_tools = frozenset({"read_quote", "read_market_status"})
    timeout_sec = 5.0

    def __init__(
        self,
        bus: Any = None,
        db: Any = None,
        quote_resolver: Optional[Callable[[str], Dict[str, Any]]] = None,
        market_status_resolver: Optional[Callable[[], Dict[str, Any]]] = None,
    ):
        super().__init__(bus=bus, db=db)
        self.quote_resolver = quote_resolver
        self.market_status_resolver = market_status_resolver

    def _execute(self, inp: AgentInput) -> AgentOutput:
        mkt_status = {"is_trading_hours": False, "market_status": "UNKNOWN"}
        if self.market_status_resolver:
            mkt_status = self.use_tool("read_market_status", self.market_status_resolver) or mkt_status

        nifty_q = self.use_tool("read_quote", self.quote_resolver, "NIFTY 50") if self.quote_resolver else None
        bank_q = self.use_tool("read_quote", self.quote_resolver, "BANK NIFTY") if self.quote_resolver else None

        if not self.validate_quote(nifty_q):
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=["NIFTY 50 live quote missing or stale; refusing to fabricate market regime."],
                payload={"market_status": mkt_status, "regime": "UNKNOWN"},
            )

        nifty_chg = float(nifty_q.get("pChange") or 0.0)
        bank_chg = float(bank_q.get("pChange") or 0.0) if self.validate_quote(bank_q) else nifty_chg
        avg_chg = (nifty_chg + bank_chg) / 2.0

        if avg_chg >= 0.30:
            regime = "BULLISH"
            decision = "BUY"
        elif avg_chg <= -0.30:
            regime = "BEARISH"
            decision = "SELL"
        else:
            regime = "SIDEWAYS"
            decision = "HOLD"

        conf = round(min(95.0, 55.0 + abs(avg_chg) * 20.0), 1)
        evidence = [
            EvidenceItem(metric="NIFTY 50 LTP", value=nifty_q["lastPrice"], source=str(nifty_q.get("source", "NSE"))),
            EvidenceItem(metric="NIFTY 50 %Chg", value=round(nifty_chg, 2), source="live_quote"),
            EvidenceItem(metric="Market Regime", value=regime, source="market_master"),
        ]
        if self.validate_quote(bank_q):
            evidence.append(EvidenceItem(metric="BANK NIFTY %Chg", value=round(bank_chg, 2), source="live_quote"))

        freshness = round(max(0.0, time.time() - float(nifty_q.get("fetched_at") or time.time())), 2)
        return self.build_output(
            inp=inp,
            status="OK",
            decision=decision,
            confidence=conf,
            evidence=evidence,
            data_freshness_sec=freshness,
            payload={
                "regime": regime,
                "market_open": bool(mkt_status.get("is_trading_hours")),
                "nifty_ltp": float(nifty_q["lastPrice"]),
                "nifty_pchange": nifty_chg,
                "banknifty_ltp": float(bank_q["lastPrice"]) if self.validate_quote(bank_q) else None,
                "banknifty_pchange": bank_chg,
            },
        )


class SectorIntelligenceAgent(BaseTradingAgent):
    """Agent 2: Analyzes sectoral strength & rotation across IT, Banking, Energy, Auto."""

    agent_id = "sector_intelligence"
    agent_name = "Sector Intelligence Agent"
    allowed_tools = frozenset({"read_quote"})
    timeout_sec = 6.0

    def __init__(self, bus: Any = None, db: Any = None, quote_resolver: Optional[Callable[[str], Dict[str, Any]]] = None):
        super().__init__(bus=bus, db=db)
        self.quote_resolver = quote_resolver

    def _execute(self, inp: AgentInput) -> AgentOutput:
        sector_scores: Dict[str, float] = {}
        evidence: List[EvidenceItem] = []

        if self.quote_resolver:
            for sector, syms in SECTOR_BASKETS.items():
                changes: List[float] = []
                for s in syms[:2]:
                    q = self.use_tool("read_quote", self.quote_resolver, s)
                    if self.validate_quote(q):
                        changes.append(float(q.get("pChange") or 0.0))
                if changes:
                    avg = round(sum(changes) / len(changes), 2)
                    sector_scores[sector] = avg
                    evidence.append(EvidenceItem(metric=f"{sector} Avg %Chg", value=avg, source="sector_basket"))

        if not sector_scores:
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="HOLD",
                confidence=None,
                warnings=["No valid sector quotes available."],
                payload={"sector_scores": {}},
            )

        leader = max(sector_scores, key=lambda k: sector_scores[k])
        laggard = min(sector_scores, key=lambda k: sector_scores[k])
        sym = (inp.symbol or "").upper()
        sym_sector = next((sec for sec, members in SECTOR_BASKETS.items() if sym in members), leader)
        sec_chg = sector_scores.get(sym_sector, 0.0)
        decision = "BUY" if sec_chg >= 0.25 else ("SELL" if sec_chg <= -0.25 else "HOLD")

        return self.build_output(
            inp=inp,
            status="OK",
            decision=decision,
            confidence=round(min(90.0, 50.0 + abs(sec_chg) * 20.0), 1),
            evidence=evidence,
            payload={
                "sector_scores": sector_scores,
                "leading_sector": leader,
                "lagging_sector": laggard,
                "symbol_sector": sym_sector,
            },
        )


class NewsEventAgent(BaseTradingAgent):
    """Agent 3: Evaluates corporate news, earnings/macro event risk flags."""

    agent_id = "news_event"
    agent_name = "News and Event Agent"
    allowed_tools = frozenset({"read_news", "read_fundamentals"})
    timeout_sec = 5.0

    def _execute(self, inp: AgentInput) -> AgentOutput:
        sym = (inp.symbol or "NIFTY 50").upper()
        news_items: List[Dict[str, Any]] = []
        fundamentals: Dict[str, Any] = {}
        try:
            from fingroww_skills_engine import IndianEarningsAnalyst, IndianMarketNews

            news_raw = self.use_tool("read_news", IndianMarketNews.get_news, sym)
            if isinstance(news_raw, dict):
                news_items = news_raw.get("items") or news_raw.get("headlines") or news_raw.get("news") or []
            elif isinstance(news_raw, list):
                news_items = news_raw
            else:
                news_items = []
            fundamentals = self.use_tool("read_fundamentals", IndianEarningsAnalyst.get_fundamentals, sym) or {}
        except Exception as exc:
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="HOLD",
                confidence=None,
                warnings=[f"News feed unavailable: {exc}"],
            )

        if not news_items:
            # No real news feed is connected, so there is nothing to vote on. Say so instead of guessing.
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="HOLD",
                confidence=None,
                warnings=["No news feed is connected, so this agent has no opinion."],
            )

        pos = 0
        neg = 0
        for n in news_items:
            if isinstance(n, dict):
                sent = str(n.get("sentiment", "")).upper()
                if sent in ("POSITIVE", "BULLISH"):
                    pos += 1
                elif sent in ("NEGATIVE", "BEARISH"):
                    neg += 1
            elif isinstance(n, str):
                low = n.lower()
                if any(w in low for w in ("surge", "gain", "beat", "bullish", "upgrade", "profit")):
                    pos += 1
                elif any(w in low for w in ("fall", "drop", "miss", "bearish", "downgrade", "loss")):
                    neg += 1
        decision = "BUY" if pos > neg else ("SELL" if neg > pos else "HOLD")
        ev = [
            EvidenceItem(metric="News Sentiment", value=f"+{pos} / -{neg}", source="IndianMarketNews"),
        ]
        if fundamentals and fundamentals.get("available") is not False:
            ev.append(EvidenceItem(metric="Earnings Bias", value=fundamentals.get("bias", "Neutral"), source="IndianEarningsAnalyst"))

        return self.build_output(
            inp=inp,
            status="OK",
            decision=decision,
            confidence=round(min(85.0, 55.0 + abs(pos - neg) * 10.0), 1) if news_items else 50.0,
            evidence=ev,
            payload={"news_count": len(news_items), "positive": pos, "negative": neg, "fundamentals": fundamentals},
        )


class StockScannerAgent(BaseTradingAgent):
    """Agent 4: Scans NSE/BSE universe for liquid, active, non-stale candidate stocks."""

    agent_id = "stock_scanner"
    agent_name = "Stock Scanner Agent"
    allowed_tools = frozenset({"read_quote", "persist_scan"})
    timeout_sec = 8.0

    DEFAULT_UNIVERSE = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "LT"]

    def __init__(
        self,
        bus: Any = None,
        db: Any = None,
        quote_resolver: Optional[Callable[[str], Dict[str, Any]]] = None,
        universe: Optional[List[str]] = None,
    ):
        super().__init__(bus=bus, db=db)
        self.quote_resolver = quote_resolver
        self.universe = universe or list(self.DEFAULT_UNIVERSE)

    def _execute(self, inp: AgentInput) -> AgentOutput:
        candidates: List[Dict[str, Any]] = []
        rejected: List[Dict[str, str]] = []
        if not self.quote_resolver:
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=["No quote_resolver configured for StockScannerAgent."],
            )

        for sym in self.universe:
            q = self.use_tool("read_quote", self.quote_resolver, sym)
            if not self.validate_quote(q):
                rejected.append({"symbol": sym, "reason": "Missing or stale quote"})
                continue
            p_chg = float(q.get("pChange") or 0.0)
            candidates.append({
                "symbol": sym,
                "lastPrice": float(q["lastPrice"]),
                "pChange": round(p_chg, 2),
                "bias": "BUY" if p_chg >= 0 else "SELL",
            })

        candidates.sort(key=lambda x: abs(x["pChange"]), reverse=True)
        ev = [
            EvidenceItem(metric="Universe Scanned", value=len(self.universe), source="stock_scanner"),
            EvidenceItem(metric="Valid Candidates", value=len(candidates), source="stock_scanner"),
        ]
        return self.build_output(
            inp=inp,
            status="OK" if candidates else "DEGRADED",
            decision=candidates[0]["bias"] if candidates else "NO_TRADE",
            confidence=70.0 if candidates else None,
            evidence=ev,
            payload={"candidates": candidates, "rejected": rejected},
        )
