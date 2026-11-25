import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
try:
    import analyze_results
except ModuleNotFoundError as exc:
    if exc.name != "analyze_results":
        raise
    analyze_results = None


def _summary():
    rows = []
    for path, p95s in (("raw", [20, 30, 40]), ("preagg", [1, 10, 100]), ("cache", [2, 90, 9])):
        for repeat, p95 in enumerate(p95s, 1):
            rows.append({"scale": "S", "query_type": "q1", "query_path": path, "repeat": repeat,
                "p50_ms": p95 / 2, "p95_ms": p95, "errors": 0, "response_mismatches": 0,
                "warmup_errors": 0, "timed_requests": 1000, "warmup_requests": 20,
                "backend_queries": 30 if path == "cache" else 1000, "cache_hits": 970 if path == "cache" else 0,
                "cache_misses": 30 if path == "cache" else 0, "cold_misses": 30 if path == "cache" else 0,
                "hit_p95_ms": repeat / 10 if path == "cache" else None,
                "miss_p95_ms": repeat * 100 if path == "cache" else None})
    return pd.DataFrame(rows)


def _freshness():
    return pd.DataFrame([{"key_id": f"key-{i}", "run_id": "fixture", "query_type": query,
        "affected_key_count": 2, "stale_before": 1, "stale_after": 0, "deleted": 1,
        "deleted_keys_total": 2, "repopulation_miss_count_total": 2, "invalidation_time_ms": 5.0,
        "t2_ttl": 100, "t3_ttl_before_del": 99, "protocol_status": "passed",
        "t4_first_hit": False} for i, query in enumerate(("q1", "q2"), 1)])


class AnalyzeResultsTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(analyze_results, "E1 analyze_results module is not implemented")

    def test_round_p95_uses_median_min_max_and_separate_p50(self):
        """Catches pooling percentiles or replacing round-level medians with means."""
        table = analyze_results.summarize_round_p95(_summary())
        row = table[table["query_path"] == "preagg"].iloc[0]
        self.assertEqual(row["rounds"], 3)
        self.assertEqual(row["p95_median_ms"], 10)
        self.assertEqual(row["p95_min_ms"], 1)
        self.assertEqual(row["p95_max_ms"], 100)
        self.assertEqual(row["p50_median_ms"], 5)
        self.assertTrue(row["unstable_local_timing"])

    def test_cache_change_pairs_same_repeat_before_taking_median(self):
        """Catches ratio-of-medians (-10%) instead of paired median (+100%)."""
        row = analyze_results.paired_latency_change(_summary()).iloc[0]
        self.assertEqual(row["rounds"], 3)
        self.assertAlmostEqual(row["p95_paired_change_median_pct"], 100)
        self.assertAlmostEqual(row["p95_paired_change_min_pct"], -91)
        self.assertAlmostEqual(row["p95_paired_change_max_pct"], 800)
        self.assertTrue(row["p95_directions_mixed"])
        self.assertEqual(row["p95_direction"], "cache_slower")
        self.assertEqual([pair["repeat"] for pair in json.loads(row["paired_repeat_changes_json"])], [1, 2, 3])

    def test_pairing_rejects_missing_or_duplicate_repeat_paths(self):
        """Catches silently dropping unmatched rounds or using ambiguous repeat pairs."""
        frame = _summary()
        missing = frame[~((frame["query_path"] == "cache") & (frame["repeat"] == 2))]
        duplicate = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
        for bad in (missing, duplicate):
            with self.subTest(rows=len(bad)), self.assertRaises(ValueError):
                analyze_results.paired_latency_change(bad)

    def test_warmup_rows_are_excluded_and_percentiles_not_hit_miss_weighted(self):
        """Catches warmup contamination and deriving P95 from weighted components."""
        frame = _summary().assign(phase="timed", timed=True)
        warmup = frame.assign(phase="warmup", timed=False, p50_ms=99999, p95_ms=99999)
        table = analyze_results.summarize_round_p95(pd.concat([frame, warmup], ignore_index=True))
        row = table[table["query_path"] == "cache"].iloc[0]
        self.assertEqual(row["rounds"], 3)
        self.assertEqual(row["p95_median_ms"], 9)
        self.assertAlmostEqual(row["hit_p95_median_ms"], 0.2)
        self.assertAlmostEqual(row["miss_p95_median_ms"], 200)
        backend = analyze_results.summarize_backend(frame).iloc[0]
        self.assertAlmostEqual(backend["backend_reduction_median"], 0.97)
        self.assertAlmostEqual(backend["hit_rate_median"], 0.97)

    def test_nonzero_errors_or_mismatches_refuse_official_figures(self):
        """Catches generating official plots from failed timed or warmup requests."""
        for column in ("errors", "response_mismatches", "warmup_errors"):
            with self.subTest(column=column), tempfile.TemporaryDirectory() as temp:
                bad = _summary()
                bad.loc[0, column] = 1
                output = Path(temp) / "figures"
                with self.assertRaises(ValueError):
                    analyze_results.generate_figures({"source_summaries": [bad]}, output)
                self.assertFalse(output.exists())

    def test_failed_warmup_rows_are_rejected_before_latency_filtering(self):
        """Catches hiding failed warmup evidence while excluding it from percentile values."""
        timed = _summary().assign(phase="timed", timed=True)
        for column in ("errors", "response_mismatches", "warmup_errors"):
            warmup = _summary().assign(phase="warmup", timed=False)
            warmup.loc[0, column] = 1
            with self.subTest(column=column), tempfile.TemporaryDirectory() as temp:
                output = Path(temp) / "figures"
                with self.assertRaises(ValueError):
                    analyze_results.generate_figures({"source_summaries": [pd.concat([timed, warmup])]}, output)
                self.assertFalse(output.exists())

    def test_claims_describe_exact_units_sources_selectors_and_operations(self):
        """Catches wrong TTL-rate units and ambiguous original/corrected percentile lineage."""
        old = _summary()
        new = _summary()
        new.loc[new["query_path"] == "preagg", "p95_ms"] = [10, 100, 1000]
        new.loc[new["query_path"] == "preagg", "p50_ms"] = [5, 50, 500]
        tables = {"main_p95_table.csv": analyze_results.summarize_round_p95(new),
                  "c3_vs_c3b_sensitivity.csv": analyze_results._sensitivity(old, new),
                  "freshness_table.csv": analyze_results.summarize_freshness(_freshness())}
        sources = {key: {"path": path, "sha256": key + "-hash"} for key, path in
                   (("c3_original", "old.csv"), ("c3b", "new.csv"), ("freshness", "fresh.csv"))}
        claims = analyze_results._evidence_map(tables, sources, {})
        rate = claims[(claims["table_file"] == "freshness_table.csv") & (claims["metric"] == "ttl_only_stale_rate")].iloc[0]
        self.assertEqual(rate["unit"], "fraction")
        self.assertEqual(rate["operation"], "stale_rate")
        original = claims[claims["metric"] == "c3_original_raw_p95_median_ms"].iloc[0]
        self.assertEqual(json.loads(original["source_files"]), ["old.csv"])
        self.assertEqual(json.loads(original["source_row_selector"])["query_path"], "raw")
        self.assertEqual(original["operation"], "median")
        self.assertEqual(json.loads(original["source_columns"]), ["p95_ms"])
        self.assertEqual(float(original["value_json"]), 30)
        ratio = claims[(claims["table_file"] == "main_p95_table.csv") & (claims["metric"] == "p95_max_min_ratio")].iloc[0]
        self.assertEqual(ratio["operation"], "max_min_ratio")
        agreement = claims[claims["metric"] == "direction_agrees"].iloc[0]
        self.assertEqual(agreement["operation"], "paired_median_direction_agreement")
        self.assertEqual(json.loads(agreement["source_files"]), ["old.csv", "new.csv"])
        self.assertFalse(json.loads(agreement["value_json"]))

    def test_freshness_denominator_is_affected_keys_not_sum_of_repeated_total(self):
        """Catches using4 rather than2 as denominator and summing repeated total timing."""
        row = analyze_results.summarize_freshness(_freshness()).iloc[0]
        self.assertEqual(row["affected_key_count"], 2)
        self.assertEqual(row["stale_before"], 2)
        self.assertEqual(row["stale_after"], 0)
        self.assertEqual(row["ttl_only_stale_rate"], 1)
        self.assertEqual(row["post_invalidation_correctness"], 1)
        self.assertEqual(row["invalidation_time_ms"], 5)
        bad = _freshness().assign(affected_key_count=3)
        with self.assertRaises(ValueError):
            analyze_results.summarize_freshness(bad)

    def test_invalid_freshness_status_or_expired_ttl_is_rejected(self):
        """Catches treating invalid TTL runs as successful freshness evidence."""
        for updates in ({"protocol_status": "invalid_ttl_expired"}, {"t2_ttl": 0}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                analyze_results.summarize_freshness(_freshness().assign(**updates))

    def test_interpretation_follows_changed_data_instead_of_fixed_expected_directions(self):
        """Catches hardcoded only-L/Q2 benefit or assumed7slow/90fast conclusions."""
        source = _summary()
        source.loc[source["query_path"] == "preagg", "p95_ms"] = [10, 100, 1000]
        source.loc[source["query_path"] == "preagg", "p50_ms"] = [5, 50, 500]
        frame = pd.concat([source.assign(scale=scale, query_type=query)
            for scale in ("S", "M", "L") for query in ("q1", "q2")], ignore_index=True)
        pairs = analyze_results.paired_latency_change(frame)
        c4_pairs = pd.concat([pairs[(pairs["scale"] == "L") & (pairs["query_type"] == "q2")].assign(window_days=days)
                              for days in (7, 90)], ignore_index=True)
        result = analyze_results._interpretation(analyze_results.summarize_round_p95(frame), pairs,
                 analyze_results.summarize_backend(frame), c4_pairs, analyze_results.summarize_freshness(_freshness()))
        self.assertEqual(result["backend_latency_association"]["paired_P95_improved_combinations"], 6)
        self.assertEqual(result["backend_latency_association"]["paired_P95_slower_combinations"], 0)
        self.assertTrue(result["c4_window_explanation"]["seven_day_favors_cache"])
        self.assertTrue(result["c4_window_explanation"]["ninety_day_favors_cache"])
        self.assertFalse(result["c4_window_explanation"]["supports_window_crossover"])

    def test_output_conflict_stops_before_reading_inputs_or_creating_companion(self):
        """Catches overwriting analysis evidence or partially creating figure outputs."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "analysis"
            output.mkdir()
            retained = output / "retained.csv"
            retained.write_text("preserve", encoding="utf-8")
            arguments = ["analyze_results.py", "--output-dir", str(output), "--figure-dir", str(root / "figures")]
            with patch.object(sys, "argv", arguments), self.assertRaises(FileExistsError):
                analyze_results.main()
            self.assertEqual(retained.read_text(encoding="utf-8"), "preserve")
            self.assertFalse((root / "figures").exists())

    def test_generates_three_parseable_svg_figures_and_refuses_repeat_export(self):
        """Catches missing requested figure artifacts, broken SVG, or export overwrites."""
        frame = pd.concat([_summary().assign(scale=scale, query_type=query)
            for scale in ("S", "M", "L") for query in ("q1", "q2")], ignore_index=True)
        main = analyze_results.summarize_round_p95(frame)
        c4 = pd.concat([analyze_results.summarize_round_p95(frame[(frame["scale"] == "L") & (frame["query_type"] == "q2")]).assign(window_days=days)
                        for days in (7, 90)], ignore_index=True)
        tables = {"main": main, "c4": c4, "freshness": analyze_results.summarize_freshness(_freshness()),
                  "source_summaries": [frame], "freshness_source": _freshness()}
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "figures"
            paths = analyze_results.generate_figures(tables, output)
            stems = ("p95_by_scale_query", "q2_window_p95", "freshness_correctness")
            self.assertEqual({path.name for path in paths}, {name + ".svg" for name in stems})
            for stem in stems:
                self.assertTrue(ET.parse(output / (stem + ".svg")).getroot().tag.endswith("svg"))
                for suffix in (".svg", ".pdf", ".png"):
                    self.assertGreater((output / (stem + suffix)).stat().st_size, 100)
            before = (output / (stems[0] + ".svg")).read_bytes()
            with self.assertRaises(FileExistsError):
                analyze_results.generate_figures(tables, output)
            self.assertEqual((output / (stems[0] + ".svg")).read_bytes(), before)
