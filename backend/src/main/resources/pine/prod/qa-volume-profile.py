#!/usr/bin/env python3
"""Deterministic checks for the ICT lifecycle helper extracted from production.

The small expression adapter executes this helper's scalar subset locally; it is
NOT a Pine compiler or a TradingView feed simulator. --write-harness also emits
a Pine indicator using the exact helper for authoritative TradingView execution.
"""
from __future__ import annotations

import argparse
import math
import re
import textwrap
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

SOURCE = Path(__file__).with_name("devtrader-volume-profile.pine")
TEXT = SOURCE.read_text()
HELPER = TEXT.split("update_ict_candidate(", 1)[1].split(
    "// ----------------------------------------------------------------------------\n// Session state", 1
)[0].strip()
HELPER = "update_ict_candidate(" + HELPER


class Expression:
    """Translate only the scalar expression grammar used by the shared helper."""
    TOKEN = re.compile(r'\s*("(?:[^"\\]|\\.)*"|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[A-Za-z_]\w*|>=|<=|==|!=|[().,?:+*/%<>-])')
    PRECEDENCE = {"or": 1, "and": 2, "==": 3, "!=": 3, "<": 3,
                  ">": 3, "<=": 3, ">=": 3, "+": 4, "-": 4, "*": 5, "/": 5, "%": 5}

    def __init__(self, text):
        self.tokens = []
        pos = 0
        while pos < len(text):
            match = self.TOKEN.match(text, pos)
            if not match:
                raise ValueError(f"Unsupported Pine expression: {text[pos:]!r}")
            self.tokens.append(match[1])
            pos = match.end()
        self.i = 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self, expected=None):
        token = self.peek()
        if token is None or (expected is not None and token != expected):
            raise ValueError(f"Expected {expected}, got {token}")
        self.i += 1
        return token

    def parse(self, minimum=0):
        token = self.take()
        if token in ("not", "-", "+"):
            left = f"({token} {self.parse(6)})"
        elif token == "(":
            left = "(" + self.parse() + ")"
            self.take(")")
        else:
            left = {"true": "True", "false": "False"}.get(token, token)
            if token == "na":
                left = "is_na" if self.peek() == "(" else "None"
        while True:
            token = self.peek()
            if token == ".":
                self.take()
                left += "." + self.take()
            elif token == "(":
                self.take()
                args = []
                while self.peek() != ")":
                    args.append(self.parse())
                    if self.peek() != ",":
                        break
                    self.take()
                self.take(")")
                left += "(" + ", ".join(args) + ")"
            elif token == "?" and minimum == 0:
                self.take()
                yes = self.parse()
                self.take(":")
                no = self.parse()
                left = f"({yes} if {left} else {no})"
            elif token in self.PRECEDENCE and self.PRECEDENCE[token] >= minimum:
                op = self.take()
                right = self.parse(self.PRECEDENCE[op] + 1)
                left = f"({left} {op} {right})"
            else:
                return left

    @classmethod
    def translate(cls, text):
        if text.startswith("[") and text.endswith("]"):
            return "[" + ", ".join(cls.translate(part.strip()) for part in text[1:-1].split(",")) + "]"
        parser = cls(text)
        result = parser.parse()
        if parser.peek() is not None:
            raise ValueError(f"Unconsumed token {parser.peek()}")
        return result


def load_function(helper, globals_=None):
    signature, body = helper.split(" =>\n", 1)
    signature = re.sub(r"map<int, float>", "map", signature)
    names = []
    for arg in signature.split("(", 1)[1][:-1].split(","):
        declaration, separator, default = arg.partition("=")
        names.append(declaration.strip().split()[-1] + ("=" + Expression.translate(default.strip()) if separator else ""))
    lines = ["def adapted(" + ", ".join(names) + "):"]
    body_lines = [line for line in body.splitlines() if line.strip() and not line.strip().startswith("//")]
    for index, line in enumerate(body_lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue
        indent = line[:len(line) - len(line.lstrip())]
        if stripped.startswith("for "):
            match = re.fullmatch(r"for (\w+) = (.+) to (.+)", stripped)
            if match:
                out = f"for {match[1]} in range({Expression.translate(match[2])}, {Expression.translate(match[3])} + 1):"
            else:
                match = re.fullmatch(r"for (\w+) in (.+)", stripped)
                if not match:
                    raise ValueError(f"Unsupported loop: {stripped}")
                out = f"for {match[1]} in {Expression.translate(match[2])}:"
        elif stripped.startswith("while "):
            out = "while " + Expression.translate(stripped[6:]) + ":"
        elif stripped.startswith("else if "):
            out = "elif " + Expression.translate(stripped[8:]) + ":"
        elif stripped.startswith("if "):
            out = "if " + Expression.translate(stripped[3:]) + ":"
        elif stripped == "else":
            out = "else:"
        elif re.search(r" [+-]= ", stripped):
            left, op, right = re.split(r" ([+-]=) ", stripped, maxsplit=1)
            out = left + " " + op + " " + Expression.translate(right)
        elif " := " in stripped or " = " in stripped:
            left, right = re.split(r"\s+(?::=|=)\s+", stripped, maxsplit=1)
            left = re.sub(r"^(bool|int|float|string|LiquidityLevel|FlowZone|array<int>)\s+", "", left)
            out = left + " = " + Expression.translate(right)
        else:
            out = ("return " if index == len(body_lines) - 1 else "") + Expression.translate(stripped)
        lines.append(indent + out)
    namespace = {"is_na": lambda x: x is None or isinstance(x, float) and math.isnan(x),
                 "nz": lambda x: 0 if x is None else x,
                 "math": SimpleNamespace(max=max, min=min, floor=math.floor, ceil=math.ceil, abs=abs, avg=lambda a, b: (a + b) / 2)}
    namespace.update(globals_ or {})
    exec("\n".join(lines), namespace)
    return namespace["adapted"]


LIFECYCLE = load_function(HELPER)
PROFILE_ADD = load_function(TEXT[TEXT.index("profile_add(\n"):TEXT.index("profile_add_range(")].strip(), {"MAX_PROFILE_BINS": 2500})
PROFILE_RANGE = load_function(TEXT[TEXT.index("profile_add_range("):TEXT.index("profile_stats(")].strip(), {"profile_add": PROFILE_ADD})


def one_helper(name):
    return TEXT[TEXT.index(name + "("):].split("\n\n", 1)[0]


OBSERVED_START = load_function(one_helper("observed_session_start"))
MISSING_FLOW = load_function(one_helper("traded_flow_missing"))
ASSESSMENT = load_function(one_helper("assessment_status"))
FLOW_VALID = load_function(one_helper("classified_flow_valid"))
PRESSURE_GRADE = load_function(one_helper("pressure_grade"))
PHASE_EVIDENCE = load_function(one_helper("phase_evidence"))
PHASE_END = load_function(one_helper("phase_end"))
PRESSURE_TRANSPARENCY = load_function(one_helper("pressure_transparency"))
CANDLE_OVERLAY = load_function(one_helper("candle_overlay_enabled"))
IMBALANCE_NEARBY = load_function(one_helper("imbalance_nearby"))
IMBALANCE_LIFECYCLE = load_function(one_helper("imbalance_lifecycle"))
ZONE_CVD_STEP = load_function(one_helper("pressure_zone_cvd_step"))
ZONE_DIVERGENCE = load_function(one_helper("pressure_zone_divergence"))
VWAP_STEP = load_function(one_helper("pressure_vwap_step"))
VWAP_BIAS = load_function(one_helper("pressure_vwap_bias"))
WINDOW_STEP = load_function(one_helper("pressure_window_step"))
TRADE_BIAS = load_function(one_helper("pressure_trade_bias"))


class PressureDisplayTests(unittest.TestCase):
    def grade(self, delta, native=True, confirmed=True, rvol=2, neutral=5, directional=15, strong=45):
        return PRESSURE_GRADE(delta, native, confirmed, rvol, 1.6, neutral, directional, strong)

    def test_feed_arithmetic_checks(self):
        self.assertTrue(FLOW_VALID(80, 20, 100, 60))
        self.assertTrue(FLOW_VALID(20, 80, 100, -60))
        self.assertFalse(FLOW_VALID(80, 20, 100, -60))
        self.assertFalse(FLOW_VALID(80, 20, 90, 60))
        self.assertFalse(FLOW_VALID(-10, 110, 100, -120))

    def test_missing_and_zero_volume_never_valid(self):
        self.assertFalse(FLOW_VALID(0, 0, 0, 0))
        for index in range(4):
            args = [80, 20, 100, 60]
            args[index] = None
            self.assertFalse(FLOW_VALID(*args))

    def test_small_rounding_tolerance(self):
        self.assertTrue(FLOW_VALID(80, 20, 100.000001, 60.000001))
        self.assertFalse(FLOW_VALID(80, 20, 100.01, 60))

    def test_pressure_sign_and_strength_across_all_percentages(self):
        for delta in range(1, 101):
            with self.subTest(delta=delta):
                buy, sell = self.grade(delta), self.grade(-delta)
                self.assertEqual(buy, -sell)
                self.assertGreaterEqual(buy, 0)
                self.assertLessEqual(sell, 0)
                self.assertEqual(buy, 0 if delta < 5 else 1 if delta < 15 else 2 if delta < 45 else 3)

    def test_missing_or_estimated_source_is_neutral(self):
        for delta in [-100, -20, 20, 100]:
            self.assertEqual(self.grade(delta, native=False), 0)
        self.assertEqual(self.grade(None), 0)

    def test_open_bar_is_neutral_even_with_extreme_delta(self):
        for delta in [-100, 100]:
            self.assertEqual(self.grade(delta, confirmed=False), 0)

    def test_low_participation_never_gets_strong_colour(self):
        for rvol in [None, 0, 1.599]:
            self.assertEqual(self.grade(100, rvol=rvol), 1)
            self.assertEqual(self.grade(-100, rvol=rvol), -1)
        self.assertEqual(self.grade(100, rvol=1.6), 3)

    def test_zero_delta_neutral_even_with_zero_neutral_band(self):
        self.assertEqual(self.grade(0, neutral=0), 0)

    def test_strict_neutral_band_cannot_be_overridden_by_directional(self):
        self.assertEqual(self.grade(40, neutral=50), 0)
        self.assertEqual(self.grade(50, neutral=50), 3)

    def test_default_does_not_paint_artificial_price_segments(self):
        self.assertIn('input.string("Pressure body", "Candle colouring"', TEXT)
        self.assertEqual(TEXT.count('candleOverlayEnabled and not pressureBody and hasOrderFlowData ?'), 4)
        self.assertIn('int candleGrade = pressure_grade(deltaPercent, candleNativeReady, barstate.isconfirmed', TEXT)
        self.assertIn('bool candleNativeReady = chart.is_standard and useNative and hasOrderFlowData and pressureTotalsValid', TEXT)
        self.assertNotIn('close', one_helper('pressure_grade'))

    def test_original_layout_disables_both_replacements_and_barcolor(self):
        self.assertFalse(CANDLE_OVERLAY(True, "Original layout"))
        for mode in ["Original layout", "Pressure body", "Legacy delta fill"]:
            self.assertFalse(CANDLE_OVERLAY(False, mode))
        self.assertTrue(CANDLE_OVERLAY(True, "Pressure body"))
        self.assertTrue(CANDLE_OVERLAY(True, "Legacy delta fill"))
        self.assertIn('barcolor(candleOverlayEnabled ? color.new(priceDirectionColor, 100) : na)', TEXT)
        for field in ["open", "high", "low", "close"]:
            self.assertIn(f'candleOverlayEnabled ? {field} : na', TEXT)

    def test_custom_opacity_respects_each_grade_both_sides(self):
        for grade in range(-3, 4):
            self.assertEqual(PRESSURE_TRANSPARENCY(grade, 1, 13, 37, 59), [59, 37, 13, 1][abs(grade)])
            self.assertEqual(PRESSURE_TRANSPARENCY(grade, 0, 0, 0, 0), 0)
            self.assertEqual(PRESSURE_TRANSPARENCY(grade, 100, 100, 100, 100), 100)

    def test_candle_palette_independent_of_zone_palette(self):
        hue = next(line for line in TEXT.splitlines() if line.startswith('color pressureHue ='))
        self.assertIn('pressureBuyColorInput', hue)
        self.assertIn('pressureSellColorInput', hue)
        self.assertIn('pressureNeutralColorInput', hue)
        self.assertNotIn('positiveDeltaColorInput', hue)
        self.assertIn('pressureDirectionalOutlineInput ? color.new(pressureHue, 0) : pressureOutlineColorInput', TEXT)


class AuctionPhaseTests(unittest.TestCase):
    def evidence(self, **changes):
        args = dict(valid=True, widthAtr=2.5, efficiency=0.2, rvol=1.2,
                    lowAbsorptions=2, highAbsorptions=0, positionInRange=0.6,
                    maxWidth=3, maxEfficiency=0.3, minimumAbsorptions=2)
        args.update(changes)
        return PHASE_EVIDENCE(**args)

    def test_accumulation_requires_low_edge_absorption_and_recovery(self):
        self.assertEqual(self.evidence(), 1)
        self.assertEqual(self.evidence(lowAbsorptions=1), 0)
        self.assertEqual(self.evidence(positionInRange=0.49), 0)

    def test_distribution_is_symmetric(self):
        self.assertEqual(self.evidence(lowAbsorptions=0, highAbsorptions=2, positionInRange=0.4), -1)
        self.assertEqual(self.evidence(lowAbsorptions=0, highAbsorptions=2, positionInRange=0.51), 0)

    def test_opposing_edge_absorption_is_ambiguous(self):
        self.assertEqual(self.evidence(highAbsorptions=1), 0)
        self.assertEqual(self.evidence(highAbsorptions=3), 0)

    def test_trending_wide_or_inactive_ranges_do_not_qualify(self):
        for changes in [dict(widthAtr=3.01), dict(efficiency=0.31), dict(rvol=0.99), dict(widthAtr=0)]:
            self.assertEqual(self.evidence(**changes), 0)

    def test_incomplete_native_window_or_warmup_blocks_phase(self):
        for changes in [dict(valid=False), dict(widthAtr=None), dict(efficiency=None), dict(rvol=None)]:
            self.assertEqual(self.evidence(**changes), 0)

    def test_phase_threshold_boundaries(self):
        self.assertEqual(self.evidence(widthAtr=3, efficiency=0.3, rvol=1, positionInRange=0.5), 1)

    def test_breakout_requires_close_beyond_frozen_boundary(self):
        for close in [100, 104, 110]:
            self.assertEqual(PHASE_END(True, False, 10, 60, close, 100, 110), 0)
        self.assertEqual(PHASE_END(True, False, 10, 60, 110.01, 100, 110), 1)
        self.assertEqual(PHASE_END(True, False, 10, 60, 99.99, 100, 110), -1)

    def test_gap_reset_or_expiry_is_not_a_directional_break(self):
        self.assertEqual(PHASE_END(False, False, 10, 60, 120, 100, 110), 4)
        self.assertEqual(PHASE_END(True, True, 10, 60, 120, 100, 110), 3)
        self.assertEqual(PHASE_END(False, True, 10, 60, 120, 100, 110), 3)
        self.assertEqual(PHASE_END(True, False, 61, 60, 120, 100, 110), 3)
        self.assertEqual(PHASE_END(True, False, 60, 60, 105, 100, 110), 0)

    def test_recognition_no_backdating_and_bounded_drawings(self):
        self.assertIn('if showPhasesInput and barstate.isconfirmed', TEXT)
        self.assertIn('phaseDirection == phaseDirection[1]', TEXT)
        self.assertIn('AuctionPhase.new(phaseDirection, bar_index, phaseLow, phaseHigh)', TEXT)
        self.assertIn('bar_index - lastPhaseEnd >= phaseWindow', TEXT)
        self.assertIn('while auctionPhases.size() > phaseRetentionInput', TEXT)
        self.assertNotIn('activePhase.bottom :=', TEXT)
        self.assertNotIn('activePhase.top :=', TEXT)

    def test_source_candle_imbalance_not_projected(self):
        self.assertIn('if not localImbalance and wasActive\n                    box.set_right', TEXT)
        self.assertIn('bestBuyStackRows := currentBuyStack', TEXT)
        self.assertIn('bestSellStackRows := currentSellStack', TEXT)
        self.assertIn('label.delete(oldDrawing.tag)', TEXT)


LIQUIDITY_EVENT = load_function(one_helper("liquidity_event"))
EQUAL_POOL = load_function(one_helper("equal_pool_valid"))
LOCAL_LOCATION = load_function(one_helper("local_location_ok"))
LIQUIDITY_PRIORITY = load_function(one_helper("liquidity_priority"))
NEAREST_LIQUIDITY = load_function(one_helper("nearest_liquidity"), {"liquidity_priority": LIQUIDITY_PRIORITY})


def level(price=100., side=-1, **changes):
    values = dict(price=price, side=side, name="EQL", kind="EQ", born=10,
                  expires=10000, expiresBar=None, consumed=False)
    values.update(changes)
    return SimpleNamespace(**values)


class PineArray(list):
    def push(self, value):
        self.append(value)

    def shift(self):
        return self.pop(0)

    def size(self):
        return len(self)

    def get(self, index):
        return self[index]

    def sort(self, order=None):
        super().sort()


class DeltaPeriodScenarioTests(unittest.TestCase):
    def test_production_appends_volume_even_when_price_extremes_do_not_change(self):
        engine = TEXT.split("draw_pressure_zones() =>", 1)[1]
        append = engine.split("sameCvdPeriod := sameCvdPeriod and", 1)[1].split("            count += 1", 1)[0]
        append = textwrap.indent(textwrap.dedent("\n".join(append.splitlines()[1:])), "    ")
        aggregate = load_function("aggregate(float top, float bottom, float buys, float sells, float high, float low, float barBuy, float barSell) =>\n" + append + "\n    [top, bottom, buys, sells]")
        self.assertEqual(aggregate(110, 90, 100, 80, 105, 95, 20, 30), [110, 90, 120, 110])
        self.assertEqual(aggregate(110, 90, 100, 80, 109, 85, 20, 30), [110, 85, 120, 110])
        self.assertEqual(aggregate(110, 90, 100, 80, 115, 95, 20, 30), [115, 90, 120, 110])

    def windows(self, minutes, missing=(), start=0, period=15, end=60):
        active, previous, totals, completed = None, None, 0, []
        duration = period * 60000
        for minute in range(start, end, minutes):
            if minute in missing:
                continue
            stamp, closing = minute * 60000, (minute + minutes) * 60000
            bucket = stamp // duration * duration
            step = WINDOW_STEP(active, previous, stamp, closing, bucket, bucket + duration, period % minutes == 0, duration)
            if not step:
                active, previous, totals = None, None, 0
                continue
            if step == 1:
                active, totals = stamp, 0
            totals += minutes * 100
            previous = closing
            if closing == bucket + duration:
                completed.append((active, closing, totals))
                active, previous, totals = None, None, 0
        return completed

    def test_clock_windows_match_on_1_3_5_15_minute_charts(self):
        expected = [(i * 900000, (i + 1) * 900000, 1500) for i in range(4)]
        for minutes in (1, 3, 5, 15):
            self.assertEqual(self.windows(minutes), expected)

    def test_partial_history_and_missing_candles_cannot_form_a_full_zone(self):
        self.assertEqual(len(self.windows(1, start=7)), 3)
        self.assertEqual([w[0] for w in self.windows(1, missing=(7,))], [900000, 1800000, 2700000])
        self.assertEqual([w[0] for w in self.windows(1, missing=(14, 15))], [1800000, 2700000])

    def test_selectable_periods_conserve_volume_on_compatible_charts(self):
        for period in (1, 3, 5, 10, 15, 20, 30, 60, 120, 240):
            duration = period * 60000
            expected = [(i * duration, (i + 1) * duration, period * 100) for i in range(3)]
            for chart in (1, 3, 5, 10, 15, 30, 60):
                with self.subTest(period=period, chart=chart):
                    actual = self.windows(chart, period=period, end=period * 3)
                    self.assertEqual(actual, expected if period % chart == 0 else [])

    def test_nondefault_period_rejects_gaps_partial_history_and_short_buckets(self):
        self.assertEqual(self.windows(5, period=30, end=90, missing=(10,)), [(1800000, 3600000, 3000), (3600000, 5400000, 3000)])
        self.assertEqual(self.windows(5, period=30, end=60, start=5), [(1800000, 3600000, 3000)])
        self.assertEqual(WINDOW_STEP(None, None, 0, 60000, 0, 900000, True, 1800000), 0)

    def test_straddling_unsupported_and_truncated_windows_rejected(self):
        self.assertEqual(self.windows(2), [])
        self.assertEqual(WINDOW_STEP(None, None, 0, 1800000, 0, 900000, True), 0)
        self.assertEqual(WINDOW_STEP(None, None, 0, 60000, 0, 600000, True), 0)
        self.assertEqual(WINDOW_STEP(None, None, 0, 60000, 0, 900000, False), 0)

    def test_vwap_volume_weighting_zero_volume_and_session_reset(self):
        pv, total, valid = VWAP_STEP(999, 99, False, 100, 10, True, True)
        pv, total, valid = VWAP_STEP(pv, total, valid, 110, 30, False, False)
        self.assertEqual(pv / total, 107.5)
        self.assertTrue(valid)
        self.assertEqual(VWAP_STEP(pv, total, valid, 500, 0, False, False), [pv, total, True])
        self.assertEqual(VWAP_STEP(pv, total, valid, 200, 5, True, True), [1000, 5, True])

    def test_missing_volume_and_partial_open_stay_invalid_until_reset(self):
        for vol, reset, observed in ((None, False, True), (-1, False, True), (10, True, False)):
            pv, total, valid = VWAP_STEP(1000, 10, True, 100, vol, reset, observed)
            self.assertFalse(valid)
            self.assertFalse(VWAP_STEP(pv, total, valid, 101, 10, False, False)[2])

    def test_session_open_is_observed_across_a_no_quote_interval(self):
        observed = OBSERVED_START(900000, 840000, 960000, False)
        self.assertTrue(VWAP_STEP(0, 0, False, 100, 10, True, observed)[2])
        self.assertFalse(VWAP_STEP(0, 0, False, 100, 10, True, OBSERVED_START(900000, None, 960000, True))[2])

    def test_vwap_requires_price_and_one_hour_slope_alignment(self):
        self.assertEqual(VWAP_BIAS(105, 100, 98, .2), 1)
        self.assertEqual(VWAP_BIAS(95, 100, 102, .2), -1)
        self.assertEqual(VWAP_BIAS(95, 100, 98, .2), 0)
        self.assertEqual(VWAP_BIAS(105, 100, 100, .2), 0)
        self.assertEqual(VWAP_BIAS(100, 100, 98, .2), 0)
        self.assertEqual(VWAP_BIAS(105, 100, None, .2), 9)

    def test_scenario_symmetry_and_two_of_three_rule(self):
        self.assertEqual(TRADE_BIAS(1, 10, -2, 15, 8, 10, True, 5), 1)
        self.assertEqual(TRADE_BIAS(-1, -10, 2, -15, -8, -10, True, 5), -1)
        self.assertEqual(TRADE_BIAS(1, 4, 4, 15, 8, 10, True, 5), 2)

    def test_combined_volume_latest_pressure_and_price_progress_must_agree(self):
        # Two small positive windows cannot overrule one large negative window.
        for values in ((10, -60, 10, -40, 10), (10, 10, -2, 8, 10), (10, 10, 10, 10, -1)):
            self.assertEqual(TRADE_BIAS(1, *values, True, 5), 2)
        self.assertEqual(TRADE_BIAS(0, 10, 10, 10, 10, 10, True, 5), 0)

    def test_missing_zero_volume_and_nonconsecutive_context_never_qualify(self):
        self.assertEqual(TRADE_BIAS(1, 10, None, 10, 10, 10, True, 5), 9)
        self.assertEqual(TRADE_BIAS(1, 10, 10, 10, None, 10, True, 5), 9)
        self.assertEqual(TRADE_BIAS(1, 10, 10, 10, 10, 10, False, 5), 9)
        self.assertEqual(TRADE_BIAS(9, 10, 10, 10, 10, 10, True, 5), 9)

    def test_production_freezes_badges_and_excludes_live_and_cross_session_zones(self):
        engine = TEXT.split("draw_pressure_zones() =>", 1)[1].split("\nif showPressureZonesInput", 1)[0]
        self.assertIn("if time_close == bucketEnd", engine)
        self.assertIn("pressureVwapClose == time_close", engine)
        self.assertIn("first.knownAt == middle.started and middle.knownAt == latest.started", engine)
        self.assertIn("middle.sessionId == latest.sessionId", engine)
        self.assertIn("time < latest.knownAt + pressureZoneMs", engine)
        self.assertIn("math.max(3, pressureZoneLimitInput)", engine)
        self.assertNotIn("label.set_text(zone.tag", engine)
        self.assertIn('int pressureZoneLimitInput = input.int(5, "Visible delta zones"', TEXT)
        for old_row in ('"Zone response"', '"Next observation"', '"ICT · closed"'):
            self.assertNotIn(old_row, TEXT)


class PressureZoneDivergenceTests(unittest.TestCase):
    def test_opposing_price_and_delta_report_price_direction(self):
        self.assertEqual(ZONE_DIVERGENCE(27, -8), -1)
        self.assertEqual(ZONE_DIVERGENCE(-27, 8), 1)
        self.assertEqual(ZONE_DIVERGENCE(0.01, -0.01), -1)
        self.assertEqual(ZONE_DIVERGENCE(-0.01, 0.01), 1)

    def test_alignment_flat_price_and_zero_delta_do_not_diverge(self):
        for delta, move in ((27, 8), (-27, -8), (0, 8), (0, -8), (27, 0), (-27, 0), (0, 0)):
            with self.subTest(delta=delta, move=move):
                self.assertEqual(ZONE_DIVERGENCE(delta, move), 0)

    def test_missing_data_never_fabricates_divergence(self):
        for delta, move in ((None, 8), (27, None), (None, None), (float("nan"), -8)):
            self.assertEqual(ZONE_DIVERGENCE(delta, move), 0)

    def test_label_preserves_delta_without_divergence_words(self):
        render = load_function(one_helper("pressure_zone_label"), {
            "format_percent": lambda value: f"{value:+.1f}%"})
        for percent, delta, move, expected in ((3.4, 27, -8, "Δ +3.4%"),
                                               (-3.4, -27, 8, "Δ -3.4%"),
                                               (3.4, 27, 8, "Δ +3.4%"),
                                               (None, None, -8, "Δ N/A")):
            self.assertEqual(render(SimpleNamespace(percent=percent, delta=delta, move=move)), expected)

    def test_badge_colour_uses_divergence_not_delta_sign(self):
        colour = load_function(one_helper("pressure_zone_label_color"), {
            "pressure_zone_divergence": ZONE_DIVERGENCE,
            "color": SimpleNamespace(green="green", red="red"), "pressureZoneTextColorInput": "default"})
        for delta, move, expected in ((27, -8, "red"), (-27, 8, "green"), (27, 8, "default"), (-27, -8, "default"), (0, 8, "default"), (27, 0, "default"), (None, 8, "default")):
            self.assertEqual(colour(delta, move), expected)


class ConfirmedDirectionalBiasTests(unittest.TestCase):
    def test_same_timeframe_switches_only_at_confirmed_close(self):
        # Execute the actual selection block with scalar stand-ins for series values.
        block = TEXT.split('if sameBiasTimeframe and barstate.isconfirmed\n', 1)[1].split('bool directionalBiasSupported', 1)[0]
        block = block.replace('chartBiasEma[biasSlopeLookbackInput]', 'chartEarlierEma')
        fn = load_function('select_bias(bool sameBiasTimeframe, bool confirmed, float biasClose, float biasEma, float biasEarlierEma, int biasClosedAt, float close, float chartBiasEma, float chartEarlierEma, int time_close) =>\n    if sameBiasTimeframe and confirmed\n' + ''.join('    ' + line + '\n' for line in block.splitlines()) + '    directional_bias(biasClose, biasEma, biasEarlierEma)', {'directional_bias': load_function(one_helper('directional_bias'))})
        # Previously SHORT. The just-closed bar crosses above and makes bias LONG.
        args = [99, 100, 101, 1, 102, 101, 100, 2]
        self.assertEqual(fn(True, True, *args), 1)
        self.assertEqual(fn(True, False, *args), -1)
        self.assertEqual(fn(False, True, *args), -1)
        # Symmetric new SHORT; a still-falling EMA after a bullish cross is neutral.
        self.assertEqual(fn(True, True, 101, 100, 99, 1, 98, 99, 100, 2), -1)
        self.assertEqual(fn(True, True, 99, 100, 101, 1, 102, 101, 102, 2), 0)
        self.assertIn('sameBiasTimeframe = chart.is_standard and chartSeconds == timeframe.in_seconds(biasTimeframeInput)', TEXT)

    def test_strict_alignment_and_unavailable_history(self):
        direction = load_function(one_helper("directional_bias"))
        for close, ema, earlier, expected in ((105, 100, 99, 1), (95, 100, 101, -1),
                                              (95, 100, 99, 0), (105, 100, 101, 0),
                                              (100, 100, 99, 0), (105, 100, 100, 0),
                                              (None, 100, 99, 9), (105, None, 99, 9),
                                              (105, 100, None, 9)):
            self.assertEqual(direction(close, ema, earlier), expected)

    def test_configurable_offsets_are_inside_bias_request_not_chart_history(self):
        request = next(line for line in TEXT.splitlines() if line.startswith("[biasClose,"))
        self.assertIn('biasTimeframeInput, [close[1], ta.ema(close, biasEmaLengthInput)[1], ta.ema(close, biasEmaLengthInput)[1 + biasSlopeLookbackInput], time_close[1]]', request)
        self.assertIn("lookahead = barmerge.lookahead_on", request)
        self.assertIn("chartSeconds <= timeframe.in_seconds(biasTimeframeInput)", TEXT)


class PressureZoneCvdTests(unittest.TestCase):
    def test_cvd_preserves_negative_change_above_zero(self):
        self.assertEqual(ZONE_CVD_STEP(130, -119, True), 11)
        self.assertEqual(ZONE_CVD_STEP(11, 0, True), 11)

    def test_cvd_gap_stays_unavailable_until_explicit_reset(self):
        missing = ZONE_CVD_STEP(130, None, True)
        self.assertIsNone(missing)
        self.assertIsNone(ZONE_CVD_STEP(missing, 25, True))
        self.assertIsNone(ZONE_CVD_STEP(0, 25, False))
        self.assertEqual(ZONE_CVD_STEP(0, 25, True), 25)


class ImbalanceDisplayTests(unittest.TestCase):
    def nearby(self, side=1, bottom=101, top=105, prior_side=1, prior_bottom=100, prior_top=104, age=1, window=10, gap=0):
        return IMBALANCE_NEARBY(side, bottom, top, prior_side, prior_bottom, prior_top, age, window, gap)

    def state(self, state=0, side=1, bar=11, high=108, low=105, close=106, reset=False, active=True, expiry=60):
        return IMBALANCE_LIFECYCLE(state, side, 100, 104, 10, bar, high, low, close, reset, active, expiry)

    def test_same_side_overlap_and_adjacent_band_suppression(self):
        self.assertTrue(self.nearby())
        self.assertTrue(self.nearby(bottom=104.25, top=108, gap=0.25))
        self.assertFalse(self.nearby(bottom=104.26, top=108, gap=0.25))

    def test_opposing_stacks_never_grouped(self):
        self.assertFalse(self.nearby(prior_side=-1))
        self.assertFalse(self.nearby(side=-1))
        self.assertTrue(self.nearby(side=-1, prior_side=-1))

    def test_repeat_window_boundary_and_future_reference(self):
        self.assertTrue(self.nearby(age=10))
        self.assertFalse(self.nearby(age=11))
        self.assertFalse(self.nearby(age=-1))

    def test_separated_and_invalid_price_bands_remain_distinct(self):
        self.assertFalse(self.nearby(bottom=120, top=124, gap=1))
        self.assertFalse(self.nearby(bottom=105, top=105))
        self.assertFalse(self.nearby(bottom=106, top=105))

    def test_proximity_symmetric_under_band_order(self):
        for bottom in range(95, 110):
            self.assertEqual(self.nearby(bottom=bottom, top=bottom+3, gap=0.5),
                             self.nearby(bottom=100, top=104, prior_bottom=bottom, prior_top=bottom+3, gap=0.5))

    def test_creation_bar_not_tested_then_later_touch(self):
        self.assertEqual(self.state(bar=10, high=104, low=100, close=102), 0)
        self.assertEqual(self.state(low=104), 1)
        self.assertEqual(self.state(), 0)

    def test_close_breach_invalidates_both_directions(self):
        self.assertEqual(self.state(low=99, close=99), 2)
        self.assertEqual(self.state(side=-1, close=105), 2)
        self.assertEqual(self.state(low=99, close=101), 1)

    def test_terminal_states_do_not_revive(self):
        for state in [2, 3]:
            self.assertEqual(self.state(state=state, low=100, close=102), state)

    def test_session_and_age_expiry(self):
        self.assertEqual(self.state(reset=True), 3)
        self.assertEqual(self.state(active=False), 3)
        self.assertEqual(self.state(bar=70), 0)
        self.assertEqual(self.state(bar=71), 3)

    def test_display_eviction_preserves_analytical_zone(self):
        deleted = []
        retain = load_function(one_helper('retain_imbalance_drawing'), {
            'box': SimpleNamespace(delete=lambda obj: deleted.append(obj)),
            'label': SimpleNamespace(delete=lambda obj: deleted.append(obj))})
        raw = [SimpleNamespace(direction=1, born=i, bottom=100, top=104, state=0, drawing=f'b{i}', tag=f'l{i}') for i in range(6)]
        drawings = PineArray()
        for zone in raw:
            retain(zone, drawings, 4)
        self.assertEqual(len(drawings), 4)
        self.assertEqual(deleted, ['b0', 'l0', 'b1', 'l1'])
        for zone in raw:
            self.assertEqual((zone.direction, zone.bottom, zone.top, zone.state), (1, 100, 104, 0))
        self.assertIsNone(raw[0].drawing)
        self.assertEqual(drawings[0].born, 2)

    def test_display_only_deduplication_wiring(self):
        self.assertIn('var array<FlowZone> displayedFlowZones', TEXT)
        self.assertIn('and (not cleanDisplay or sufficientParticipation)', TEXT)
        self.assertIn('                flowZones.push(zone)', TEXT)
        self.assertNotIn('nearby.bottom :=', TEXT)
        self.assertNotIn('nearby.top :=', TEXT)
        self.assertNotIn('nearby.born :=', TEXT)
        self.assertNotIn('nearby.state := 0', TEXT)


ADD_LIQUIDITY = load_function(one_helper("add_liquidity"), {
    "LiquidityLevel": SimpleNamespace(new=lambda price, side, name, kind, born, expires:
        level(price, side, name=name, kind=kind, born=born, expires=expires))})


class LiquidityTests(unittest.TestCase):
    def event(self, item, high=104, low=99, close=102, previous=101, bar=11, now=1000, penetration=1):
        return LIQUIDITY_EVENT(item, bar, now, high, low, close, previous, penetration)

    def test_low_sweep_requires_reclaim(self):
        item = level()
        self.assertEqual(self.event(item), 1)
        self.assertTrue(item.consumed)
        item = level()
        self.assertEqual(self.event(item, close=99), 0)
        self.assertTrue(item.consumed)

    def test_high_sweep_is_symmetric(self):
        item = level(side=1, name="EQH")
        self.assertEqual(self.event(item, high=101, low=97, close=98, previous=99), -1)
        self.assertTrue(item.consumed)

    def test_same_confirmation_bar_cannot_sweep_new_pool(self):
        item = level()
        self.assertEqual(self.event(item, bar=10), 0)
        self.assertFalse(item.consumed)
        self.assertEqual(self.event(item, bar=11), 1)

    def test_consumed_pool_cannot_fire_again(self):
        item = level()
        self.assertEqual(self.event(item), 1)
        self.assertEqual(self.event(item, bar=12), 0)

    def test_breakout_is_consumed_without_later_reclaim_signal(self):
        item = level(side=1)
        self.assertEqual(self.event(item, high=105, close=104, previous=99), 0)
        self.assertEqual(self.event(item, close=98, previous=104, bar=12), 0)

    def test_approach_from_wrong_side_is_not_a_sweep(self):
        item = level()
        self.assertEqual(self.event(item, previous=98), 0)
        self.assertTrue(item.consumed)

    def test_equal_touch_is_not_penetration(self):
        item = level()
        self.assertEqual(self.event(item, low=100), 0)
        self.assertFalse(item.consumed)

    def test_shallow_raid_consumes_but_does_not_qualify(self):
        item = level()
        self.assertEqual(self.event(item, low=99.5, penetration=1), 0)
        self.assertTrue(item.consumed)
        self.assertEqual(self.event(item, bar=12), 0)

    def test_time_expiry_boundary(self):
        self.assertEqual(self.event(level(expires=1000)), 0)
        self.assertEqual(self.event(level(expires=1001)), 1)

    def test_bar_expiry_counts_bars_not_weekend_time(self):
        self.assertEqual(self.event(level(expiresBar=11), bar=11), 1)
        self.assertEqual(self.event(level(expiresBar=11), bar=12), 0)

    def test_outside_bar_reports_both_sides_for_ambiguity_gate(self):
        self.assertEqual(self.event(level(98), high=103, low=97, close=100, previous=100), 1)
        self.assertEqual(self.event(level(102, 1), high=103, low=97, close=100, previous=100), -1)
        self.assertIn("if sweptLow and not sweptHigh", TEXT)
        self.assertIn("if sweptHigh and not sweptLow", TEXT)

    def test_eqh_tolerance_and_outer_edge(self):
        self.assertTrue(EQUAL_POOL(100, 100.5, 100.5, 0.5, 10, 3, 250, 1))
        self.assertFalse(EQUAL_POOL(100, 100.6, 100.6, 0.5, 10, 3, 250, 1))
        self.assertFalse(EQUAL_POOL(100, 100.5, 101, 0.5, 10, 3, 250, 1))

    def test_eql_rejects_intervening_lower_low(self):
        self.assertTrue(EQUAL_POOL(100, 99.5, 99.5, 0.5, 10, 3, 250, -1))
        self.assertFalse(EQUAL_POOL(100, 99.5, 99, 0.5, 10, 3, 250, -1))

    def test_equal_pool_requires_two_separated_recent_pivots(self):
        self.assertFalse(EQUAL_POOL(None, 100, 100, 0.5, 10, 3, 250, 1))
        self.assertFalse(EQUAL_POOL(100, 100, 100, 0.5, 2, 3, 250, 1))
        self.assertFalse(EQUAL_POOL(100, 100, 100, 0.5, 251, 3, 250, 1))

    def test_local_long_requires_discount_of_valid_frozen_range(self):
        self.assertTrue(LOCAL_LOCATION(1, 102, 98, 110))
        self.assertTrue(LOCAL_LOCATION(1, 104, 98, 110))
        self.assertFalse(LOCAL_LOCATION(1, 105, 98, 110))
        self.assertFalse(LOCAL_LOCATION(1, 97, 98, 110))
        self.assertFalse(LOCAL_LOCATION(1, 102, 110, 98))
        self.assertFalse(LOCAL_LOCATION(1, 102, None, 110))

    def test_local_short_requires_premium(self):
        self.assertTrue(LOCAL_LOCATION(-1, 106, 110, 98))
        self.assertFalse(LOCAL_LOCATION(-1, 103, 110, 98))
        self.assertFalse(LOCAL_LOCATION(-1, 111, 110, 98))

    def test_target_selects_nearest_not_best_r(self):
        near, far = level(110, 1), level(130, 1)
        self.assertIs(NEAREST_LIQUIDITY([far, near], 1, 105, 11, 1000), near)
        near, far = level(90), level(70)
        self.assertIs(NEAREST_LIQUIDITY([far, near], -1, 95, 11, 1000), near)

    def test_target_excludes_daily_open_used_expired_and_same_bar(self):
        excluded = [level(110, 1, consumed=True), level(111, 1, expires=1000),
                    level(112, 1, born=11), level(113, 1, kind="Daily open"),
                    level(114, 1, expiresBar=10), level(115, -1)]
        self.assertIsNone(NEAREST_LIQUIDITY(excluded, 1, 105, 11, 1000))

    def test_target_must_be_beyond_entire_confirmation_bar(self):
        self.assertIsNone(NEAREST_LIQUIDITY([level(105, 1)], 1, 105, 11, 1000))
        self.assertIsNone(NEAREST_LIQUIDITY([level(104, 1)], 1, 105, 11, 1000))

    def test_coincident_targets_prefer_named_pool(self):
        swing, eq = level(110, 1, kind="Swing"), level(110, 1, kind="EQ")
        self.assertIs(NEAREST_LIQUIDITY([swing, eq], 1, 105, 11, 1000), eq)

    def test_registry_bounded_and_preserves_newest(self):
        registry = PineArray()
        for i in range(100):
            ADD_LIQUIDITY(registry, i, 1, "H", "Swing", i, 10000, i + 250)
        self.assertEqual(len(registry), 80)
        self.assertEqual(registry[0].price, 20)
        self.assertEqual(registry[-1].expiresBar, 349)
        ADD_LIQUIDITY(registry, None, 1, "H", "Swing", 101, 10000, 351)
        self.assertEqual(len(registry), 80)

    def test_references_freeze_at_break_and_candidate(self):
        for wiring in ["bullBreakName := bullSweepName", "bearBreakName := bearSweepName",
                       "bullBreakStructure := bullMssLevel", "ict.sweepName := ictModeInput",
                       'ict.targetName := ictTargetInput', 'ict.locationAvailable := localLocation ?']:
            self.assertIn(wiring, TEXT)
        self.assertLess(TEXT.index("bool sweptLow ="), TEXT.index("if combinedLiquidity and liqEqualInput and equal_pool_valid"))

    @staticmethod
    def publisher(now=2000, mode="Combined liquidity"):
        return load_function(one_helper("publish_liquidity_session"), {
            "time": now, "bar_index": 20, "ictSweepInput": mode,
            "str": SimpleNamespace(format_time=lambda *args: "30 Oct"),
            "add_liquidity": ADD_LIQUIDITY})

    @staticmethod
    def session(**changes):
        values = dict(anchor=1000, ending=2000, hi=110., lo=90., complete=True,
                      published=False, status="Building")
        values.update(changes)
        return SimpleNamespace(**values)

    def test_completed_session_publishes_once_with_both_names(self):
        registry, session = PineArray(), self.session()
        publish = self.publisher()
        publish(session, registry, "Asia", "Etc/UTC", 5000, "Session")
        publish(session, registry, "Asia", "Etc/UTC", 5000, "Session")
        self.assertEqual(len(registry), 2)
        self.assertEqual([x.name for x in registry], ["Asia 30 Oct H", "Asia 30 Oct L"])
        self.assertEqual(registry[0].expires, 7000)

    def test_partial_session_never_publishes_reference(self):
        registry, session = PineArray(), self.session(complete=False)
        self.publisher()(session, registry, "Asia", "Etc/UTC", 5000, "Session")
        self.assertEqual(len(registry), 0)
        self.assertEqual(session.status, "Incomplete / misaligned range excluded")

    def test_final_session_candle_cannot_sweep_its_own_high(self):
        registry, session = PineArray(), self.session()
        self.publisher(now=1999)(session, registry, "Asia", "Etc/UTC", 5000, "Session")
        self.assertEqual(registry[0].born, 20)
        self.assertEqual(self.event(registry[0], high=111, low=100, close=105, previous=105, bar=20, now=1999), 0)
        self.assertEqual(self.event(registry[0], high=111, low=100, close=105, previous=105, bar=21, now=2000), -1)

    def test_gap_after_session_end_can_raid_already_closed_range(self):
        registry, session = PineArray(), self.session()
        self.publisher(now=2100)(session, registry, "Asia", "Etc/UTC", 5000, "Session")
        self.assertEqual(registry[0].born, 19)
        self.assertEqual(self.event(registry[0], high=111, low=100, close=105, previous=105, bar=20, now=2100), -1)

    def test_old_single_session_mode_replaces_even_if_new_range_partial(self):
        old = level(kind="Prior session")
        registry, session = PineArray([old]), self.session(complete=False)
        self.publisher(mode="Previous session")(session, registry, "Prior session", "Etc/UTC", 5000, "Prior session")
        self.assertTrue(old.consumed)
        self.assertEqual(len(registry), 1)

    def test_combined_mode_retains_older_unswept_sessions(self):
        old = level(kind="Prior session")
        registry, session = PineArray([old]), self.session()
        self.publisher()(session, registry, "Prior session", "Etc/UTC", 5000, "Prior session")
        self.assertFalse(old.consumed)
        self.assertEqual(len(registry), 3)

    def test_source_defaults_and_daily_open_are_explicit(self):
        self.assertIn('input.string("Combined liquidity", "Reversal sweep reference"', TEXT)
        self.assertIn('input.string("Context only", "Daily open role"', TEXT)
        self.assertIn('combinedLiquidity and liqDailyOpenInput == "Reclaim trigger" and openingObserved', TEXT)
        self.assertIn('time_close[1] <= liquidityDay', TEXT)
        row_names = re.search(r'array<string> rowNames = str.split\("([^"]+)"', TEXT).group(1).split("|")
        self.assertEqual(row_names[12], "Daily open")
        self.assertIn('rowStates.push(workflowDailyState)\n        rowReasons.push(workflowDailyReason)', TEXT)

    def test_session_ranges_require_observed_aligned_completion(self):
        self.assertIn('session.complete := observed_session_start(anchorTime, time[1], time, barstate.isfirst)', TEXT)
        self.assertIn('session.complete := session.complete and openTime == time and closeTime == time_close', TEXT)
        self.assertIn('if session.complete and not na(session.hi)', TEXT)
        self.assertIn('if time_close >= session.ending', TEXT)
        self.assertIn('newPressureSession and (level.kind == "Swing" or level.kind == "EQ")', TEXT)


class WorkflowTests(unittest.TestCase):
    def test_exact_open_after_prior_history(self):
        self.assertTrue(OBSERVED_START(100, 99, 100, False))

    def test_closed_market_does_not_need_midnight_bar(self):
        self.assertTrue(OBSERVED_START(100, 90, 110, False))

    def test_first_loaded_period_remains_partial(self):
        self.assertFalse(OBSERVED_START(100, None, 110, True))
        self.assertFalse(OBSERVED_START(100, None, 100, True))

    def test_history_starting_inside_period_is_not_complete(self):
        self.assertFalse(OBSERVED_START(100, 105, 110, False))
        self.assertFalse(OBSERVED_START(100, 90, 95, False))

    def test_zero_volume_is_not_a_traded_data_gap(self):
        self.assertFalse(MISSING_FLOW(False, 0))
        self.assertFalse(MISSING_FLOW(True, 100))
        self.assertTrue(MISSING_FLOW(False, 100))
        self.assertTrue(MISSING_FLOW(False, None))

    def test_unavailable_is_not_failed(self):
        self.assertEqual(ASSESSMENT(True, False, True, False), "Unavailable")
        self.assertEqual(ASSESSMENT(True, True, True, False), "Failed")

    def test_unassessed_is_not_passed(self):
        self.assertEqual(ASSESSMENT(True, True, False, True), "Waiting")
        self.assertEqual(ASSESSMENT(True, True, True, True), "Passed")
        self.assertEqual(ASSESSMENT(False, False, False, False), "Off")

    def test_old_results_do_not_replace_current_workflow(self):
        self.assertIn('workflowCandidate := ict.direction != 0 and (ict.active or ict.updated == bar_index)', TEXT)
        row_names = re.search(r'array<string> rowNames = str.split\("([^"]+)"', TEXT).group(1).split("|")
        self.assertEqual(row_names[11], "Last result")
        self.assertIn('rowStates.push("History")\n        rowReasons.push(lastResult)', TEXT)
        self.assertIn('if enableIctInput and barstate.isconfirmed\n    workflowBar', TEXT)
        self.assertIn('ict.locationReason := localLocation ?', TEXT)
        self.assertIn('ict.targetReason := ictTargetInput ==', TEXT)


class PineMap(dict):
    def keys(self):
        return PineArray(super().keys())

    def contains(self, key):
        return key in self

    def size(self):
        return len(self)

    def put(self, key, value):
        self[key] = value



def complete_helper(name):
    start = TEXT.index(name + "(")
    match = re.search(r"\n(?=[A-Za-z_/])", TEXT[start:])
    return TEXT[start:start + match.start()].strip()


PROFILE_STATS = load_function(complete_helper("profile_stats"), {"order": SimpleNamespace(ascending=1)})
FIXED_PUBLISH = load_function(complete_helper("fixed_publish"), {"profile_stats": PROFILE_STATS})
FIXED_INGEST = load_function(complete_helper("fixed_ingest"), {"profile_add_range": PROFILE_RANGE, "fixed_publish": FIXED_PUBLISH})


def fixed_state():
    values = {}
    fields = TEXT.split("type FixedProfile\n", 1)[1].split("\n\n", 1)[0]
    for line in fields.splitlines():
        _, name, _, default = line.strip().split()
        values[name] = eval(Expression.translate(default))
    return SimpleNamespace(**values)


class FixedMinuteProfileTests(unittest.TestCase):
    def feed(self, state, buys, sells, minute, sid=0, inside=True, pid=None, end=1440, volume=100, price=100, reset="Session only", ib=60):
        stamp = minute * 60000
        return FIXED_INGEST(state, buys, sells, stamp, stamp + 60000, price, price + 2, price - 1, price + 1, volume, sid * 60000, (sid if pid is None else pid) * 60000, inside, end * 60000, 1., 70., ib, reset)

    def test_same_closed_minutes_grouped_into_1_5_15_60_match(self):
        results = []
        for grouping in (1, 5, 15, 60):
            state, buys, sells = fixed_state(), PineMap(), PineMap()
            for group in range(-60, 3000, grouping):
                for minute in range(group, min(group + grouping, 3000)):
                    sid = minute // 1440 * 1440
                    self.feed(state, buys, sells, minute, sid=sid, end=sid + 1440, price=100 + (minute % 97) * .25, volume=1 + minute % 31)
            results.append((vars(state), dict(buys), dict(sells), PROFILE_STATS(buys, sells, 1., 70.)))
        for actual in results[1:]:
            self.assertEqual(actual, results[0])
        self.assertTrue(results[0][0]["priorComplete"])

    def test_hand_calculated_single_price_and_volume_weighted_mean(self):
        buys, sells = PineMap(), PineMap()
        PROFILE_RANGE(buys, sells, 100., 100., 1., 60., 0.)
        PROFILE_RANGE(buys, sells, 101., 101., 1., 0., 40.)
        poc, vah, val, total, maximum, mean = PROFILE_STATS(buys, sells, 1., 70.)
        self.assertEqual((poc, vah, val, total, maximum), (100., 101.5, 99.5, 100., 60.))
        self.assertAlmostEqual(mean, 100.4)

    def test_first_partial_session_does_not_become_usable(self):
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        self.feed(state, buys, sells, 50, end=60)
        self.feed(state, buys, sells, 59, end=60)
        self.assertFalse(state.priorComplete)
        self.assertFalse(state.referenceComplete)

    def test_non_aligned_session_start_inside_chart_bar(self):
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        for minute in range(0, 10):
            self.feed(state, buys, sells, minute, sid=2, inside=2 <= minute < 7, end=7)
        self.assertTrue(state.priorComplete)
        self.assertEqual(state.priorSamples, 5)
        self.assertAlmostEqual(state.priorVolume, 500)

    def test_duplicate_source_minute_never_adds_volume_twice(self):
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        self.feed(state, buys, sells, -1, inside=False)
        self.feed(state, buys, sells, 0)
        before = (vars(state).copy(), dict(buys), dict(sells))
        self.feed(state, buys, sells, 0)
        self.assertEqual(before, (vars(state), dict(buys), dict(sells)))

    def test_realtime_rollback_replay_does_not_double_count(self):
        from copy import deepcopy
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        self.feed(state, buys, sells, -1, inside=False)
        committed = deepcopy((state, buys, sells))
        for tick in range(1, 6):
            state, buys, sells = deepcopy(committed)
            for minute in range(tick):
                self.feed(state, buys, sells, minute)
            self.assertAlmostEqual(sum(buys.values()) + sum(sells.values()), tick * 100)

    def test_prior_snapshot_does_not_drift_with_next_session(self):
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        self.feed(state, buys, sells, -1, inside=False)
        for minute in range(60):
            self.feed(state, buys, sells, minute, end=60)
        snapshot = (state.priorPoc, state.priorVah, state.priorVal, state.priorVolume)
        for minute in range(1440, 1470):
            self.feed(state, buys, sells, minute, sid=1440, end=1500, price=250)
        self.assertEqual(snapshot, (state.priorPoc, state.priorVah, state.priorVal, state.priorVolume))

    def test_missing_volume_invalidates_profile_and_vwap(self):
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        self.feed(state, buys, sells, -1, inside=False)
        self.feed(state, buys, sells, 0, end=3)
        self.feed(state, buys, sells, 1, end=3, volume=None)
        self.feed(state, buys, sells, 2, end=3)
        self.assertFalse(state.priorComplete)
        self.assertFalse(state.referenceComplete)

    def test_zero_volume_is_not_missing_and_ib_freezes(self):
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        self.feed(state, buys, sells, -1, inside=False)
        self.feed(state, buys, sells, 0, volume=0, ib=2)
        self.assertFalse(state.ibReady)
        self.feed(state, buys, sells, 1, price=101, ib=2)
        self.assertTrue(state.ibReady)
        self.feed(state, buys, sells, 2, price=200, ib=2)
        self.assertEqual((state.ibHigh, state.ibLow), (103, 99))
        self.assertAlmostEqual(state.pv / state.v, (101 + 200) / 2 + 2 / 3)

    def test_calendar_daily_does_not_finalize_overnight_at_session_end(self):
        state, buys, sells = fixed_state(), PineMap(), PineMap()
        self.feed(state, buys, sells, -1, inside=False, reset="Daily")
        self.feed(state, buys, sells, 60, sid=-360, pid=0, end=120, reset="Daily")
        self.feed(state, buys, sells, 119, sid=-360, pid=0, end=120, reset="Daily")
        self.assertFalse(state.published)
        self.feed(state, buys, sells, 1080, sid=1080, pid=0, end=1560, reset="Daily")
        self.feed(state, buys, sells, 1440, sid=1080, pid=1440, end=1560, reset="Daily")
        self.assertEqual(state.priorSamples, 3)
        self.assertAlmostEqual(state.priorVolume, 300)

    def test_fixed_grid_and_label_controls_are_independent(self):
        self.assertIn('sessionProfilePriceStep := fixedProfileTicksInput * syminfo.mintick', TEXT)
        self.assertIn('ticker.standard(syminfo.tickerid), "1", fixed_minute_source', TEXT)
        self.assertIn('minuteCloses.get(minuteIndex) <= timenow', TEXT)
        self.assertIn('if direction > 0 ? showBuyImbalanceLabelsInput : showSellImbalanceLabelsInput', TEXT)
        self.assertNotIn('showBuyImbalanceLabelsInput and', TEXT)


def candidate(direction=1, **changes):
    values = dict(direction=direction, born=10, active=True, state="CONDITIONS MET",
                  reason="Prequalified", bottom=100., top=104., entry=102., stop=96.,
                  target=120., firstTouch=None, zone=None, rr=3., roomOk=True)
    if direction < 0:
        values.update(stop=108., target=84.)
    values.update(changes)
    return SimpleNamespace(**values)


def step(c, **changes):
    args = dict(atBar=11, barOpen=106., barHigh=108., barLow=105., barClose=107.,
                previousClose=106., barDeltaPercent=30., newSession=False,
                inSession=True, dataAvailable=True, executionMode="Limit at FVG",
                expiryBars=12, zoneExpiryBars=60, requireImbalance=True,
                requireRoom=True, minimumR=1.5, reactionDelta=15.)
    args.update(changes)
    return LIFECYCLE(c, **args)


class LifecycleTests(unittest.TestCase):
    def test_adapter_nested_ternary_and_precedence(self):
        expr = Expression.translate('true and (false ? 1 : 2) == 2 ? "yes" : "no"')
        self.assertEqual(eval(expr), "yes")

    def test_creation_bar_cannot_be_its_own_entry(self):
        c = candidate()
        self.assertFalse(step(c, atBar=10, barLow=99.))
        self.assertTrue(c.active)

    def test_waiting_limit_does_not_consume_current_delta(self):
        c = candidate()
        step(c, barDeltaPercent=-99.)
        self.assertEqual(c.state, "CONDITIONS MET")

    def test_long_limit_touch_is_not_a_fill_claim(self):
        c = candidate()
        step(c, barLow=101., barDeltaPercent=-99.)
        self.assertEqual(c.state, "ENTRY TOUCHED")
        self.assertIn("unverified", c.reason)
        self.assertFalse(c.active)

    def test_short_limit_touch(self):
        c = candidate(-1)
        step(c, barOpen=99., barHigh=103., barLow=98., barClose=99., previousClose=99.)
        self.assertEqual(c.state, "ENTRY TOUCHED")

    def test_same_bar_stop_and_touch_never_claims_an_entry(self):
        c = candidate()
        step(c, barLow=95.)
        self.assertEqual(c.state, "INVALIDATED")
        self.assertIn("ambiguous", c.reason)

    def test_same_bar_target_and_touch_needs_review(self):
        c = candidate()
        step(c, barLow=101., barHigh=121.)
        self.assertEqual(c.state, "REVIEW")

    def test_target_before_retest_expires(self):
        c = candidate()
        step(c, barHigh=121.)
        self.assertEqual(c.state, "EXPIRED")

    def test_target_filter_can_be_disabled(self):
        c = candidate()
        step(c, barHigh=121., requireRoom=False)
        self.assertTrue(c.active)

    def test_expiry_boundary_is_inclusive(self):
        c = candidate()
        step(c, atBar=22)
        self.assertTrue(c.active)
        step(c, atBar=23)
        self.assertEqual(c.state, "EXPIRED")

    def test_new_session_expires_even_without_outside_bars(self):
        c = candidate()
        step(c, newSession=True)
        self.assertEqual(c.state, "EXPIRED")

    def test_outside_session_expires(self):
        c = candidate()
        step(c, inSession=False)
        self.assertEqual(c.state, "EXPIRED")

    def test_missing_native_withdraws_qualification(self):
        c = candidate()
        step(c, dataAvailable=False, barLow=101.)
        self.assertEqual(c.state, "INSUFFICIENT DATA")

    def test_rejected_candidate_never_promotes_after_good_retest(self):
        c = candidate(active=False, state="FILTERED")
        step(c, executionMode="Confirmed retest", barLow=101.)
        self.assertEqual(c.state, "FILTERED")

    def test_reaction_needs_a_retest(self):
        c = candidate(state="WAITING")
        self.assertFalse(step(c, executionMode="Confirmed retest"))
        self.assertIsNone(c.firstTouch)

    def test_retest_needs_directional_response(self):
        c = candidate(state="WAITING")
        self.assertFalse(step(c, executionMode="Confirmed retest", barLow=101., barDeltaPercent=-30.))
        self.assertEqual(c.firstTouch, 11)
        self.assertEqual(c.state, "WAITING")

    def test_confirmation_recalculates_R_at_close(self):
        c = candidate(state="WAITING")
        qualified = step(c, executionMode="Confirmed retest", barOpen=102., barLow=101., barClose=105.)
        self.assertTrue(qualified)
        self.assertEqual(c.entry, 105.)
        self.assertAlmostEqual(c.rr, 15 / 9)

    def test_late_confirmation_can_fail_R(self):
        c = candidate(state="WAITING")
        qualified = step(c, executionMode="Confirmed retest", barLow=101., barClose=107.)
        self.assertFalse(qualified)
        self.assertEqual(c.state, "FILTERED")
        self.assertAlmostEqual(c.rr, 13 / 11)

    def test_short_confirmation_is_symmetric(self):
        c = candidate(-1, state="WAITING")
        qualified = step(c, executionMode="Confirmed retest", barOpen=102., barHigh=103., barLow=98., barClose=99., previousClose=98., barDeltaPercent=-30.)
        self.assertTrue(qualified)
        self.assertAlmostEqual(c.rr, 15 / 9)

    def test_zone_breach_survives_display_eviction(self):
        c = candidate(zone=SimpleNamespace(bottom=103., top=104., born=9))
        step(c, barLow=101., barClose=102.)
        self.assertEqual(c.state, "INVALIDATED")

    def test_zone_filter_off_ignores_zone_breach(self):
        c = candidate(zone=SimpleNamespace(bottom=103., top=104., born=9))
        step(c, barLow=101., barClose=102., requireImbalance=False)
        self.assertEqual(c.state, "ENTRY TOUCHED")

    def test_zone_expiry(self):
        c = candidate(zone=SimpleNamespace(bottom=100., top=101., born=1))
        step(c, zoneExpiryBars=5)
        self.assertEqual(c.state, "EXPIRED")

    def test_terminal_candidate_does_not_emit_twice(self):
        c = candidate()
        step(c, barLow=101.)
        reason = c.reason
        self.assertFalse(step(c, atBar=12, barLow=95.))
        self.assertEqual(c.state, "ENTRY TOUCHED")
        self.assertEqual(c.reason, reason)

    def test_no_target_is_not_manufactured(self):
        c = candidate(target=None, state="WAITING")
        self.assertFalse(step(c, executionMode="Confirmed retest", barOpen=102., barLow=101., barClose=105.))
        self.assertEqual(c.state, "FILTERED")
        self.assertIsNone(c.rr)


class ProfileAndSessionTests(unittest.TestCase):
    def test_native_row_volume_conservation_across_grids(self):
        for bottom, top, size in [(100, 101, 1), (100.2, 100.7, 2.5), (-2, -1, 1), (0, 0.25, 0.25), (25000.1, 25001.1, 3.5)]:
            with self.subTest(bottom=bottom, size=size):
                buys, sells = PineMap(), PineMap()
                self.assertTrue(PROFILE_RANGE(buys, sells, bottom, top, size, 73., 27.))
                self.assertAlmostEqual(sum(buys.values()), 73.)
                self.assertAlmostEqual(sum(sells.values()), 27.)
                self.assertTrue(all(v >= 0 for v in buys.values()))

    def test_adjacent_rows_merge_without_double_counting(self):
        buys, sells = PineMap(), PineMap()
        for price in range(100, 110):
            PROFILE_RANGE(buys, sells, price, price + 1, 3, 7, 3)
        self.assertAlmostEqual(sum(buys.values()) + sum(sells.values()), 100.)

    def test_capacity_failure_is_reported(self):
        buys = PineMap({i: 1. for i in range(2500)})
        sells = PineMap({i: 1. for i in range(2500)})
        self.assertFalse(PROFILE_ADD(buys, sells, 2500, 5, 5))
        self.assertEqual(len(buys), 2500)
        self.assertTrue(PROFILE_ADD(buys, sells, 2499, 5, 5))

    @staticmethod
    def anchor(when, session, timezone):
        # Evaluate the actual four production assignments with timezone adapters.
        stamp = int(when.timestamp() * 1000)
        zone = ZoneInfo(timezone)
        def timestamp(tz, year, month, day, hour, minute):
            date = datetime(year, month, 1) + timedelta(days=day - 1)
            return int(date.replace(hour=hour, minute=minute, tzinfo=ZoneInfo(tz)).timestamp() * 1000)
        namespace = dict(time=stamp, profileTimezone=timezone, profileSessionInput=session,
                         timestamp=timestamp, year=lambda t, tz: datetime.fromtimestamp(t / 1000, ZoneInfo(tz)).year,
                         month=lambda t, tz: datetime.fromtimestamp(t / 1000, ZoneInfo(tz)).month,
                         dayofmonth=lambda t, tz: datetime.fromtimestamp(t / 1000, ZoneInfo(tz)).day,
                         str=SimpleNamespace(tonumber=float, substring=lambda s, a, b: s[a:b]))
        block = TEXT.split("int sessionStartHour = ", 1)[1].split("var int lastConfiguredSessionId", 1)[0]
        for line in ("int sessionStartHour = " + block).strip().splitlines():
            left, right = line.split(" = ", 1)
            namespace[left.split()[-1]] = eval(Expression.translate(right), namespace)
        return datetime.fromtimestamp(namespace["configuredSessionId"] / 1000, zone)

    def test_full_day_and_session_restricted_reset(self):
        tz = ZoneInfo("Europe/Bucharest")
        for session in ["0000-0000", "0900-1700"]:
            a = self.anchor(datetime(2026, 10, 28, 10, tzinfo=tz), session, str(tz))
            b = self.anchor(datetime(2026, 10, 29, 10, tzinfo=tz), session, str(tz))
            self.assertNotEqual(a, b)

    def test_overnight_session_and_year_boundary(self):
        tz = ZoneInfo("America/New_York")
        a = self.anchor(datetime(2026, 12, 31, 20, tzinfo=tz), "1800-1700", str(tz))
        b = self.anchor(datetime(2027, 1, 1, 10, tzinfo=tz), "1800-1700", str(tz))
        self.assertEqual(a, b)
        self.assertEqual(b, datetime(2026, 12, 31, 18, tzinfo=tz))

    def test_dst_session_anchor_uses_calendar_arithmetic(self):
        tz = ZoneInfo("Europe/Bucharest")
        for month, day in [(3, 29), (10, 25)]:
            a = self.anchor(datetime(2026, month, day, 10, tzinfo=tz), "1800-1700", str(tz))
            self.assertEqual(a, datetime(2026, month, day - 1, 18, tzinfo=tz))


class PressureHorizonTests(unittest.TestCase):
    """Execute the production accumulation block on consecutive synthetic bars."""
    @staticmethod
    def runner():
        block = TEXT.split("bool newPressureSession = sessionEntry", 1)[1].split("bool hasDailyPressure = dailyTotalVolume > 0", 1)[0]
        block = "bool newPressureSession = sessionEntry" + block
        declarations = re.findall(r"^var (?:bool|int|float) (\w+) = (.+)$", block, re.M)
        state = {name: eval(Expression.translate(value), {"None": None}) for name, value in declarations}
        block = re.sub(r"^var (?:bool|int|float) .+\n", "", block, flags=re.M)
        block = block.replace("time[1]", "previousTime").replace("barstate.isfirst", "firstBar")
        initial = "\n".join("    " + name + " = previous." + name for name in state)
        body = "\n".join("    " + line for line in block.strip().splitlines())
        result = "    [" + ", ".join(state) + "]"
        helper = "pressure_step(previous) =>\n" + initial + "\n" + body + "\n" + result
        def midnight(at, zone):
            dt = datetime.fromtimestamp(at / 1000, ZoneInfo(zone))
            return int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        fn = load_function(helper, {"observed_session_start": OBSERVED_START, "calendar_midnight": midnight, "nz": lambda x, default=0: default if x is None else x})
        previous_time = None
        def step(at, anchor, active=True, entry=False, buy=60., sell=40., ready=True, zone="Etc/UTC"):
            nonlocal previous_time
            ts = int(at.timestamp() * 1000)
            fn.__globals__.update(time=ts, previousTime=previous_time, firstBar=previous_time is None,
                                  profileTimezone=zone, sessionEntry=entry, configuredSessionId=int(anchor.timestamp() * 1000),
                                  profileActive=active, hasOrderFlowData=ready, buyVolume=buy, sellVolume=sell,
                                  totalVolume=buy+sell, volumeDelta=buy-sell, volume=buy+sell, useFallback=False)
            values = fn(SimpleNamespace(**state))
            state.update(zip(state, values))
            previous_time = ts
            return SimpleNamespace(**state)
        return step

    @staticmethod
    def t(day, hour=0, minute=0):
        return datetime(2026, 11, day, hour, minute, tzinfo=ZoneInfo("Etc/UTC"))

    def test_midnight_session_and_calendar_day_should_match(self):
        step = self.runner()
        for day in [9, 10]:
            for hour in [0, 8, 16, 23]:
                s = step(self.t(day, hour), self.t(day), entry=hour == 0)
                self.assertEqual(s.sessionBuyVolume, s.dailyBuyVolume)
                self.assertEqual(s.sessionCvd, s.dailyCvd)
                self.assertEqual(s.sessionPressureBars, s.dailyPressureBars)

    def test_custom_session_excludes_outside_volume(self):
        step = self.runner()
        step(self.t(10, 8), self.t(10, 9), active=False)
        s = step(self.t(10, 9), self.t(10, 9), entry=True)
        self.assertEqual(s.sessionTotalVolume, 100.)
        self.assertEqual(s.dailyTotalVolume, 200.)
        s = step(self.t(10, 18), self.t(10, 9), active=False)
        self.assertEqual(s.sessionTotalVolume, 100.)
        self.assertEqual(s.dailyTotalVolume, 300.)

    def test_overnight_midnight_resets_day_only(self):
        step = self.runner()
        step(self.t(9, 18), self.t(9, 18), entry=True)
        step(self.t(9, 23), self.t(9, 18))
        s = step(self.t(10), self.t(9, 18))
        self.assertEqual(s.sessionTotalVolume, 300.)
        self.assertEqual(s.dailyTotalVolume, 100.)
        self.assertEqual(s.previousDayTotalVolume, 200.)

    def test_new_session_resets_session_only(self):
        step = self.runner()
        step(self.t(10, 8), self.t(9, 9), active=False)
        s = step(self.t(10, 9), self.t(10, 9), entry=True)
        self.assertEqual(s.dailyPressureBars, 2)
        self.assertEqual(s.sessionPressureBars, 1)

    def test_missing_bar_is_not_zero_volume(self):
        step = self.runner()
        step(self.t(10), self.t(10), entry=True)
        s = step(self.t(10, 1), self.t(10), ready=False)
        self.assertEqual(s.dailyTotalVolume, 100.)
        self.assertEqual(s.dailyMissingDataBars, 1)
        self.assertEqual(s.sessionMissingDataBars, 1)

    def test_empty_day_does_not_reuse_older_prior_totals(self):
        step = self.runner()
        step(self.t(8), self.t(8), entry=True)
        step(self.t(9), self.t(9), entry=True, ready=False)
        s = step(self.t(10), self.t(10), entry=True)
        self.assertIsNone(s.previousDayTotalVolume)
        self.assertIsNone(s.previousDayDelta)
        self.assertEqual(s.previousDayMissingDataBars, 1)

    def test_partial_first_day_is_labelled_partial(self):
        step = self.runner()
        s = step(self.t(9, 8), self.t(9), entry=True)
        self.assertFalse(s.dayOpeningObserved)
        self.assertFalse(s.sessionOpeningObserved)
        s = step(self.t(10), self.t(10), entry=True)
        self.assertTrue(s.dayOpeningObserved)
        self.assertFalse(s.previousDayOpeningObserved)

    def test_duplicate_row_requires_same_boundaries_not_equal_numbers(self):
        same = load_function(one_helper("same_pressure_window"), {"str": SimpleNamespace(substring=lambda s,a,b:s[a:b])})
        self.assertTrue(same("0000-0000", 100, 100))
        self.assertFalse(same("0900-1700", 100, 100))
        self.assertFalse(same("1800-1800", 100, 100))
        self.assertFalse(same("0000-0000", 100, 200))
        self.assertFalse(same("0000-0000", None, 100))

    def test_calendar_midnight_handles_dst_and_year_boundaries(self):
        def timestamp(zone, y, m, d, h, minute):
            return int(datetime(y,m,d,h,minute,tzinfo=ZoneInfo(zone)).timestamp()*1000)
        fn = load_function(one_helper("calendar_midnight"), dict(timestamp=timestamp,
            year=lambda t,z:datetime.fromtimestamp(t/1000,ZoneInfo(z)).year,
            month=lambda t,z:datetime.fromtimestamp(t/1000,ZoneInfo(z)).month,
            dayofmonth=lambda t,z:datetime.fromtimestamp(t/1000,ZoneInfo(z)).day))
        for z in ["Europe/Bucharest", "America/New_York", "Etc/UTC"]:
            for dt in [datetime(2026,3,29,12), datetime(2026,10,25,12), datetime(2027,1,1,12)]:
                local = dt.replace(tzinfo=ZoneInfo(z))
                self.assertEqual(fn(int(local.timestamp()*1000),z), int(local.replace(hour=0).timestamp()*1000))


class SourceContractTests(unittest.TestCase):
    def test_single_native_request_and_expected_plot_budget(self):
        self.assertEqual(TEXT.count("request.footprint("), 1)
        # Existing plots plus the four completed-zone Option B bridge exports.
        self.assertEqual(len(re.findall(r"^plot\(", TEXT, re.M)), 20)
        self.assertEqual(len(re.findall(r"^alertcondition\(", TEXT, re.M)), 14)

    def test_no_current_sample_in_participation_baselines(self):
        self.assertIn("relativeVolumeLengthInput)[1]", TEXT)
        self.assertIn("for offset = 1 to timeRvolSessionsInput", TEXT)
        self.assertIn("ict.rvol := entryRelativeVolume[1]", TEXT)

    def test_no_same_bar_structure_or_retest_lookahead(self):
        self.assertIn("bullBreakBar <= bar_index - 1", TEXT)
        self.assertIn("bar_index > bullSweepBar", TEXT)
        self.assertIn("if enableIctInput and barstate.isconfirmed", TEXT)
        # Only the fully offset directional display request may use lookahead_on.
        # Unoffset ICT/profile requests must retain their existing timing.
        requests = [line for line in TEXT.splitlines() if "request.security(" in line and "lookahead_on" in line]
        self.assertEqual(len(requests), 1)
        self.assertTrue(requests[0].startswith("[biasClose,"))
        self.assertIn('[close[1], ta.ema(close, biasEmaLengthInput)[1], ta.ema(close, biasEmaLengthInput)[1 + biasSlopeLookbackInput], time_close[1]]', requests[0])

    def test_bounded_objects_and_history(self):
        self.assertIn("while flowZones.size() > zoneLimitEffective", TEXT)
        self.assertIn("while ictLabels.size() > retainedIctLabels", TEXT)
        self.assertLessEqual(200 * 2 + 30 + 1, 500)


class TimeframePresetTests(unittest.TestCase):
    @staticmethod
    def effective(seconds, **overrides):
        defaults = re.findall(r'\b(\w+) = input\.(?:int|float|bool|string)\(\s*("[^"\n]*"|true|false|\d+(?:\.\d+)?)', TEXT)
        env = {name: eval(Expression.translate(value)) for name, value in defaults}
        env.update(overrides)
        env.update(timeframe=SimpleNamespace(in_seconds=lambda: seconds),
                   nz=lambda value, fallback: fallback if value is None else value,
                   math=SimpleNamespace(min=min, max=max, ceil=math.ceil, abs=abs, avg=lambda a, b: (a + b) / 2))
        block = TEXT.split("simple int presetSeconds = ", 1)[1].split("string effectiveSettingsText", 1)[0]
        for line in ("simple int presetSeconds = " + block).strip().splitlines():
            left, right = line.split(" = ", 1)
            env[left.split()[-1]] = eval(Expression.translate(right), env)
        return env

    def test_defaults_are_auto_and_entry_focus(self):
        e = self.effective(60)
        self.assertTrue(e["automaticTuning"])
        self.assertTrue(e["entryFocus"])
        self.assertEqual(e["retainedIctLabels"], 8)
        self.assertEqual(e["zoneLimitEffective"], 4)
        self.assertEqual(e["ictAlertScopeInput"], "Qualified entries")

    def test_timeframe_boundaries(self):
        for seconds, expected in [(5, 0), (45, 0), (60, 1), (120, 2), (300, 2), (600, 3), (900, 3), (1800, 4), (3600, 4), (14400, 5), (86400, 5)]:
            with self.subTest(seconds=seconds):
                self.assertEqual(self.effective(seconds)["presetBand"], expected)

    def test_one_minute_thresholds_and_confirmation(self):
        e = self.effective(60, confirmedSignalsOnlyInput=False)
        self.assertEqual((e["minimumRelativeVolumeEffective"], e["extremeDeltaPercentEffective"], e["stackedRowsEffective"]), (1.6, 45, 4))
        self.assertEqual(e["ictSwingEffective"], 5)
        self.assertEqual(e["ictExpiryEffective"], 15)
        self.assertTrue(e["effectiveSignalConfirmation"])

    def test_five_minute_preset(self):
        e = self.effective(300)
        self.assertEqual(e["minimumRelativeVolumeEffective"], 1.4)
        self.assertEqual(e["ictSwingEffective"], 4)
        self.assertEqual(e["ictExpiryEffective"], 6)
        self.assertEqual(e["rowTicksEffective"], 8)

    def test_manual_restores_user_values(self):
        overrides = dict(tuningModeInput="Manual", rowTicksInput=7, ictExpiryInput=19,
                         ictSwingInput=6, minimumRelativeVolumeInput=1.1,
                         imbalancePercentInput=275., minimumStackShareInput=3.,
                         confirmedSignalsOnlyInput=False)
        for seconds in [5, 60, 300, 900, 3600, 14400]:
            e = self.effective(seconds, **overrides)
            for stem in ["rowTicks", "ictExpiry", "ictSwing", "minimumRelativeVolume", "imbalancePercent", "minimumStackShare"]:
                self.assertEqual(e[stem + "Effective"], overrides[stem + "Input"])
            self.assertEqual(e["minimumGapAtr"], 0)
            self.assertFalse(e["effectiveSignalConfirmation"])

    def test_row_size_and_expiry_bounds(self):
        for seconds in [1, 5, 60, 300, 900, 3600, 14400, 86400, 604800]:
            e = self.effective(seconds, rowTicksInput=100000)
            self.assertLessEqual(e["rowTicksEffective"], 100000)
            self.assertTrue(3 <= e["zoneExpiryEffective"] <= 500)
            self.assertTrue(2 <= e["contextCooldown"] <= 100)

    def test_effective_parameters_drive_native_data_and_pivots(self):
        self.assertIn("request.footprint(\n     rowTicksEffective,", TEXT)
        self.assertIn("ta.pivothigh(high, ictSwingEffective, ictSwingEffective)", TEXT)
        self.assertIn("ictExpiryEffective, zoneExpiryEffective", TEXT)

    def test_entry_focus_hides_diagnostics_without_gating_candidates(self):
        self.assertIn("bool showContextMarker = not entryFocus", TEXT)
        self.assertIn("bool showTransitionLabel = fullDiagnostics or ictQualifiedEvent", TEXT)
        condition = next(line for line in TEXT.splitlines() if "if not candidateWasActive and" in line)
        self.assertNotIn("entryFocus", condition)
        self.assertNotIn("contextCooldown", condition)


def write_harness(path):
    types = "type LiquidityLevel\n" + TEXT.split("type LiquidityLevel\n", 1)[1].split("var array<FlowZone>", 1)[0]
    checks = [
        ("10, 106, 108, 101, 107, 106, 30, false, true, true", 'c.active and c.state == "CONDITIONS MET"', "no creation-bar touch"),
        ("11, 106, 108, 101, 107, 106, -99, false, true, true", 'not c.active and c.state == "ENTRY TOUCHED"', "limit prequalification ignores future delta"),
        ("11, 106, 108, 95, 107, 106, 30, false, true, true", 'c.state == "INVALIDATED"', "stop and touch ambiguity"),
        ("11, 106, 121, 101, 107, 106, 30, false, true, true", 'c.state == "REVIEW"', "target and touch ambiguity"),
        ("11, 106, 108, 101, 107, 106, 30, false, true, false", 'c.state == "INSUFFICIENT DATA"', "data loss blocks touch"),
        ("11, 106, 108, 105, 107, 106, 30, true, true, true", 'c.state == "EXPIRED"', "session reset without outside bars"),
        ("23, 106, 108, 105, 107, 106, 30, false, true, true", 'c.state == "EXPIRED"', "expiry from FVG confirmation"),
    ]
    out = ['//@version=6', 'indicator("QA · Volume Profile ICT Lifecycle", overlay=true)', types, one_helper("liquidity_event"), one_helper("equal_pool_valid"), one_helper("local_location_ok"), one_helper("classified_flow_valid"), one_helper("pressure_grade"), one_helper("pressure_transparency"), one_helper("candle_overlay_enabled"), one_helper("imbalance_nearby"), one_helper("imbalance_lifecycle"), one_helper("phase_evidence"), one_helper("phase_end"), HELPER,
           'fresh_candidate() =>', '    IctCandidate c = IctCandidate.new()',
           '    c.direction := 1', '    c.born := 10', '    c.active := true',
           '    c.state := "CONDITIONS MET"', '    c.bottom := 100', '    c.top := 104',
           '    c.entry := 102', '    c.stop := 96', '    c.target := 120', '    c',
           'var int passed = 0', 'if barstate.isfirst', '    IctCandidate c = na']
    for args, assertion, description in checks:
        out += ['    c := fresh_candidate()', f'    update_ict_candidate(c, {args}, "Limit at FVG", 12, 60, true, true, 1.5, 15)',
                f'    if not ({assertion})', f'        runtime.error("FAIL: {description}")', '    passed += 1']
    out += ['    c := fresh_candidate()',
            '    bool qualified = update_ict_candidate(c, 11, 102, 108, 101, 105, 106, 30, false, true, true, "Confirmed retest", 12, 60, true, true, 1.5, 15)',
            '    if not qualified or math.abs(c.rr - 15.0 / 9.0) > 0.00001',
            '        runtime.error("FAIL: confirmation must reprice risk")', '    passed += 1',
            '    LiquidityLevel l = LiquidityLevel.new(100, -1, "EQL", "EQ", 10, 10000)',
            '    if liquidity_event(l, 10, 1000, 104, 99, 102, 101, 1) != 0 or l.consumed',
            '        runtime.error("FAIL: no confirmation-bar pool sweep")', '    passed += 1',
            '    if liquidity_event(l, 11, 1000, 104, 99, 102, 101, 1) != 1 or not l.consumed',
            '        runtime.error("FAIL: EQL sweep and reclaim")', '    passed += 1',
            '    if liquidity_event(l, 12, 1000, 104, 99, 102, 101, 1) != 0',
            '        runtime.error("FAIL: consumed pool repeated")', '    passed += 1',
            '    l := LiquidityLevel.new(100, 1, "EQH", "EQ", 10, 10000)',
            '    if liquidity_event(l, 11, 1000, 101, 97, 98, 99, 1) != -1',
            '        runtime.error("FAIL: EQH sweep symmetry")', '    passed += 1',
            '    if not equal_pool_valid(100, 100.5, 100.5, 0.5, 10, 3, 250, 1) or equal_pool_valid(100, 100.5, 101, 0.5, 10, 3, 250, 1)',
            '        runtime.error("FAIL: equal-pool tolerance / intervening raid")', '    passed += 1',
            '    if not local_location_ok(1, 102, 98, 110) or local_location_ok(1, 105, 98, 110)',
            '        runtime.error("FAIL: local long discount")', '    passed += 1',
            '    if not local_location_ok(-1, 106, 110, 98) or local_location_ok(-1, 103, 110, 98)',
            '        runtime.error("FAIL: local short premium")', '    passed += 1']
    display_checks = [
        ('not candle_overlay_enabled(true, "Original layout") and candle_overlay_enabled(true, "Pressure body")', 'original layout disables candle overlay'),
        ('pressure_transparency(1, 0, 10, 35, 55) == 35 and pressure_transparency(-3, 0, 10, 35, 55) == 0', 'editable opacity by grade'),
        ('imbalance_nearby(1, 101, 105, 1, 100, 104, 1, 10, 0)', 'nearby same-side repeat'),
        ('not imbalance_nearby(1, 101, 105, -1, 100, 104, 1, 10, 0)', 'opposing stack preserved'),
        ('not imbalance_nearby(1, 120, 124, 1, 100, 104, 1, 10, 1)', 'distinct price stack preserved'),
        ('not imbalance_nearby(1, 101, 105, 1, 100, 104, 11, 10, 0)', 'repeat age boundary'),
        ('imbalance_lifecycle(0, 1, 100, 104, 10, 10, 104, 100, 102, false, true, 60) == 0 and imbalance_lifecycle(0, 1, 100, 104, 10, 11, 104, 100, 102, false, true, 60) == 1', 'imbalance no creation-bar test'),
        ('imbalance_lifecycle(0, 1, 100, 104, 10, 11, 104, 99, 99, false, true, 60) == 2 and imbalance_lifecycle(0, 1, 100, 104, 10, 71, 108, 105, 106, false, true, 60) == 3', 'imbalance invalidation and expiry'),
        ('classified_flow_valid(80, 20, 100, 60) and not classified_flow_valid(80, 20, 100, -60)', 'flow totals and delta sign'),
        ('not classified_flow_valid(0, 0, 0, 0) and not classified_flow_valid(na, 20, 100, 60)', 'missing and zero volume'),
        ('pressure_grade(60, true, true, 2, 1.6, 5, 15, 45) == 3 and pressure_grade(-60, true, true, 2, 1.6, 5, 15, 45) == -3', 'pressure hue symmetry'),
        ('pressure_grade(60, false, true, 2, 1.6, 5, 15, 45) == 0 and pressure_grade(60, true, false, 2, 1.6, 5, 15, 45) == 0', 'fallback and open candle are neutral'),
        ('pressure_grade(60, true, true, 1, 1.6, 5, 15, 45) == 1 and pressure_grade(60, true, true, na, 1.6, 5, 15, 45) == 1', 'participation required for strong colour'),
        ('pressure_grade(0, true, true, 2, 1.6, 0, 15, 45) == 0', 'zero delta never sells'),
        ('phase_evidence(true, 2.5, 0.2, 1.2, 2, 0, 0.6, 3, 0.3, 2) == 1', 'possible accumulation'),
        ('phase_evidence(true, 2.5, 0.2, 1.2, 0, 2, 0.4, 3, 0.3, 2) == -1', 'possible distribution'),
        ('phase_evidence(true, 2.5, 0.2, 1.2, 2, 2, 0.6, 3, 0.3, 2) == 0', 'opposing absorption is ambiguous'),
        ('phase_evidence(false, 2.5, 0.2, 1.2, 2, 0, 0.6, 3, 0.3, 2) == 0', 'missing phase coverage'),
        ('phase_end(true, false, 10, 60, 110, 100, 110) == 0 and phase_end(true, false, 10, 60, 111, 100, 110) == 1', 'close beyond frozen range'),
        ('phase_end(false, false, 10, 60, 111, 100, 110) == 4 and phase_end(true, true, 10, 60, 111, 100, 110) == 3', 'gap never manufactures breakout'),
    ]
    for assertion, description in display_checks:
        out += [f'    if not ({assertion})', f'        runtime.error("FAIL: {description}")', '    passed += 1']
    out += [
            'var table result = table.new(position.top_right, 1, 1)', 
            'if barstate.islast', '    table.cell(result, 0, 0, "PASS · " + str.tostring(passed) + " lifecycle / liquidity / pressure / phase checks", bgcolor=color.green, text_color=color.white)']
    path.write_text("\n".join(out) + "\n")
    print(f"Generated {path.name}; not executed in TradingView.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-harness", type=Path)
    args = parser.parse_args()
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    if not result.wasSuccessful():
        raise SystemExit(1)
    if args.write_harness:
        write_harness(args.write_harness)
