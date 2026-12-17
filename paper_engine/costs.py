"""PaperTradeCostModel — split out of fingroww_paper_engine.py.

Module-level helpers/state are reached through `_core` at call time so that
`patch("fingroww_paper_engine.<name>")` in tests keeps working. Import the class
from fingroww_paper_engine (the public entry point), not from here.
"""

import random


class PaperTradeCostModel:
    """Calculates realistic Indian brokerage, STT, turnover charges, and slippage."""
    
    @classmethod
    def calculate_charges(cls, instrument_type, side, price, quantity, is_delivery=False):
        turnover = price * quantity
        if turnover <= 0:
            return {"brokerage": 0.0, "stt": 0.0, "exchange_txn": 0.0, "sebi": 0.0, "stamp_duty": 0.0, "gst": 0.0, "dp_charges": 0.0, "total": 0.0}

        # 1. Brokerage
        if instrument_type == "EQUITY":
            if is_delivery:
                # Standard Indian discount brokers (Zerodha/Groww) offer 0 brokerage on delivery
                brokerage = 0.0
            else:
                # 0.03% or ₹20 whichever is lower (Intraday MIS)
                brokerage = min(20.0, round(turnover * 0.0003, 2))
        else: # Futures or Options
            brokerage = 20.0 # flat ₹20 per executed order

        # 2. STT / CTT
        stt = 0.0
        if instrument_type == "EQUITY":
            if is_delivery:
                # Cash Delivery STT: 0.1% on Buy AND 0.1% on Sell
                stt = round(turnover * 0.001, 2)
            else:
                # Intraday MIS STT: 0.025% on Sell only
                stt = round(turnover * 0.00025, 2) if side == "SELL" else 0.0
        elif "FUTURE" in instrument_type:
            stt = round(turnover * 0.000125, 2) if side == "SELL" else 0.0 # 0.0125% on sell
        elif "OPTION" in instrument_type:
            stt = round(turnover * 0.000625, 2) if side == "SELL" else 0.0 # 0.0625% on sell of premium

        # 3. Exchange Turnover Charges (NSE: ~0.00325% on equity, ~0.0019% futures, ~0.05% options premium)
        if "OPTION" in instrument_type:
            exchange_txn = round(turnover * 0.0005, 2)
        elif "FUTURE" in instrument_type:
            exchange_txn = round(turnover * 0.000019, 2)
        else:
            exchange_txn = round(turnover * 0.0000325, 2)

        # 4. SEBI turnover fee (₹10 per crore = 0.0001%)
        sebi = round(turnover * 0.000001, 2)

        # 5. Stamp duty (on buy side only)
        stamp_duty = 0.0
        if side == "BUY":
            if instrument_type == "EQUITY":
                stamp_duty = round(turnover * (0.00015 if is_delivery else 0.00003), 2)
            elif "FUTURE" in instrument_type:
                stamp_duty = round(turnover * 0.00002, 2)
            elif "OPTION" in instrument_type:
                stamp_duty = round(turnover * 0.00003, 2)

        # 6. DP Charges (on delivery sell only: ₹15.93 flat per company debit)
        dp_charges = 15.93 if (instrument_type == "EQUITY" and is_delivery and side == "SELL") else 0.0

        # 7. GST: 18% on (Brokerage + Exchange Txn + SEBI)
        taxable_services = brokerage + exchange_txn + sebi
        gst = round(taxable_services * 0.18, 2)

        total_charges = round(brokerage + stt + exchange_txn + sebi + stamp_duty + gst + dp_charges, 2)
        return {
            "brokerage": brokerage,
            "stt": stt,
            "exchange_txn": exchange_txn,
            "sebi": sebi,
            "stamp_duty": stamp_duty,
            "gst": gst,
            "dp_charges": dp_charges,
            "total": total_charges,
        }

    @classmethod
    def apply_slippage(cls, price, side, instrument_type):
        """Simulates realistic market order slippage (0.02% - 0.04%)."""
        is_opt = "OPTION" in instrument_type
        slippage_pct = random.uniform(0.0005, 0.0015) if is_opt else random.uniform(0.0002, 0.0004)
        if side == "BUY":
            return round(price * (1.0 + slippage_pct), 2)
        else:
            return round(price * (1.0 - slippage_pct), 2)
