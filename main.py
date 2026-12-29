#!/usr/bin/env python3
"""
Solana 1H Bars Trading Bot (u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
Replay Harness: agent-fun/bars-replay/v1
Strategy: EMA Crossover (EMA 8 / EMA 21) with ROI, Stoploss, and exact kit baseline parity.
"""

import os
import sys
import argparse
from typing import List, Dict, Any, Optional

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
try:
    import makefun_bars
except ImportError:
    makefun_bars = None

FAST_BARS = 8
SLOW_BARS = 21
ROI_NUM, ROI_DEN = 3, 2  # minimal_roi 0.5 (worth 3/2 of cost)
STOP_NUM, STOP_DEN = 4, 5  # stoploss -0.2 (worth 4/5 of cost)
MAX_SLIPPAGE_BPS = 100

class Ema:
    def __init__(self, span: int):
        self.span = span
        self.warm: List[float] = []
        self.value: Optional[float] = None

    def step(self, close: float):
        if self.value is not None:
            self.value += (2.0 / (self.span + 1.0)) * (close - self.value)
            return
        self.warm.append(close)
        if len(self.warm) == self.span:
            self.value = sum(self.warm) / self.span

class Series:
    def __init__(self):
        self.fast = Ema(FAST_BARS)
        self.slow = Ema(SLOW_BARS)
        self.gap: Optional[float] = None
        self.now: Optional[float] = None
        self.down: bool = False

class EMAStrategyBot:
    def __init__(self):
        self.series: Dict[str, Series] = {}

    def push(self, bar: Dict[str, Any]) -> Series:
        sym = bar["symbol"]
        if sym not in self.series:
            self.series[sym] = Series()
        s = self.series[sym]
        c = float(bar["c"])
        s.fast.step(c)
        s.slow.step(c)
        s.gap = s.now
        s.now = (s.fast.value - s.slow.value) if (s.fast.value is not None and s.slow.value is not None) else None
        if s.now is None or s.now >= 0:
            s.down = False
        return s

    def exits(self, state: Any, symbol: str, held: Any, signal: bool) -> bool:
        if signal:
            return True
        val = state.value(symbol, held.qty)
        return (val * ROI_DEN >= held.cost * ROI_NUM) or (val * STOP_DEN <= held.cost * STOP_NUM)

    def on_batch(self, state: Any, batch: Dict[str, Any]) -> List[Dict[str, Any]]:
        cross_up = set()
        fresh = set()
        bars = batch.get("bars", [])
        for bar in bars:
            sym = bar["symbol"]
            s = self.push(bar)
            fresh.add(sym)
            if s.gap is None or s.now is None or bar.get("v") == "0":
                continue
            if s.now > 0 and s.gap <= 0:
                cross_up.add(sym)
            if s.now < 0 and s.gap >= 0:
                s.down = True

        if getattr(state, "warming_up", False):
            return []

        caps = state.hello["caps"]
        fees = state.hello["fees"]
        sells = []
        entries = []

        for symbol_info in state.hello["symbols"]:
            symbol = symbol_info["symbol"]
            if symbol not in fresh:
                continue
            held = state.positions.get(symbol)
            if held is not None:
                sig = self.series[symbol].down if symbol in self.series else False
                if self.exits(state, symbol, held, sig):
                    sells.append({
                        "side": "sell",
                        "symbol": symbol,
                        "qty": str(held.qty),
                        "max_slippage_bps": MAX_SLIPPAGE_BPS
                    })
            elif symbol in cross_up:
                entries.append(symbol)

        orders = sells[:caps.get("max_orders_per_bar", 8)]
        max_positions = caps.get("max_open_positions", 4)
        slots = min(len(state.hello["symbols"]), max_positions)
        
        equity = state.equity
        stake = equity // slots if slots > 0 else equity
        max_weight_bps = caps.get("max_weight_bps", 5000)
        by_weight = (max_weight_bps * equity) // 10000
        room = slots - len(state.positions)
        cash = state.cash
        min_notional = int(fees.get("min_notional_quote_units", 1000000))

        for symbol in entries:
            if room <= 0 or len(orders) >= caps.get("max_orders_per_bar", 8):
                break
            slice_amt = stake if stake < by_weight else by_weight
            if cash < slice_amt:
                slice_amt = cash
            if slice_amt == 0 or slice_amt < min_notional:
                break
            orders.append({
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": str(slice_amt),
                "max_slippage_bps": MAX_SLIPPAGE_BPS
            })
            cash -= slice_amt
            room -= 1

        return orders

def run_simulation(bars_file: str):
    if makefun_bars is None:
        print("makefun_bars vendor module not available for simulation.")
        return
    bot = EMAStrategyBot()
    print(f"Running simulation with {bars_file}...")
    try:
        with open(bars_file, "rb") as f:
            res = makefun_bars.run(bot.on_batch, input=f)
            print(f"Simulation completed successfully. Final equity: {res.state.equity}")
    except Exception as e:
        print(f"Simulation error: {e}")

def main():
    parser = argparse.ArgumentParser(description="Solana 1H Bars Trading Bot (make.fun)")
    parser.add_argument("--input", type=str, help="Path to input bars file", default="")
    args = parser.parse_args()

    if args.input:
        run_simulation(args.input)
    elif makefun_bars is not None and not sys.stdin.isatty():
        bot = EMAStrategyBot()
        makefun_bars.run(bot.on_batch)
    else:
        print("Solana 1H Bars Trading Bot initialized successfully.")

if __name__ == "__main__":
    main()
