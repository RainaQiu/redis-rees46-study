"""Recompute every numeric E1 table cell from its machine-readable source recipe."""
import csv
import hashlib
import json
import math
from datetime import date
from pathlib import Path
from statistics import median
import xml.etree.ElementTree as ET

import pandas as pd
from PIL import Image

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
ANALYSIS = ROOT / "results/analysis"
FIGURES = ROOT / "figures"


def fingerprint(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def reduce_values(operation, values):
    assert values
    return {"median": median, "min": min, "max": max, "sum": sum}[operation](values)


def paired(frame, value_column):
    by_repeat = {}
    for row in frame.to_dict(orient="records"):
        by_repeat.setdefault(row["repeat"], {})[row["query_path"]] = float(row[value_column])
    assert by_repeat and all(set(paths) == {"cache", "preagg"} for paths in by_repeat.values())
    return [100 * (paths["cache"] / paths["preagg"] - 1) for _, paths in sorted(by_repeat.items())]


def evaluate(operation, frames, columns, parameters):
    frame = frames[0]
    if operation == "row_count":
        return len(frame)
    if operation == "count_unique":
        return len(set(frame[columns[0]].dropna()))
    if operation == "paired_median_direction_agreement":
        values = [median(paired(source, "p95_ms")) for source in frames]
        signs = [0 if value == 0 else 1 if value > 0 else -1 for value in values]
        return signs[0] == signs[1]
    if operation in ("paired_pct", "paired_directions_mixed"):
        values = paired(frame, columns[-1])
        return reduce_values(parameters["reduction"], values) if operation == "paired_pct" else min(values) < 0 < max(values)
    if operation in ("max_min_ratio", "max_min_gt"):
        values = [float(value) for value in frame[columns[0]].dropna()]
        ratio = max(values) / min(values)
        return ratio if operation == "max_min_ratio" else ratio > parameters["threshold"]
    if operation.startswith("rowwise_fraction"):
        values = [float(a) / float(b) for a, b in zip(frame[columns[0]], frame[columns[1]])]
        if operation == "rowwise_fraction_complement":
            values = [1 - value for value in values]
        return reduce_values(parameters["reduction"], values)
    if operation in ("stale_rate", "correctness_rate"):
        rate = sum(float(value) for value in frame[columns[0]]) / len(set(frame["key_id"]))
        return rate if operation == "stale_rate" else 1 - rate
    if operation == "count_false":
        return sum(str(value).lower() in ("false", "0") for value in frame[columns[0]])
    if operation == "unique_value":
        values = set(float(value) for value in frame[columns[0]])
        assert len(values) == 1
        return next(iter(values))
    if operation == "date_difference_days":
        values = {(date.fromisoformat(end) - date.fromisoformat(start)).days for start, end in zip(frame[columns[0]], frame[columns[1]])}
        assert len(values) == 1
        return next(iter(values))
    if operation in ("median", "min", "max", "sum"):
        return reduce_values(operation, [float(value) for value in frame[columns[0]].dropna()])
    raise AssertionError(f"Unknown evidence operation: {operation}")


def equal(actual, expected):
    if isinstance(expected, bool):
        return (actual if isinstance(actual, bool) else str(actual).lower() == "true") == expected
    return math.isclose(float(actual), float(expected), rel_tol=1e-10, abs_tol=1e-9)


def expected_unit(operation, columns):
    if operation in ("paired_median_direction_agreement", "paired_directions_mixed", "max_min_gt"):
        return "boolean"
    if operation == "paired_pct":
        return "percent_change"
    if operation == "max_min_ratio":
        return "ratio"
    if operation in ("stale_rate", "correctness_rate", "rowwise_fraction", "rowwise_fraction_complement"):
        return "fraction"
    if operation == "date_difference_days":
        return "days"
    if columns and columns[0].endswith("_ms"):
        return "milliseconds"
    if columns and "ttl" in columns[0]:
        return "seconds"
    return "count"


def main():
    if (OUT / "task6_review.json").exists() or (OUT / "task6_completion.md").exists():
        raise FileExistsError("Acceptance evidence exists")
    pre = json.loads((OUT / "preflight.json").read_text(encoding="utf-8"))
    execution = json.loads((OUT / "execution.json").read_text(encoding="utf-8"))
    summary = json.loads((ANALYSIS / "analysis_summary.json").read_text(encoding="utf-8"))
    assert pre["passed"] and execution["exit_code"] == 0 and summary["gate_6_passed"]
    expected_rows = {"main_p95_table.csv": 18, "c3_vs_c3b_sensitivity.csv": 6, "c4_window_table.csv": 6,
                     "cache_backend_table.csv": 6, "freshness_table.csv": 1, "claims_evidence_map.csv": 702}
    tables = {name: read_csv(ANALYSIS / name) for name in expected_rows}
    assert {name: len(rows) for name, rows in tables.items()} == expected_rows == summary["output_table_rows"]
    frames, shas = {}, {}
    claims = tables["claims_evidence_map.csv"]
    covered = set()
    for claim in claims:
        sources, hashes = json.loads(claim["source_files"]), json.loads(claim["source_sha256"])
        selector = json.loads(claim["source_row_selector"])
        selected = []
        for path, expected_hash in zip(sources, hashes):
            if path not in frames:
                frames[path] = pd.read_csv(path)
                shas[path] = fingerprint(Path(path))["sha256"]
            assert shas[path] == expected_hash
            frame = frames[path]
            for column, value in selector.items():
                assert column in frame.columns
                frame = frame[frame[column].isin(value) if isinstance(value, list) else frame[column] == value]
            assert len(frame)
            selected.append(frame)
        columns, parameters = json.loads(claim["source_columns"]), json.loads(claim["parameters"])
        actual = evaluate(claim["operation"], selected, columns, parameters)
        expected = json.loads(claim["value_json"])
        assert equal(actual, expected), (claim["claim_id"], claim["metric"], actual, expected)
        assert claim["unit"] == expected_unit(claim["operation"], columns), claim["claim_id"]
        if claim["table_file"] != "analysis_summary.json":
            index = int(claim["table_row_index"])
            target = tables[claim["table_file"]][index]
            assert equal(target[claim["metric"]], expected)
            covered.add((claim["table_file"], index, claim["metric"]))
        else:
            assert summary["input_row_counts"][claim["table_row_selector"]] == expected
    numeric_cells = set()
    for name, rows in tables.items():
        if name == "claims_evidence_map.csv":
            continue
        for index, row in enumerate(rows):
            for column, value in row.items():
                if value in ("True", "False"):
                    numeric_cells.add((name, index, column))
                else:
                    try:
                        if value != "" and math.isfinite(float(value)):
                            numeric_cells.add((name, index, column))
                    except ValueError:
                        pass
    assert covered == numeric_cells and len(covered) == 697
    print(f"Independent E1 acceptance: all{len(claims)} evidence recipes reproduced; all{len(covered)} numeric/bool table cells covered", flush=True)
    # Independently verify summary conclusions and the estimator discrepancy.
    primary = pd.read_csv(summary["inputs"]["c3b"]["path"])
    sign_by_group = {}
    for (scale, query), frame in primary.groupby(["scale", "query_type"]):
        value = median(paired(frame[frame["query_path"].isin(["cache", "preagg"])], "p95_ms"))
        sign_by_group[(scale, query)] = value
    assert [group for group, value in sign_by_group.items() if value < 0] == [("L", "q2")]
    assert len(summary["interpretation"]["cache_faster_by_paired_P95_median"]) == 1
    assert len(summary["interpretation"]["cache_slower_by_paired_P95_median"]) == 5
    assert summary["interpretation"]["L_Q2_local_P95_crossover"]["marginal_median_order_agrees_with_pairing"] is False
    assert summary["interpretation"]["c4_window_explanation"]["supports_window_crossover"]
    unstable = sum(float(row["p95_max_ms"]) / float(row["p95_min_ms"]) > 3 for row in tables["main_p95_table.csv"])
    assert unstable == len(summary["unstable_local_timing"]) == 9
    assert all(row["direction_agrees"] == "True" for row in tables["c3_vs_c3b_sensitivity.csv"])
    fresh = tables["freshness_table.csv"][0]
    assert float(fresh["ttl_only_stale_rate"]) == float(fresh["post_invalidation_correctness"]) == 1
    for name, info in summary["inputs"].items():
        assert fingerprint(Path(info["path"]))["sha256"] == info["sha256"], name
    for name, old in {**pre["protected_inputs"], **pre["implementation"]}.items():
        assert fingerprint(ROOT / name) == old, name
    visual = json.loads((OUT / "visual_review.json").read_text(encoding="utf-8"))
    assert visual["all_three_official_png_previews_inspected"] and not visual["material_clipping_or_overlap"]
    for stem in ("p95_by_scale_query", "q2_window_p95", "freshness_correctness"):
        svg = ET.parse(FIGURES / (stem + ".svg")).getroot()
        assert svg.tag.endswith("svg")
        with Image.open(FIGURES / (stem + ".png")) as picture:
            picture.verify()
        with Image.open(FIGURES / (stem + ".png")) as picture:
            assert min(picture.size) > 1000 and picture.info["dpi"][0] > 299
        with (FIGURES / (stem + ".pdf")).open("rb") as stream:
            assert stream.read(4) == b"%PDF"
    for name, expected in summary["output_sha256"].items():
        assert fingerprint(Path(name))["sha256"] == expected
    result = {"task": 6, "run_id": summary["run_id"], "record_run_id": OUT.name, "gate_6_passed": True,
              "stop_triggered": False, "table_rows": expected_rows, "evidence_recipes_recomputed": len(claims),
              "numeric_bool_cells_covered": len(covered), "all_units_and_selectors_verified": True,
              "formal_figures": 3, "export_files": 9, "all_figures_visually_inspected": True,
              "inputs_and_prior_DB_results_unchanged": True, "tests_passed": pre["tests_passed"],
              "cache_P95_faster_paired_median_combinations": 1, "cache_P95_slower_combinations": 5,
              "unstable_configurations_retained": 9, "L_Q2_estimator_discrepancy_explicit": True,
              "outputs": {str(path.relative_to(ROOT)): fingerprint(path) for path in list(ANALYSIS.iterdir()) + list(FIGURES.iterdir()) if path.is_file()}}
    with (OUT / "task6_review.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    lines = ["# Task 6 E1 完成报告", "", "日期：2026-11-24（America/New_York）", "",
             f"Run ID：`{summary['run_id']}`；记录目录：`{OUT.name}`。", "", "**Gate 6 通过；未触发 Stop；Task 7 未执行，First Draft 未修改。**", "",
             "## 文件、命令与验证", "", "新增 src/analyze_results.py、tests/test_analyze_results.py；requirements.txt 仅追加 matplotlib==3.11.2。生成六个CSV、analysis_summary.json和三组SVG/PDF/PNG。", "",
             "```powershell", "python -m unittest tests.test_analyze_results -v", "python -m unittest discover -s tests -v", execution["command"], "```", "",
             "针对性12/12、全套58/58通过。独立审查发现两项Important（预热错误绕过与证据映射不精确），均先写失败测试再修复并通过全套测试；没有重跑基准或D2。",
             "首轮pip因本地代理127.0.0.1:9674不可用失败；仅安装子进程绕过代理，从官方PyPI安装Matplotlib3.11.2并固定版本，全局代理/索引配置未改。Pandas3严格整数dtype导致新增解释测试初次Fixture赋值失败，已修正并重新观察预期RED后实现；所有日志保留。", "",
             "## 表格与数字回溯", "", "| 文件 | 行数 |", "|---|---:|"]
    lines += [f"| {name} | {count} |" for name, count in expected_rows.items()]
    lines += ["", "697个数值/布尔表格单元格都有精确来源SHA、行筛选、源列、运算、参数和单位。独立验收不调用分析实现，逐条重新解释702个证据配方，核对源CSV、目标单元格和值；其中5条为输入行数证明。",
              "三张PNG均已逐一视觉检查，SVG可解析、PDF有效、PNG为300DPI，未发现实质遮挡或裁切。三图为同一数据的SVG主输出和PDF/PNG配套格式，不新增实验因子。", "",
              "## 数据支持的结论与边界", "", "主性能表使用C3b五轮，报告P50/P95各轮Median/Min/Max；Cache vs Preagg先按相同repeat计算变化再汇总。Hit/Miss P95单独保留，不按命中率加权推导P95。",
              "所有Cache组Backend降低97%；按同轮P95变化中位数，仅L/Q2改善（-39.240237%），其余五个Scale×Query组合更慢。9/18个配置被标记unstable_local_timing，所有轮次保留。",
              "L/Q2的配对变化范围为-52.986352%至+149.858606%，轮次方向混合；其Cache路径P95中位数4.838270ms反而高于Preagg的4.409670ms。这是不同汇总口径，图展示各路径中位数，配对表展示同轮变化，二者不能互相替代。",
              "Q1 Preagg的本地P95中位数约0.161–0.163ms，三规模Cache的配对中位数均更慢；预聚合已经很快，但未指定业务SLO，不能断言通用的足够快。",
              "C4同品牌/同序请求下，7天Cache比Preagg慢，90天更快；仅作为L/Q2补充窗口证据，不推断通用阈值或生产因果。原C3单独报告方向/范围，六组方向与C3b一致；原窗口越界证据保留，未合并Raw行。",
              "D2受控串行20个Key：TTL-only stale rate=100%，精确失效后T1正确率=100%；不宣称并发一致性。限制包括单机、串行、合成热度、五个月数据、purchase非独立订单、币种未知和不声明统计显著性。", "",
              "## 暂留Minor与后续依赖", "", "两项非阻塞改进已记录：通用汇总器对缺失/非有限Hit/Miss P95的拒绝可加强；通用CLI对嵌套输出目录的拒绝可加强。本次所有真实Cache组件百分位完整有限，且两个指定输出目录分离，预检已独立确认，实际结果不受影响。",
              "所有原数据、数据库、D1/D2、C3/C3b/C4和workload的SHA-256、大小及修改时间未变。固定非Git目录以Run ID、快照和哈希追溯；三图使用单一可复现分析脚本，未新增冗余图生成器。Gate6依赖满足，下一步Task7负责复现文档、最终核查和论文交接。"]
    with (OUT / "task6_completion.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    print(json.dumps({key: result[key] for key in ("gate_6_passed", "table_rows", "evidence_recipes_recomputed", "numeric_bool_cells_covered", "formal_figures", "tests_passed")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
