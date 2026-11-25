#!/usr/bin/env python3
"""Create traceable E1 tables and figures from completed REES46 experiment CSVs."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from numbers import Real
from pathlib import Path
import uuid

import numpy as np
import pandas as pd
import yaml

PROJECT = Path(__file__).resolve().parents[1]
GROUP = ["scale", "query_type"]
PATH_GROUP = GROUP + ["query_path"]
PATHS = ("raw", "preagg", "cache")
FIGURES = ("p95_by_scale_query", "q2_window_p95", "freshness_correctness")


def _numeric(frame, columns, positive=()):
    for column in columns:
        frame[column] = pd.to_numeric(frame[column], errors="raise")
        if not np.isfinite(frame[column]).all() or (column in positive and (frame[column] <= 0).any()):
            raise ValueError(f"Invalid numeric values: {column}")


def _clean_summary(summary_df):
    frame = summary_df.copy()
    for column in ("errors", "response_mismatches", "warmup_errors"):
        if column in frame:
            _numeric(frame, [column])
            if (frame[column] != 0).any():
                raise ValueError(f"Formal evidence contains nonzero {column}, including warmup")
    if "phase" in frame:
        frame = frame[frame["phase"] == "timed"].copy()
    if "timed" in frame:
        frame = frame[frame["timed"].astype(str).str.lower().isin(["true", "1"])].copy()
    if frame.empty:
        raise ValueError("No timed round summaries")
    required = PATH_GROUP + ["repeat", "p50_ms", "p95_ms", "timed_requests", "errors", "response_mismatches"]
    if not set(required).issubset(frame):
        raise ValueError("Required round summary columns are missing")
    numeric = ["repeat", "p50_ms", "p95_ms", "timed_requests", "errors", "response_mismatches"]
    if "warmup_errors" in frame:
        numeric.append("warmup_errors")
    _numeric(frame, numeric, positive=("repeat", "p50_ms", "p95_ms", "timed_requests"))
    for field in ("errors", "response_mismatches", "warmup_errors"):
        if field in frame and (frame[field] != 0).any():
            raise ValueError(f"Formal evidence contains nonzero {field}")
    if (frame["repeat"] % 1 != 0).any() or (frame["p95_ms"] < frame["p50_ms"]).any():
        raise ValueError("Invalid repeat identity or percentile ordering")
    if frame.duplicated(PATH_GROUP + ["repeat"]).any():
        raise ValueError("Duplicate scale/query/path/repeat summaries")
    if not set(frame["scale"]).issubset({"S", "M", "L"}) or not set(frame["query_type"]).issubset({"q1", "q2"}) or not set(frame["query_path"]).issubset(PATHS):
        raise ValueError("Unknown scale/query/path")
    if (frame.groupby(GROUP + ["repeat"])["timed_requests"].nunique() != 1).any():
        raise ValueError("Paths do not have equal timed request counts")
    return frame


def _ordered_groups(frame, columns):
    return sorted(frame.groupby(columns, observed=True), key=lambda item: tuple(
        ({"S": 0, "M": 1, "L": 2}.get(value, value) if column == "scale" else
         PATHS.index(value) if column == "query_path" else value)
        for column, value in zip(columns, item[0])))


def _stats(record, frame, source, prefix):
    values = pd.to_numeric(frame[source], errors="raise").dropna() if source in frame else pd.Series(dtype=float)
    for operation in ("median", "min", "max"):
        record[f"{prefix}_{operation}_ms"] = float(getattr(values, operation)()) if len(values) else None


def summarize_round_p95(summary_df) -> pd.DataFrame:
    frame = _clean_summary(summary_df)
    records = []
    for key, group in _ordered_groups(frame, PATH_GROUP):
        row = dict(zip(PATH_GROUP, key))
        row["rounds"] = len(group)
        for source, prefix in (("p50_ms", "p50"), ("p95_ms", "p95"), ("hit_p95_ms", "hit_p95"), ("miss_p95_ms", "miss_p95")):
            _stats(row, group, source, prefix)
        row["p95_max_min_ratio"] = row["p95_max_ms"] / row["p95_min_ms"]
        row["unstable_local_timing"] = row["p95_max_min_ratio"] > 3
        records.append(row)
    return pd.DataFrame(records)


def paired_latency_change(summary_df, baseline_path="preagg", comparison_path="cache") -> pd.DataFrame:
    frame = _clean_summary(summary_df)
    records = []
    for key, group in _ordered_groups(frame, GROUP):
        baseline = group[group["query_path"] == baseline_path].set_index("repeat")
        comparison = group[group["query_path"] == comparison_path].set_index("repeat")
        if baseline.empty or set(baseline.index) != set(comparison.index):
            raise ValueError("Missing matching baseline/comparison repeat")
        pairs = []
        for repeat in sorted(baseline.index):
            pair = {"repeat": int(repeat)}
            for percentile in ("p50", "p95"):
                before, after = float(baseline.loc[repeat, percentile + "_ms"]), float(comparison.loc[repeat, percentile + "_ms"])
                pair.update({f"baseline_{percentile}_ms": before, f"comparison_{percentile}_ms": after,
                             f"{percentile}_change_pct": 100 * (after / before - 1)})
            pairs.append(pair)
        row = {**dict(zip(GROUP, key)), "rounds": len(pairs), "baseline_path": baseline_path, "comparison_path": comparison_path}
        for percentile in ("p50", "p95"):
            values = pd.Series([pair[percentile + "_change_pct"] for pair in pairs])
            for operation in ("median", "min", "max"):
                row[f"{percentile}_paired_change_{operation}_pct"] = float(getattr(values, operation)())
        middle = row["p95_paired_change_median_pct"]
        row["p95_direction"] = "cache_faster" if middle < 0 else "cache_slower" if middle > 0 else "equal"
        row["p95_directions_mixed"] = row["p95_paired_change_min_pct"] < 0 < row["p95_paired_change_max_pct"]
        row["paired_repeat_changes_json"] = json.dumps(pairs, sort_keys=True, separators=(",", ":"))
        records.append(row)
    return pd.DataFrame(records)


def summarize_backend(summary_df) -> pd.DataFrame:
    frame = _clean_summary(summary_df)
    cache = frame[frame["query_path"] == "cache"].copy()
    _numeric(cache, ["backend_queries", "cache_hits", "cache_misses"])
    if (cache[["backend_queries", "cache_hits", "cache_misses"]] < 0).any().any() or not (cache["cache_hits"] + cache["cache_misses"]).equals(cache["timed_requests"]) or not cache["backend_queries"].equals(cache["cache_misses"]):
        raise ValueError("Cache request/backend counts are inconsistent")
    cache["backend_reduction"] = 1 - cache["backend_queries"] / cache["timed_requests"]
    cache["hit_rate"] = cache["cache_hits"] / cache["timed_requests"]
    records = []
    for key, group in _ordered_groups(cache, GROUP):
        row = {**dict(zip(GROUP, key)), "rounds": len(group)}
        for field in ("timed_requests", "backend_queries", "cache_hits", "cache_misses", "backend_reduction", "hit_rate"):
            for operation in ("median", "min", "max"):
                row[f"{field}_{operation}"] = float(getattr(group[field], operation)())
        for source, prefix in (("hit_p95_ms", "hit_p95"), ("miss_p95_ms", "miss_p95")):
            _stats(row, group, source, prefix)
        records.append(row)
    return pd.DataFrame(records)


def summarize_freshness(freshness_df) -> pd.DataFrame:
    frame = freshness_df.copy()
    required = ["key_id", "affected_key_count", "stale_before", "stale_after", "t2_ttl", "t3_ttl_before_del", "protocol_status", "deleted", "deleted_keys_total", "repopulation_miss_count_total", "t4_first_hit", "invalidation_time_ms"]
    if frame.empty or not set(required).issubset(frame):
        raise ValueError("Freshness evidence columns are missing")
    if frame["key_id"].duplicated().any() or not (frame["protocol_status"] == "passed").all():
        raise ValueError("Duplicate or failed freshness evidence")
    count = frame["key_id"].nunique()
    _numeric(frame, [name for name in required if name not in ("key_id", "protocol_status", "t4_first_hit")], positive=("affected_key_count", "t2_ttl", "t3_ttl_before_del"))
    if not (frame["affected_key_count"] == count).all() or not frame["stale_before"].isin([0, 1]).all() or not frame["stale_after"].isin([0, 1]).all():
        raise ValueError("Affected-key denominator or stale flags are inconsistent")
    misses = int(frame["t4_first_hit"].astype(str).str.lower().isin(["false", "0"]).sum())
    deleted = int(frame["deleted"].sum())
    if frame["invalidation_time_ms"].nunique() != 1 or not (frame["deleted_keys_total"] == deleted).all() or not (frame["repopulation_miss_count_total"] == misses).all():
        raise ValueError("Repeated freshness totals are inconsistent")
    before, after = int(frame["stale_before"].sum()), int(frame["stale_after"].sum())
    return pd.DataFrame([{"affected_key_count": count, "stale_before": before, "stale_after": after,
        "ttl_only_stale_rate": before / count, "post_invalidation_correctness": 1 - after / count,
        "deleted_keys": deleted, "repopulation_misses": misses, "t2_ttl_min": int(frame["t2_ttl"].min()),
        "t2_ttl_max": int(frame["t2_ttl"].max()), "t3_ttl_min": int(frame["t3_ttl_before_del"].min()),
        "invalidation_time_ms": float(frame["invalidation_time_ms"].iloc[0]), "scope": "controlled serial; affected keys only"}])


def _check_directories(*paths):
    paths = [Path(path) for path in paths]
    if len({path.resolve() for path in paths}) != len(paths):
        raise ValueError("Analysis and figure outputs must be distinct")
    for path in paths:
        if path.exists():
            raise FileExistsError(f"{path} already exists; choose fresh outputs")


def generate_figures(tables, output_dir) -> list[Path]:
    output_dir = Path(output_dir)
    _check_directories(output_dir)
    if not tables.get("source_summaries"):
        raise ValueError("Validated source round summaries are required for official figures")
    for source in tables["source_summaries"]:
        _clean_summary(source)
    summarize_freshness(tables["freshness_source"])
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    output_dir.mkdir(parents=True, exist_ok=False)
    colors = {"raw": "#0072B2", "preagg": "#E69F00", "cache": "#009E73"}
    markers = {"raw": "o", "preagg": "s", "cache": "^"}
    labels = {"raw": "Raw SQL", "preagg": "Preagg SQL", "cache": "Redis Cache"}
    figures = []
    with plt.rc_context({"font.family": "serif", "font.serif": ["Times New Roman", "DejaVu Serif"],
        "font.size": 9, "axes.titlesize": 10, "legend.fontsize": 8, "legend.frameon": False,
        "axes.spines.top": False, "axes.spines.right": False, "pdf.fonttype": 42, "svg.fonttype": "none",
        "savefig.dpi": 300, "figure.dpi": 150}):
        def ranges(ax, frame, xfield, categories):
            for offset, path in zip((-.19, 0, .19), PATHS):
                group = frame[frame["query_path"] == path].set_index(xfield).loc[categories]
                middle = group["p95_median_ms"].to_numpy(float)
                errors = np.vstack([middle - group["p95_min_ms"].to_numpy(float), group["p95_max_ms"].to_numpy(float) - middle])
                ax.errorbar(np.arange(len(categories)) + offset, middle, yerr=errors, fmt=markers[path],
                    color=colors[path], label=labels[path], capsize=3, markersize=5, linewidth=1.2)
            ax.set_yscale("log")
            ax.set_xticks(np.arange(len(categories)), categories)
            ax.grid(axis="y", which="major", alpha=.18)
            ax.set_axisbelow(True)
            ax.set_xlim(-.48, len(categories) - .52)

        fig, axes = plt.subplots(1, 2, figsize=(7.1, 3.75), sharey=True)
        for query, ax in zip(("q1", "q2"), axes):
            ranges(ax, tables["main"][tables["main"]["query_type"] == query], "scale", ["S", "M", "L"])
            ax.set_title("Q1: brand purchase summary" if query == "q1" else "Q2: Top-20 products")
            ax.set_xlabel("Dataset scale")
        axes[0].set_ylabel("Round P95 latency (ms; log scale)")
        fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center", bbox_to_anchor=(.5, .95), ncol=3)
        fig.suptitle("C3b: fully covered 30-day windows", y=1.0, fontsize=11)
        fig.text(.5, .025, "5 rounds; markers = path medians, whiskers = min–max (not confidence intervals).\nPaired repeat changes are reported separately in the tables.", ha="center", fontsize=7.3)
        fig.subplots_adjust(top=.77, bottom=.25, left=.10, right=.98, wspace=.13)
        figures.append((FIGURES[0], fig))

        fig, ax = plt.subplots(figsize=(5.2, 3.6))
        ranges(ax, tables["c4"], "window_days", [7, 90])
        ax.set_xticks([0, 1], ["7 days", "90 days"])
        ax.set_ylabel("Round P95 latency (ms; log scale)")
        ax.set_title("C4: window sensitivity (L-only, Q2-only)", pad=30)
        ax.legend(loc="upper center", bbox_to_anchor=(.5, 1.15), ncol=3)
        fig.text(.5, .025, "Supplemental; 3 rounds, same 30 brands and request order.\nWhiskers show the complete round min–max.", ha="center", fontsize=7.3)
        fig.subplots_adjust(top=.74, bottom=.22, left=.15, right=.97)
        figures.append((FIGURES[1], fig))

        fresh = tables["freshness"].iloc[0]
        fig, ax = plt.subplots(figsize=(5.2, 3.6))
        values = [100 * (1 - fresh["ttl_only_stale_rate"]), 100 * fresh["post_invalidation_correctness"]]
        ax.bar([0, 1], values, width=.52, color=["#90979E", colors["cache"]], edgecolor="black", linewidth=.5)
        count = int(fresh["affected_key_count"])
        for position, value in enumerate(values):
            correct = count - int(fresh["stale_before"] if position == 0 else fresh["stale_after"])
            ax.text(position, value + 3, f"{correct}/{count} ({value:.0f}%)", ha="center", fontsize=10)
        ax.set_xticks([0, 1], ["TTL-only after refresh", "After precise invalidation"])
        ax.set_ylim(0, 115)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_ylabel("Correct affected keys (%)")
        ax.set_title("D2: correctness after committed refresh")
        ax.grid(axis="y", alpha=.18)
        ax.set_axisbelow(True)
        fig.text(.5, .025, f"Controlled serial protocol; {count} affected keys.\nT2 TTL remained positive (minimum {int(fresh['t2_ttl_min'])} s).", ha="center", fontsize=7.3)
        fig.subplots_adjust(top=.86, bottom=.24, left=.15, right=.97)
        figures.append((FIGURES[2], fig))
        for stem, figure in figures:
            for suffix in ("svg", "pdf", "png"):
                metadata = {"Creator": "REES46 analyze_results.py"} if suffix != "png" else {"Software": "REES46 analyze_results.py"}
                with (output_dir / f"{stem}.{suffix}").open("xb") as stream:
                    figure.savefig(stream, format=suffix, dpi=300, metadata=metadata)
            plt.close(figure)
    return [output_dir / f"{stem}.svg" for stem in FIGURES]


def _plain(value):
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _records(frame):
    return _plain(frame.to_dict(orient="records"))


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _add_pairs(table, pairs):
    fields = GROUP + [name for name in pairs if name.startswith(("p50_paired", "p95_paired")) or name in
                      ("p95_direction", "p95_directions_mixed", "paired_repeat_changes_json")]
    return table.merge(pairs[fields].assign(query_path="cache"), how="left", on=PATH_GROUP, validate="one_to_one")


def _formal_study(frame, repeats, scales, queries):
    frame = _clean_summary(frame)
    expected = {(scale, query, path, repeat) for scale in scales for query in queries for path in PATHS for repeat in range(1, repeats + 1)}
    actual = set(frame[PATH_GROUP + ["repeat"]].itertuples(index=False, name=None))
    if actual != expected or len(frame) != len(expected):
        raise ValueError("Formal summary configuration/repeat matrix is incomplete")
    if not (frame["timed_requests"] == 1000).all() or not (frame["warmup_requests"] == 20).all():
        raise ValueError("Formal request/warmup counts differ from registered study")
    if frame["run_id"].nunique() != 1 or frame["workload_sequence_sha256"].nunique() != 1 or not (frame["ttl_seconds"] == 300).all():
        raise ValueError("Formal Run ID, request sequence or TTL is inconsistent")
    cache = frame[frame["query_path"] == "cache"]
    if not ((cache["cache_hits"] == 970) & (cache["cold_misses"] == 30) & (cache["backend_queries"] == 30)).all():
        raise ValueError("Formal Cache totals differ from expected970/30/30")
    return frame


def _workload_review(path, days, require_coverage):
    frame = pd.read_csv(path)
    start = pd.to_datetime(frame["start_date"], format="%Y-%m-%d", errors="raise")
    end = pd.to_datetime(frame["end_date_exclusive"], format="%Y-%m-%d", errors="raise")
    if len(frame) != 1000 or not ((end - start).dt.days == days).all() or not (frame["k"] == 20).all():
        raise ValueError("Workload size, window or k does not match study")
    if frame["query_key_id"].nunique() != 30 or frame.loc[frame["traffic_class"] == "hot", "query_key_id"].nunique() != 6:
        raise ValueError("Workload Key/Hot Key counts differ")
    for offset in range(0, 1000, 100):
        if frame.iloc[offset:offset+100]["traffic_class"].value_counts().to_dict() != {"hot": 70, "tail": 30}:
            raise ValueError("Workload block is not70Hot/30Tail")
    outside = (end > pd.Timestamp("2020-03-01")) | (start < pd.Timestamp("2019-10-01"))
    if require_coverage and outside.any():
        raise ValueError("Corrected/supplemental workload exceeds full data coverage")
    return frame, {"requests": len(frame), "keys": int(frame["query_key_id"].nunique()),
        "keys_outside_full_coverage": int(frame.loc[outside, "query_key_id"].nunique()),
        "requests_outside_full_coverage": int(outside.sum()), "max_end_date_exclusive": frame["end_date_exclusive"].max()}


def _sensitivity(original, corrected):
    old_pairs, new_pairs = paired_latency_change(original), paired_latency_change(corrected)
    old_table, new_table = summarize_round_p95(original), summarize_round_p95(corrected)
    output = old_pairs.rename(columns={name: "c3_original_" + name for name in old_pairs if name not in GROUP}).merge(
        new_pairs.rename(columns={name: "c3b_" + name for name in new_pairs if name not in GROUP}), on=GROUP, validate="one_to_one")
    output["direction_agrees"] = output["c3_original_p95_direction"] == output["c3b_p95_direction"]
    for label, source in (("c3_original", old_table), ("c3b", new_table)):
        for path in PATHS:
            columns = GROUP + ["p95_median_ms", "p95_min_ms", "p95_max_ms"]
            piece = source[source["query_path"] == path][columns]
            piece = piece.rename(columns={name: f"{label}_{path}_{name}" for name in columns if name not in GROUP})
            output = output.merge(piece, on=GROUP, validate="one_to_one")
    return output


def _claim_recipe(table, metric, row):
    selector = {field: _plain(row[field]) for field in GROUP if field in row}
    sources, short = ["c3b"], metric
    if table == "freshness_table.csv":
        recipes = {
            "affected_key_count": ("count_unique", ["key_id"], "count", {}),
            "stale_before": ("sum", ["stale_before"], "count", {}),
            "stale_after": ("sum", ["stale_after"], "count", {}),
            "ttl_only_stale_rate": ("stale_rate", ["stale_before", "key_id"], "fraction", {}),
            "post_invalidation_correctness": ("correctness_rate", ["stale_after", "key_id"], "fraction", {}),
            "deleted_keys": ("sum", ["deleted"], "count", {}),
            "repopulation_misses": ("count_false", ["t4_first_hit"], "count", {}),
            "t2_ttl_min": ("min", ["t2_ttl"], "seconds", {}),
            "t2_ttl_max": ("max", ["t2_ttl"], "seconds", {}),
            "t3_ttl_min": ("min", ["t3_ttl_before_del"], "seconds", {}),
            "invalidation_time_ms": ("unique_value", ["invalidation_time_ms"], "milliseconds", {})}
        operation, columns, unit, parameters = recipes[metric]
        return ["freshness"], {}, operation, columns, parameters, unit
    if table == "c4_window_table.csv":
        sources = [f"c4_{int(row['window_days'])}"]
        if metric == "window_days":
            return [f"workload_c4_{int(row['window_days'])}"], {}, "date_difference_days", ["start_date", "end_date_exclusive"], {}, "days"
    if table == "c3_vs_c3b_sensitivity.csv":
        if metric == "direction_agrees":
            return ["c3_original", "c3b"], {**selector, "query_path": ["preagg", "cache"]}, "paired_median_direction_agreement", ["repeat", "query_path", "p95_ms"], {}, "boolean"
        for prefix in ("c3_original_", "c3b_"):
            if metric.startswith(prefix):
                sources, short = [prefix[:-1]], metric[len(prefix):]
                break
        for path in PATHS:
            if short.startswith(path + "_"):
                selector["query_path"], short = path, short[len(path)+1:]
                break
    elif "query_path" in row:
        selector["query_path"] = row["query_path"]
    elif table == "cache_backend_table.csv":
        selector["query_path"] = "cache"
    if short == "rounds":
        if "query_path" not in selector:
            selector["query_path"] = ["preagg", "cache"]
        return sources, selector, "count_unique", ["repeat"], {}, "count"
    match = re.fullmatch(r"(p50|p95)_paired_change_(median|min|max)_pct", short)
    if match:
        selector["query_path"] = ["preagg", "cache"]
        return sources, selector, "paired_pct", ["repeat", "query_path", match[1] + "_ms"], {"reduction": match[2]}, "percent_change"
    if short == "p95_directions_mixed":
        selector["query_path"] = ["preagg", "cache"]
        return sources, selector, "paired_directions_mixed", ["repeat", "query_path", "p95_ms"], {}, "boolean"
    if short in ("p95_max_min_ratio", "unstable_local_timing"):
        return sources, selector, "max_min_ratio" if short == "p95_max_min_ratio" else "max_min_gt", ["p95_ms"], ({"threshold": 3} if short == "unstable_local_timing" else {}), "ratio" if short == "p95_max_min_ratio" else "boolean"
    match = re.fullmatch(r"(p50|p95|hit_p95|miss_p95)_(median|min|max)_ms", short)
    if match:
        return sources, selector, match[2], [match[1] + "_ms"], {}, "milliseconds"
    base, operation = short.rsplit("_", 1)
    if operation in ("median", "min", "max"):
        if base == "backend_reduction":
            return sources, selector, "rowwise_fraction_complement", ["backend_queries", "timed_requests"], {"reduction": operation}, "fraction"
        if base == "hit_rate":
            return sources, selector, "rowwise_fraction", ["cache_hits", "timed_requests"], {"reduction": operation}, "fraction"
        if base in ("timed_requests", "backend_queries", "cache_hits", "cache_misses"):
            return sources, selector, operation, [base], {}, "count"
    raise ValueError(f"No exact provenance recipe for {table}:{metric}")


def _recipe_description(operation, columns, parameters):
    values = ",".join(columns)
    if operation == "paired_pct":
        return f"Pair by repeat;{parameters['reduction']}(100*(cache.{columns[-1]}/preagg.{columns[-1]}-1)); never a ratio of marginal medians."
    descriptions = {
        "max_min_ratio": f"max({values})/min({values}) across all timed repeats",
        "max_min_gt": f"max({values})/min({values})>{parameters.get('threshold', 3)}; all repeats retained",
        "paired_directions_mixed": "Pair by repeat; min(100*(cache/preagg-1))<0<max(100*(cache/preagg-1))",
        "paired_median_direction_agreement": "For each of the two source studies, pair Cache/Preagg P95 by repeat and take median percent change; compare sign of the two medians",
        "stale_rate": "sum(stale_before)/nunique(key_id), not sum(affected_key_count)",
        "correctness_rate": "1-sum(stale_after)/nunique(key_id)",
        "count_false": f"count({values}==False)", "unique_value": f"the single repeated global value of {values}, used once",
        "date_difference_days": "unique(end_date_exclusive-start_date).days, validated constant for all requests"}
    if operation in descriptions:
        return descriptions[operation]
    if operation.startswith("rowwise_fraction"):
        prefix = "1-" if operation.endswith("complement") else ""
        return f"{parameters['reduction']}({prefix}{columns[0]}/{columns[1]}) across timed repeats"
    return f"{operation}({values}) over exactly the selected source rows; latency values exclude warmup"


def _evidence_map(tables, source_info, counts):
    records = []
    for name, table in tables.items():
        for index, row in table.iterrows():
            selector = {field: _plain(row[field]) for field in (*PATH_GROUP, "window_days") if field in row}
            for metric, value in row.items():
                value = _plain(value)
                if not isinstance(value, (Real, bool)) or value is None or isinstance(value, float) and not math.isfinite(value):
                    continue
                sources, source_selector, operation, columns, parameters, unit = _claim_recipe(name, metric, row)
                records.append({"claim_id": f"e1-{len(records)+1:04d}", "rq": "RQ3" if name == "freshness_table.csv" else "RQ2" if name == "c4_window_table.csv" else "RQ1/RQ2",
                    "table_file": name, "table_row_index": index, "table_row_selector": json.dumps(selector, sort_keys=True),
                    "metric": metric, "value_json": json.dumps(value), "unit": unit,
                    "source_files": json.dumps([source_info[key]["path"] for key in sources]),
                    "source_sha256": json.dumps([source_info[key]["sha256"] for key in sources]),
                    "source_row_selector": json.dumps(source_selector, sort_keys=True), "operation": operation,
                    "source_columns": json.dumps(columns), "parameters": json.dumps(parameters, sort_keys=True),
                    "calculation": _recipe_description(operation, columns, parameters),
                    "scope": "controlled serial" if name == "freshness_table.csv" else "L-only Q2-only supplemental" if name == "c4_window_table.csv" else "descriptive local timing; all rounds retained"})
    for source, count in counts.items():
        records.append({"claim_id": f"e1-{len(records)+1:04d}", "rq": "provenance", "table_file": "analysis_summary.json",
            "table_row_index": "", "table_row_selector": source, "metric": "source_rows", "value_json": str(count), "unit": "count",
            "source_files": json.dumps([source_info[source]["path"]]), "source_sha256": json.dumps([source_info[source]["sha256"]]),
            "source_row_selector": "{}", "operation": "row_count", "source_columns": "[]", "parameters": "{}",
            "calculation": "count CSV data rows, excluding header", "scope": "input completeness"})
    return pd.DataFrame(records)




def _interpretation(main_table, pairs, backend, c4_pairs, fresh):
    faster = pairs[pairs["p95_direction"] == "cache_faster"]
    slower = pairs[pairs["p95_direction"] == "cache_slower"]
    q1 = main_table[(main_table["query_type"] == "q1") & (main_table["query_path"] == "preagg")]
    lq2 = pairs[(pairs["scale"] == "L") & (pairs["query_type"] == "q2")].iloc[0]
    marginal = main_table[(main_table["scale"] == "L") & (main_table["query_type"] == "q2")].set_index("query_path")
    local_favors = bool(lq2["p95_paired_change_median_pct"] < 0)
    cache_median = float(marginal.loc["cache", "p95_median_ms"])
    preagg_median = float(marginal.loc["preagg", "p95_median_ms"])
    seven = float(c4_pairs.loc[c4_pairs["window_days"] == 7, "p95_paired_change_median_pct"].iloc[0])
    ninety = float(c4_pairs.loc[c4_pairs["window_days"] == 90, "p95_paired_change_median_pct"].iloc[0])
    crossover = seven > 0 and ninety < 0
    fresh_row = fresh.iloc[0]
    return {
        "cache_faster_by_paired_P95_median": _records(faster), "cache_slower_by_paired_P95_median": _records(slower),
        "backend_latency_association": {"backend_reduction_min": float(backend["backend_reduction_min"].min()),
            "backend_reduction_max": float(backend["backend_reduction_max"].max()),
            "paired_P95_improved_combinations": len(faster), "paired_P95_slower_combinations": len(slower),
            "assessment": "Backend work reduction and paired latency changes are reported separately. Lower Backend Queries alone does not imply lower latency or production causality."},
        "q1_preaggregation": {"observed_round_P95_median_ms": _records(q1[["scale", "p95_median_ms"]]),
            "cache_slower_by_paired_P95_median_scales": _records(slower[slower["query_type"] == "q1"]),
            "assessment": "Measured local Preagg latencies and paired comparisons are shown. No application SLO was supplied, so universal fast-enough latency is not asserted."},
        "L_Q2_local_P95_crossover": {"paired_median_favors_cache": local_favors,
            "round_directions_mixed": bool(lq2["p95_directions_mixed"]),
            "cache_marginal_P95_median_ms": cache_median, "preagg_marginal_P95_median_ms": preagg_median,
            "marginal_median_order_agrees_with_pairing": bool((cache_median < preagg_median) == local_favors),
            "assessment": ("Paired median favors Cache. " if local_favors else "Paired median does not favor Cache. ") +
                ("Repeat directions are mixed. " if lq2["p95_directions_mixed"] else "Paired repeats share a direction. ") +
                "Descriptive local P95 evidence only. Marginal path medians and median paired changes are different estimators; never substitute a ratio of medians."},
        "c4_window_explanation": {"seven_day_favors_cache": seven < 0, "ninety_day_favors_cache": ninety < 0,
            "supports_window_crossover": crossover,
            "assessment": ("Observed7slow/90fast paired pattern supports a window/SQL-cost explanation locally. " if crossover else
                "The observed paired data do not show the7slow/90fast crossover pattern. ") +
                "Same30brands, end date and request order; L/Q2 supplemental only. Two windows do not establish a universal threshold or production causality."},
        "freshness": {"affected_key_count": int(fresh_row["affected_key_count"]),
            "ttl_only_stale_rate": float(fresh_row["ttl_only_stale_rate"]),
            "post_invalidation_correctness": float(fresh_row["post_invalidation_correctness"]),
            "assessment": "Rates use unique affected keys. Accepted TTL remains positive; exact invalidation/repopulation is a controlled serial protocol, not a concurrent-consistency guarantee."}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--c3-original", type=Path, default=PROJECT / "results/benchmark_summary.csv")
    parser.add_argument("--c3b", type=Path, default=PROJECT / "results/c3b/formal/benchmark_summary.csv")
    parser.add_argument("--c4-root", type=Path, default=PROJECT / "results/c4")
    parser.add_argument("--freshness", type=Path, default=PROJECT / "results/freshness_results.csv")
    parser.add_argument("--output-dir", type=Path, default=PROJECT / "results/analysis")
    parser.add_argument("--figure-dir", type=Path, default=PROJECT / "figures")
    parser.add_argument("--run-id")
    args = parser.parse_args()
    _check_directories(args.output_dir, args.figure_dir)
    paths = {"c3_original": args.c3_original, "c3b": args.c3b,
             "c4_7": args.c4_root / "window_7/benchmark_summary.csv", "c4_90": args.c4_root / "window_90/benchmark_summary.csv",
             "freshness": args.freshness, "workload_original": PROJECT / "configs/query_workload.csv",
             "workload_c3b": PROJECT / "configs/query_workload_c3b_full_coverage.csv",
             "workload_c4_7": args.c4_root / "window_7/query_workload.csv", "workload_c4_90": args.c4_root / "window_90/query_workload.csv",
             "config": PROJECT / "configs/experiment.yaml"}
    source_info = {key: {"path": str(path.resolve()), "sha256": _sha(path)} for key, path in paths.items()}
    original = _formal_study(pd.read_csv(args.c3_original), 3, ("S", "M", "L"), ("q1", "q2"))
    corrected = _formal_study(pd.read_csv(args.c3b), 5, ("S", "M", "L"), ("q1", "q2"))
    fresh_source = pd.read_csv(args.freshness)
    if len(fresh_source) != 20 or fresh_source["query_type"].value_counts().to_dict() != {"q1": 10, "q2": 10}:
        raise ValueError("D2 requires20 affected keys,10 per query type")
    fresh = summarize_freshness(fresh_source)
    pairs = paired_latency_change(corrected)
    main_table = _add_pairs(summarize_round_p95(corrected), pairs)
    backend = summarize_backend(corrected)
    sensitivity = _sensitivity(original, corrected)
    window_sources, window_tables, window_pairs, workload_reviews = {}, [], [], {}
    for key, days, coverage in (("workload_original", 30, False), ("workload_c3b", 30, True), ("workload_c4_7", 7, True), ("workload_c4_90", 90, True)):
        frame, review = _workload_review(paths[key], days, coverage)
        workload_reviews[key] = review
        if key.startswith("workload_c4"):
            window_sources["traffic_" + str(days)] = frame
    traffic_columns = ["request_id", "query_key_id", "traffic_class", "brand", "k", "workload_seed", "traffic_design"]
    if not window_sources["traffic_7"][traffic_columns].equals(window_sources["traffic_90"][traffic_columns]):
        raise ValueError("C4 windows do not share request/brand/traffic identities")
    for days in (7, 90):
        source = _formal_study(pd.read_csv(paths[f"c4_{days}"]), 3, ("L",), ("q2",))
        window_sources[str(days)] = source
        pair = paired_latency_change(source)
        window_pairs.append(pair.assign(window_days=days))
        table = _add_pairs(summarize_round_p95(source), pair).assign(window_days=days, scope="L-only Q2-only supplemental")
        workload = window_sources["traffic_" + str(days)]
        if workload["start_date"].nunique() != 1 or workload["end_date_exclusive"].nunique() != 1 or workload["end_date_exclusive"].iloc[0] != "2020-03-01":
            raise ValueError("C4 requires fixed true window endpoints")
        table["start_date"] = workload["start_date"].iloc[0]
        table["end_date_exclusive"] = workload["end_date_exclusive"].iloc[0]
        window_tables.append(table)
    c4_table = pd.concat(window_tables, ignore_index=True)
    c4_pairs = pd.concat(window_pairs, ignore_index=True)
    output_tables = {"main_p95_table.csv": main_table, "c3_vs_c3b_sensitivity.csv": sensitivity,
                     "c4_window_table.csv": c4_table, "cache_backend_table.csv": backend, "freshness_table.csv": fresh}
    counts = {"c3_original": len(original), "c3b": len(corrected), "c4_7": 9, "c4_90": 9, "freshness": len(fresh_source)}
    claims = _evidence_map(output_tables, source_info, counts)
    output_tables["claims_evidence_map.csv"] = claims
    config = yaml.safe_load(paths["config"].read_text(encoding="utf-8"))
    summary = {"run_id": args.run_id or f"e1-{uuid.uuid4().hex}", "gate_6_passed": True,
        "inputs": source_info, "input_row_counts": counts, "workload_coverage": workload_reviews,
        "main_evidence": "C3b corrected full-coverage sensitivity, five complete rounds; original C3 kept separately",
        "main_round_statistics": _records(main_table), "paired_cache_vs_preagg": _records(pairs),
        "original_c3_round_statistics": _records(summarize_round_p95(original)),
        "sensitivity": _records(sensitivity), "c4_round_statistics": _records(c4_table),
        "c4_paired_cache_vs_preagg": _records(c4_pairs), "backend": _records(backend), "freshness": _records(fresh),
        "unstable_local_timing": _records(main_table[main_table["unstable_local_timing"]]),
        "interpretation": _interpretation(main_table, pairs, backend, c4_pairs, fresh),
        "method_rules": {"percentiles": "Median/min/max of per-round timed P50/P95; never pooled or weighted P95",
            "paired_change": "100*(Cache percentile same repeat / Preagg percentile same repeat -1); negative=faster",
            "backend_reduction": "1-backend_queries/timed_requests per repeat",
            "freshness_denominator": "unique affected keys, not sum of repeated affected_key_count",
            "figures": "Path round medians with full min-max; range bars are not confidence intervals; freshness chart shows correctness before/after"},
        "limitations": ["Single Windows machine and local Docker Redis; serial request execution", "Synthetic70/30Hot-Tail design;97%hit rate is generated workload behavior, not measured real traffic", "Five source months only:2019-10-01 through2020-03-01 exclusive", "Purchase events, not independent orders; currency unknown", "All slow and unstable rounds retained; no statistical significance claim", "Controlled serial refresh only; no concurrent consistency or production causal extrapolation", "Original C3 contains truncated windows; do not merge original and corrected raw rows"],
        "environment": {"seed": config["sampling"]["seed"], "pandas": pd.__version__},
        "output_table_rows": {name: len(frame) for name, frame in output_tables.items()}}
    args.output_dir.mkdir(parents=True, exist_ok=False)
    for name, table in output_tables.items():
        with (args.output_dir / name).open("x", encoding="utf-8", newline="") as stream:
            table.to_csv(stream, index=False, float_format="%.17g")
    figure_paths = generate_figures({"main": main_table, "c4": c4_table, "freshness": fresh,
        "source_summaries": [original, corrected, window_sources["7"], window_sources["90"]], "freshness_source": fresh_source}, args.figure_dir)
    import matplotlib
    summary["environment"]["matplotlib"] = matplotlib.__version__
    summary["figures"] = [str(path.resolve()) for path in figure_paths]
    for key, info in source_info.items():
        if _sha(paths[key]) != info["sha256"]:
            raise RuntimeError(f"Analysis input changed: {key}")
    summary["output_sha256"] = {str(path.resolve()): _sha(path) for path in list(args.output_dir.iterdir()) + list(args.figure_dir.iterdir()) if path.is_file()}
    with (args.output_dir / "analysis_summary.json").open("x", encoding="utf-8") as stream:
        json.dump(_plain(summary), stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"gate_6_passed": True, "run_id": summary["run_id"], "table_rows": summary["output_table_rows"],
                      "figures": summary["figures"], "unstable_configurations": len(summary["unstable_local_timing"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
