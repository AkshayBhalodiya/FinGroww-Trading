"use client";

import React, { useMemo, useState } from "react";

export interface CandlePoint {
  t: number | string;
  o: number;
  h: number;
  l: number;
  c: number;
  v?: number;
}

interface CandlestickChartProps {
  candles: CandlePoint[];
  symbol?: string;
  interval?: string;
  stopLoss?: number | null;
  targetPrice?: number | null;
  entryPrice?: number | null;
  height?: number;
}

function calcEMA(values: number[], period: number): number[] {
  if (!values.length) return [];
  const k = 2 / (period + 1);
  const ema: number[] = [values[0]];
  for (let i = 1; i < values.length; i++) {
    ema.push(values[i] * k + ema[i - 1] * (1 - k));
  }
  return ema;
}

function formatTimeLabel(t: number | string): string {
  const num = typeof t === "number" ? t : Number(t);
  if (!Number.isNaN(num) && num > 1000000000) {
    const ms = num < 1e12 ? num * 1000 : num;
    const d = new Date(ms);
    return d.toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  }
  return String(t).slice(0, 16);
}

export default function CandlestickChart({
  candles,
  symbol = "NIFTY",
  interval = "15m",
  stopLoss,
  targetPrice,
  entryPrice,
  height = 340,
}: CandlestickChartProps) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const visible = useMemo(() => {
    if (!Array.isArray(candles)) return [];
    return candles.slice(-72).filter(
      (c) =>
        typeof c.o === "number" &&
        typeof c.h === "number" &&
        typeof c.l === "number" &&
        typeof c.c === "number"
    );
  }, [candles]);

  const width = 920;
  const padLeft = 14;
  const padRight = 76;
  const padTop = 20;
  const padBottom = 34;
  const chartW = width - padLeft - padRight;
  const chartH = height - padTop - padBottom;

  const stats = useMemo(() => {
    if (!visible.length) return null;
    const closes = visible.map((c) => c.c);
    const ema9 = calcEMA(closes, 9);
    const ema21 = calcEMA(closes, 21);

    let minP = Math.min(...visible.map((c) => c.l));
    let maxP = Math.max(...visible.map((c) => c.h));

    if (typeof stopLoss === "number" && stopLoss > 0) {
      minP = Math.min(minP, stopLoss);
      maxP = Math.max(maxP, stopLoss);
    }
    if (typeof targetPrice === "number" && targetPrice > 0) {
      minP = Math.min(minP, targetPrice);
      maxP = Math.max(maxP, targetPrice);
    }
    if (typeof entryPrice === "number" && entryPrice > 0) {
      minP = Math.min(minP, entryPrice);
      maxP = Math.max(maxP, entryPrice);
    }

    const span = Math.max(maxP - minP, maxP * 0.002, 0.5);
    const lo = minP - span * 0.08;
    const hi = maxP + span * 0.08;
    const maxVol = Math.max(...visible.map((c) => c.v ?? 0), 1);

    return { ema9, ema21, lo, hi, maxVol };
  }, [visible, stopLoss, targetPrice, entryPrice]);

  if (!visible.length || !stats) {
    return (
      <div
        style={{
          height,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          borderRadius: 12,
          border: "1px solid var(--border-subtle)",
          background: "var(--bg-body)",
          fontSize: 13,
          color: "var(--text-dim)",
        }}
      >
        No OHLC candle data available for {symbol} ({interval}).
      </div>
    );
  }

  const yOf = (price: number) =>
    padTop + ((stats.hi - price) / (stats.hi - stats.lo)) * chartH;

  const step = chartW / visible.length;
  const bodyW = Math.max(3, Math.min(12, step * 0.62));

  const buildPath = (arr: number[]) =>
    arr
      .map((val, idx) => {
        const x = padLeft + idx * step + step / 2;
        const y = yOf(val);
        return `${idx === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");

  const activeCandle =
    hoverIdx !== null && visible[hoverIdx]
      ? visible[hoverIdx]
      : visible[visible.length - 1];

  const gridLines = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const price = stats.hi - r * (stats.hi - stats.lo);
    const y = padTop + r * chartH;
    return { price, y };
  });

  const levels = [
    { label: "Target", value: targetPrice, color: "#10b981", dash: "5 4" },
    { label: "Entry", value: entryPrice, color: "#38bdf8", dash: "4 4" },
    { label: "SL", value: stopLoss, color: "#ef4444", dash: "5 4" },
  ].filter((lv) => typeof lv.value === "number" && (lv.value as number) > 0);

  return (
    <div
      style={{
        borderRadius: 12,
        border: "1px solid var(--border-subtle)",
        background: "#070d19",
        padding: 12,
      }}
    >
      <div
        style={{
          marginBottom: 8,
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          fontSize: 12,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span style={{ fontWeight: 800, color: "#f8fafc" }}>
            {symbol} · {interval}
          </span>
          <span style={{ color: "#f59e0b", fontWeight: 700 }}>EMA 9</span>
          <span style={{ color: "#818cf8", fontWeight: 700 }}>EMA 21</span>
        </div>
        {activeCandle && (
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 12,
              fontFamily: "monospace",
              color: "#cbd5e1",
            }}
          >
            <span>{formatTimeLabel(activeCandle.t)}</span>
            <span>O: {activeCandle.o.toFixed(2)}</span>
            <span>H: {activeCandle.h.toFixed(2)}</span>
            <span>L: {activeCandle.l.toFixed(2)}</span>
            <span
              style={{
                color:
                  activeCandle.c >= activeCandle.o ? "#10b981" : "#f43f5e",
                fontWeight: 700,
              }}
            >
              C: {activeCandle.c.toFixed(2)}
            </span>
          </div>
        )}
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        style={{ width: "100%", display: "block", userSelect: "none" }}
        onMouseLeave={() => setHoverIdx(null)}
      >
        {gridLines.map((g, i) => (
          <g key={i}>
            <line
              x1={padLeft}
              x2={width - padRight}
              y1={g.y}
              y2={g.y}
              stroke="#1e293b"
              strokeDasharray="3 3"
            />
            <text
              x={width - padRight + 6}
              y={g.y + 4}
              fill="#94a3b8"
              fontSize="10"
              fontFamily="monospace"
            >
              {g.price.toFixed(2)}
            </text>
          </g>
        ))}

        {visible.map((c, idx) => {
          const xCenter = padLeft + idx * step + step / 2;
          const bull = c.c >= c.o;
          const color = bull ? "#10b981" : "#f43f5e";
          const yHigh = yOf(c.h);
          const yLow = yOf(c.l);
          const yOpen = yOf(c.o);
          const yClose = yOf(c.c);
          const bodyTop = Math.min(yOpen, yClose);
          const bodyHeight = Math.max(2, Math.abs(yClose - yOpen));
          const volH = ((c.v ?? 0) / stats.maxVol) * (chartH * 0.16);

          return (
            <g
              key={idx}
              onMouseEnter={() => setHoverIdx(idx)}
              style={{ cursor: "crosshair" }}
            >
              {volH > 0 && (
                <rect
                  x={xCenter - bodyW / 2}
                  y={padTop + chartH - volH}
                  width={bodyW}
                  height={volH}
                  fill={color}
                  opacity={0.18}
                />
              )}
              <line
                x1={xCenter}
                x2={xCenter}
                y1={yHigh}
                y2={yLow}
                stroke={color}
                strokeWidth={1.3}
              />
              <rect
                x={xCenter - bodyW / 2}
                y={bodyTop}
                width={bodyW}
                height={bodyHeight}
                fill={color}
                rx={1}
              />
              {hoverIdx === idx && (
                <line
                  x1={xCenter}
                  x2={xCenter}
                  y1={padTop}
                  y2={padTop + chartH}
                  stroke="#475569"
                  strokeDasharray="2 2"
                />
              )}
              <rect
                x={padLeft + idx * step}
                y={padTop}
                width={step}
                height={chartH}
                fill="transparent"
              />
            </g>
          );
        })}

        <path
          d={buildPath(stats.ema9)}
          fill="none"
          stroke="#f59e0b"
          strokeWidth={1.6}
        />
        <path
          d={buildPath(stats.ema21)}
          fill="none"
          stroke="#818cf8"
          strokeWidth={1.6}
        />

        {levels.map((lv) => {
          const y = yOf(lv.value as number);
          return (
            <g key={lv.label}>
              <line
                x1={padLeft}
                x2={width - padRight}
                y1={y}
                y2={y}
                stroke={lv.color}
                strokeWidth={1.3}
                strokeDasharray={lv.dash}
              />
              <rect
                x={width - padRight + 2}
                y={y - 8}
                width={70}
                height={16}
                rx={3}
                fill={lv.color}
              />
              <text
                x={width - padRight + 6}
                y={y + 3}
                fill="#020617"
                fontSize="9"
                fontWeight="bold"
                fontFamily="monospace"
              >
                {lv.label} {(lv.value as number).toFixed(1)}
              </text>
            </g>
          );
        })}

        {visible
          .filter(
            (_, idx) =>
              idx === 0 ||
              idx === Math.floor(visible.length / 2) ||
              idx === visible.length - 1
          )
          .map((c, i) => {
            const idx =
              i === 0
                ? 0
                : i === 1
                ? Math.floor(visible.length / 2)
                : visible.length - 1;
            const x = padLeft + idx * step + step / 2;
            return (
              <text
                key={idx}
                x={x}
                y={height - 10}
                textAnchor="middle"
                fill="#64748b"
                fontSize="10"
                fontFamily="monospace"
              >
                {formatTimeLabel(c.t)}
              </text>
            );
          })}
      </svg>
    </div>
  );
}
