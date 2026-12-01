"""
Agents 5-7: Technical Analyst, Options Intelligence, and Breakout & Momentum.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from agents.base_agent import BaseTradingAgent
from agents.mtf_quant_engine import compute_atr, compute_fibonacci_levels, evaluate_100pt_mtf_setup
from agents.schemas import AgentInput, AgentOutput, EvidenceItem


class TechnicalAnalystAgent(BaseTradingAgent):
    """Agent 5: 1H/15M/5M MTF technical analysis + transparent 100-point scoring."""

    agent_id = "technical_analyst"
    agent_name = "Technical Analyst Agent"
    allowed_tools = frozenset({"read_quote", "read_candles"})
    timeout_sec = 6.0

    def __init__(
        self,
        bus: Any = None,
        db: Any = None,
        quote_resolver: Optional[Callable[[str], Dict[str, Any]]] = None,
        chart_resolver: Optional[Callable[..., List[Dict[str, Any]]]] = None,
    ):
        super().__init__(bus=bus, db=db)
        self.quote_resolver = quote_resolver
        self.chart_resolver = chart_resolver

    def _execute(self, inp: AgentInput) -> AgentOutput:
        sym = (inp.symbol or "RELIANCE").upper()
        if not self.quote_resolver or not self.chart_resolver:
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=["TechnicalAnalystAgent missing quote_resolver or chart_resolver."],
            )

        quote = self.use_tool("read_quote", self.quote_resolver, sym)
        if not self.validate_quote(quote):
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=[f"Stale or missing live quote for {sym}."],
            )

        c1h = self.use_tool("read_candles", self.chart_resolver, sym, "1h", "5d") or []
        c15m = self.use_tool("read_candles", self.chart_resolver, sym, "15m", "5d") or []
        c5m = self.use_tool("read_candles", self.chart_resolver, sym, "5m", "1d") or []

        if not self.validate_candles(c15m, min_count=20):
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=[f"Insufficient 15m candles for {sym}."],
            )

        live_price = float(quote["lastPrice"])
        mtf = evaluate_100pt_mtf_setup(
            candles_1h=c1h,
            candles_15m=c15m,
            candles_5m=c5m,
            live_price=live_price,
            options_data=inp.context.get("options_data"),
        )
        sb = mtf["score_breakdown"]
        ind = mtf["indicators"]
        ev = [
            EvidenceItem(metric="100-Pt Score", value=sb.total_score, source="mtf_quant_engine"),
            EvidenceItem(metric="15m EMA 9/21", value=f"{ind.get('ema9_15m')} / {ind.get('ema21_15m')}", source="15m_candles"),
            EvidenceItem(metric="15m RSI / MACD Hist", value=f"{ind.get('rsi14_15m')} / {ind.get('macd_hist')}", source="15m_candles"),
            EvidenceItem(metric="Supertrend 15m", value=ind.get("supertrend_15m"), source="15m_candles"),
        ]
        freshness = round(max(0.0, time.time() - float(quote.get("fetched_at") or time.time())), 2)
        return self.build_output(
            inp=inp,
            status="OK",
            decision=mtf["decision"],
            confidence=float(sb.total_score),
            evidence=ev,
            score_breakdown=sb,
            data_freshness_sec=freshness,
            payload={"live_price": live_price, "indicators": ind},
        )


class OptionsIntelligenceAgent(BaseTradingAgent):
    """Agent 6: Analyzes Option Chain OI, PCR, IV, and liquidity for F&O setups."""

    agent_id = "options_intelligence"
    agent_name = "Options Intelligence Agent"
    allowed_tools = frozenset({"read_option_quote"})
    timeout_sec = 6.0

    def __init__(
        self,
        bus: Any = None,
        db: Any = None,
        option_quote_resolver: Optional[Callable[..., Dict[str, Any]]] = None,
    ):
        super().__init__(bus=bus, db=db)
        self.option_quote_resolver = option_quote_resolver

    def _execute(self, inp: AgentInput) -> AgentOutput:
        sym = (inp.symbol or "NIFTY 50").upper()
        strike = inp.context.get("strike")
        opt_type = inp.context.get("option_type", "CE")

        if not self.option_quote_resolver:
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="HOLD",
                confidence=None,
                warnings=["Option quote resolver not attached."],
            )

        oq = self.use_tool("read_option_quote", self.option_quote_resolver, sym, strike, opt_type)
        if not self.validate_quote(oq):
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=[f"Option quote missing or stale for {sym}."],
            )

        pcr = float(oq.get("pcr") or 1.0)
        oi = int(oq.get("oi") or 0)
        iv = float(oq.get("iv") or 0.0)
        decision = "BUY" if pcr >= 1.1 else ("SELL" if pcr <= 0.8 else "HOLD")
        conf = round(min(92.0, 55.0 + abs(pcr - 1.0) * 40.0), 1)

        ev = [
            EvidenceItem(metric="Option LTP", value=oq["lastPrice"], source=str(oq.get("source", "NSE"))),
            EvidenceItem(metric="PCR", value=pcr, source="option_chain"),
            EvidenceItem(metric="Open Interest", value=oi, source="option_chain"),
        ]
        return self.build_output(
            inp=inp,
            status="OK",
            decision=decision,
            confidence=conf,
            evidence=ev,
            payload={"pcr": pcr, "oi": oi, "iv": iv, "option_ltp": float(oq["lastPrice"])},
        )


class BreakoutMomentumAgent(BaseTradingAgent):
    """Agent 7: Evaluates S/R breakout, retest, volume surge, and ATR extension."""

    agent_id = "breakout_momentum"
    agent_name = "Breakout and Momentum Agent"
    allowed_tools = frozenset({"read_quote", "read_candles"})
    timeout_sec = 5.0

    def __init__(
        self,
        bus: Any = None,
        db: Any = None,
        quote_resolver: Optional[Callable[[str], Dict[str, Any]]] = None,
        chart_resolver: Optional[Callable[..., List[Dict[str, Any]]]] = None,
    ):
        super().__init__(bus=bus, db=db)
        self.quote_resolver = quote_resolver
        self.chart_resolver = chart_resolver

    def _execute(self, inp: AgentInput) -> AgentOutput:
        sym = (inp.symbol or "RELIANCE").upper()
        if not self.quote_resolver or not self.chart_resolver:
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=["BreakoutMomentumAgent missing resolvers."],
            )

        q = self.use_tool("read_quote", self.quote_resolver, sym)
        c15m = self.use_tool("read_candles", self.chart_resolver, sym, "15m", "5d") or []
        if not self.validate_quote(q) or not self.validate_candles(c15m, min_count=20):
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=[f"Incomplete quote/candles for breakout check on {sym}."],
            )

        ltp = float(q["lastPrice"])
        atr = max(compute_atr(c15m, 14), ltp * 0.002)
        fib = compute_fibonacci_levels(c15m, lookback=25)
        recent_high = max(float(c["h"]) for c in c15m[-10:-1])
        recent_low = min(float(c["l"]) for c in c15m[-10:-1])

        vols = [float(c.get("v") or 0.0) for c in c15m[-15:-1]]
        avg_v = sum(vols) / max(len(vols), 1)
        rel_vol = round(float(c15m[-1].get("v") or 0.0) / max(avg_v, 1.0), 2) if avg_v > 0 else 1.0

        if ltp > recent_high and rel_vol >= 1.0:
            decision = "BUY"
            setup_type = "BREAKOUT_LONG"
            conf = round(min(92.0, 62.0 + rel_vol * 12.0), 1)
        elif ltp < recent_low and rel_vol >= 1.0:
            decision = "SELL"
            setup_type = "BREAKDOWN_SHORT"
            conf = round(min(92.0, 62.0 + rel_vol * 12.0), 1)
        else:
            decision = "HOLD"
            setup_type = "RANGE_CONSOLIDATION"
            conf = 50.0

        ev = [
            EvidenceItem(metric="Breakout Range", value=f"{recent_low} - {recent_high}", source="15m_candles"),
            EvidenceItem(metric="Relative Volume", value=rel_vol, source="15m_candles"),
            EvidenceItem(metric="ATR(14)", value=round(atr, 2), source="15m_candles"),
        ]
        return self.build_output(
            inp=inp,
            status="OK",
            decision=decision,
            confidence=conf,
            evidence=ev,
            payload={"setup_type": setup_type, "rel_volume": rel_vol, "atr": round(atr, 2), "fibonacci": fib},
        )
