export type InstrumentType =
  | "EQUITY"
  | "INDEX_FUTURES"
  | "INDEX_OPTIONS"
  | "STOCK_FUTURES"
  | "STOCK_OPTIONS";

export interface ChargeBreakdown {
  brokerage: number;
  stt: number;
  exchange_tx: number;
  gst: number;
  sebi: number;
  stamp: number;
  total: number;
}

export class PaperTradeCostModel {
  static applySlippage(price: number, side: "BUY" | "SELL", instrumentType: string): number {
    const slipRate = instrumentType.includes("OPTION") ? 0.0012 : 0.0005;
    const factor = side === "BUY" ? 1 + slipRate : 1 - slipRate;
    return Math.max(0.05, Number((price * factor).toFixed(2)));
  }

  static calculateCharges(
    instrumentType: string,
    side: "BUY" | "SELL",
    price: number,
    qty: number,
    isDelivery = false
  ): ChargeBreakdown {
    const turnover = Math.max(0, price * qty);
    const isOption = instrumentType.includes("OPTION");
    const isFuture = instrumentType.includes("FUTURE");

    let brokerage = 20.0;
    if (!isOption) {
      brokerage = isDelivery && instrumentType === "EQUITY"
        ? 0.0
        : Math.min(20.0, Number((turnover * 0.0003).toFixed(2)));
    }

    let stt = 0.0;
    if (instrumentType === "EQUITY") {
      stt = isDelivery ? turnover * 0.001 : side === "SELL" ? turnover * 0.00025 : 0.0;
    } else if (isFuture && side === "SELL") {
      stt = turnover * 0.0002;
    } else if (isOption && side === "SELL") {
      stt = turnover * 0.001;
    }

    const exchRate = isOption ? 0.0003503 : isFuture ? 0.0000188 : 0.0000307;
    const exchangeTx = turnover * exchRate;
    const sebi = turnover * 0.000001;
    const gst = 0.18 * (brokerage + exchangeTx + sebi);

    let stamp = 0.0;
    if (side === "BUY") {
      stamp = isDelivery && instrumentType === "EQUITY" ? turnover * 0.00015 : turnover * 0.00003;
    }

    const total = Number((brokerage + stt + exchangeTx + gst + sebi + stamp).toFixed(2));
    return {
      brokerage: Number(brokerage.toFixed(2)),
      stt: Number(stt.toFixed(2)),
      exchange_tx: Number(exchangeTx.toFixed(2)),
      gst: Number(gst.toFixed(2)),
      sebi: Number(sebi.toFixed(2)),
      stamp: Number(stamp.toFixed(2)),
      total,
    };
  }
}
