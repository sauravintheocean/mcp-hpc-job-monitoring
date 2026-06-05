#!/usr/bin/env python3
"""
Process MCP evaluation prompts from evals.json.

Input:
    evals.json

Outputs:
    eval_summary.csv
    eval_by_group.csv
    eval_by_category.csv
    eval_by_status.csv
    eval_prompt_audit.csv
    eval_report.xlsx

Usage:
    python process_evals.py
    python process_evals.py --input evals.json --outdir reports
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd


def read_json_file(path: Path) -> List[Dict[str, Any]]:
    """
    Read evals.json and return a list of prompt records.

    The function first tries strict JSON parsing. If that fails, it applies
    a small repair pass for common formatting mistakes such as:
      - missing comma between two JSON objects
      - missing comma between adjacent fields
    """
    raw = path.read_text(encoding="utf-8").strip()

    # Remove markdown fences if the JSON was copied from a code block.
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    # Keep only the JSON array if extra text surrounds it.
    first = raw.find("[")
    last = raw.rfind("]")
    if first != -1 and last != -1 and last > first:
        raw = raw[first:last + 1]

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        repaired = repair_common_json_errors(raw)
        data = json.loads(repaired)

    if not isinstance(data, list):
        raise ValueError("Expected evals.json to contain a JSON array of prompt records.")

    return data


def repair_common_json_errors(text: str) -> str:
    """
    Conservative repair for common hand-edited JSON errors.
    This should not replace proper JSON validation, but it helps when
    manually edited benchmark files miss a comma.
    """

    repaired = text

    # Add comma between adjacent objects:
    # }
    # {
    repaired = re.sub(r"(\n\s*}\s*)\n(\s*{)", r"\1,\n\2", repaired)

    # Add comma between a primitive/array/object field value and the next quoted key.
    # Example:
    # "output_score": 1.0
    # "execution_time_seconds": 3.31
    repaired = re.sub(
        r'((?:"[^"]*"|\d+(?:\.\d+)?|true|false|null|\]|\})\s*)\n(\s*"[^"]+"\s*:)',
        r"\1,\n\2",
        repaired,
    )

    # Remove accidental trailing commas before closing braces/brackets.
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)

    return repaired


def infer_benchmark_group(record: Dict[str, Any]) -> str:
    """
    Infer a clean benchmark group from evaluation_type/category/prompt_id.
    """
    evaluation_type = record.get("evaluation_type", "")
    category = record.get("category", "")
    prompt_id = record.get("prompt_id", "")

    if evaluation_type == "single_tool_positive_routing":
        return "single_tool_positive_routing"

    if evaluation_type == "memory_evaluation":
        return "memory_persistence_or_recall"

    if evaluation_type == "single_tool_robustness":
        if category == "unsupported_capability":
            return "unsupported_capability"
        if category == "invalid_input":
            return "invalid_input"
        return "robustness"

    if evaluation_type == "single_tool_parameter_inference":
        return "parameter_inference"

    if evaluation_type == "single_tool_ambiguous_reasoning":
        return "ambiguous_reasoning"

    if evaluation_type in {
        "multi_tool_reasoning",
        "memory_assisted_multi_tool_reasoning",
        "persistent_context_evaluation",
    }:
        return "multi_tool_or_persistent_context_reasoning"

    # Fallback based on prefix.
    if prompt_id.startswith("S"):
        return "single_tool_positive_routing"
    if prompt_id.startswith("P"):
        return "memory_persistence_or_recall"
    if prompt_id.startswith("R"):
        return "robustness"
    if prompt_id.startswith("A"):
        return "argument_or_ambiguous_reasoning"
    if prompt_id.startswith("M"):
        return "multi_tool_or_persistent_context_reasoning"

    return "other"


def normalize_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    return None


def get_tool_success(record: Dict[str, Any]) -> Optional[bool]:
    """
    Use tool_correct for single-tool prompts and tool_sequence_correct for multi-tool prompts.
    """
    if "tool_correct" in record:
        return normalize_bool(record.get("tool_correct"))
    if "tool_sequence_correct" in record:
        return normalize_bool(record.get("tool_sequence_correct"))
    return None


def get_arg_success(record: Dict[str, Any]) -> Optional[bool]:
    return normalize_bool(record.get("argument_extraction_correct"))


def get_memory_success(record: Dict[str, Any]) -> Optional[bool]:
    return normalize_bool(record.get("memory_recall_correct"))


def validate_record(record: Dict[str, Any], seen_ids: Counter) -> List[str]:
    """
    Return validation warnings for one record.
    """
    warnings = []

    required = ["prompt_id", "evaluation_type", "category", "prompt", "status"]
    for field in required:
        if field not in record:
            warnings.append(f"missing_field:{field}")

    prompt_id = record.get("prompt_id")
    if prompt_id and seen_ids[prompt_id] > 1:
        warnings.append("duplicate_prompt_id")

    status = record.get("status")
    if status not in {"PASS", "PARTIAL_PASS", "FAIL"}:
        warnings.append("unexpected_status")

    output_score = record.get("output_score")
    if output_score is not None:
        try:
            score = float(output_score)
            if not (0.0 <= score <= 1.0):
                warnings.append("output_score_out_of_range")
        except Exception:
            warnings.append("output_score_not_numeric")

    # Expected no tool but actual tool used.
    expected_tool = record.get("expected_tool")
    actual_tool = record.get("actual_tool")
    if expected_tool == "none" and actual_tool not in ("none", None, "") and actual_tool != []:
        warnings.append("unnecessary_tool_invocation")

    # Multi-tool prompts with expected tools but no actual tools.
    if record.get("expected_tools") and record.get("actual_tools") == []:
        warnings.append("expected_tools_but_none_invoked")

    return warnings


def make_dataframe(records: List[Dict[str, Any]]) -> pd.DataFrame:
    id_counts = Counter(r.get("prompt_id") for r in records)

    rows = []
    for record in records:
        warnings = validate_record(record, id_counts)

        rows.append({
            "prompt_id": record.get("prompt_id"),
            "benchmark_group": infer_benchmark_group(record),
            "evaluation_type": record.get("evaluation_type"),
            "category": record.get("category"),
            "prompt": record.get("prompt"),
            "expected_tool": record.get("expected_tool"),
            "actual_tool": record.get("actual_tool"),
            "expected_tools": json.dumps(record.get("expected_tools", []), ensure_ascii=False),
            "actual_tools": json.dumps(record.get("actual_tools", []), ensure_ascii=False),
            "tool_success": get_tool_success(record),
            "argument_success": get_arg_success(record),
            "memory_success": get_memory_success(record),
            "output_correct": record.get("output_correct"),
            "output_score": record.get("output_score"),
            "status": record.get("status"),
            "execution_time_seconds": record.get("execution_time_seconds"),
            "es_query_time_seconds": record.get("es_query_time_seconds"),
            "warnings": "; ".join(warnings),
            "notes": record.get("notes"),
        })

    return pd.DataFrame(rows)


def rate(series: pd.Series) -> Optional[float]:
    """
    Compute true-rate while ignoring missing values.
    """
    clean = series.dropna()
    if clean.empty:
        return None
    return round(float(clean.mean()), 4)


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    summary = {
        "total_prompts": len(df),
        "pass_count": int((df["status"] == "PASS").sum()),
        "partial_pass_count": int((df["status"] == "PARTIAL_PASS").sum()),
        "fail_count": int((df["status"] == "FAIL").sum()),
        "pass_rate": round(float((df["status"] == "PASS").mean()), 4),
        "mean_output_score": round(float(pd.to_numeric(df["output_score"], errors="coerce").mean()), 4),
        "tool_success_rate": rate(df["tool_success"]),
        "argument_success_rate": rate(df["argument_success"]),
        "memory_success_rate": rate(df["memory_success"]),
        "mean_execution_time_seconds": round(float(pd.to_numeric(df["execution_time_seconds"], errors="coerce").mean()), 4)
            if df["execution_time_seconds"].notna().any() else None,
        "mean_es_query_time_seconds": round(float(pd.to_numeric(df["es_query_time_seconds"], errors="coerce").mean()), 4)
            if df["es_query_time_seconds"].notna().any() else None,
        "records_with_warnings": int(df["warnings"].astype(bool).sum()),
    }

    return pd.DataFrame([summary])


def grouped_metrics(df: pd.DataFrame, group_col: str) -> pd.DataFrame:
    temp = df.copy()
    temp["output_score_numeric"] = pd.to_numeric(temp["output_score"], errors="coerce")

    grouped = temp.groupby(group_col, dropna=False).agg(
        count=("prompt_id", "count"),
        pass_count=("status", lambda s: int((s == "PASS").sum())),
        partial_pass_count=("status", lambda s: int((s == "PARTIAL_PASS").sum())),
        fail_count=("status", lambda s: int((s == "FAIL").sum())),
        mean_output_score=("output_score_numeric", "mean"),
        tool_success_rate=("tool_success", lambda s: rate(s)),
        argument_success_rate=("argument_success", lambda s: rate(s)),
        memory_success_rate=("memory_success", lambda s: rate(s)),
        warning_count=("warnings", lambda s: int(s.astype(bool).sum())),
    ).reset_index()

    grouped["pass_rate"] = (grouped["pass_count"] / grouped["count"]).round(4)
    grouped["mean_output_score"] = grouped["mean_output_score"].round(4)
    return grouped


def write_outputs(df: pd.DataFrame, outdir: Path) -> None:
    outdir.mkdir(parents=True, exist_ok=True)

    summary_df = summarize(df)
    by_group_df = grouped_metrics(df, "benchmark_group")
    by_category_df = grouped_metrics(df, "category")
    by_status_df = df.groupby("status").size().reset_index(name="count")

    summary_df.to_csv(outdir / "eval_summary.csv", index=False)
    by_group_df.to_csv(outdir / "eval_by_group.csv", index=False)
    by_category_df.to_csv(outdir / "eval_by_category.csv", index=False)
    by_status_df.to_csv(outdir / "eval_by_status.csv", index=False)
    df.to_csv(outdir / "eval_prompt_audit.csv", index=False)

    xlsx_path = outdir / "eval_report.xlsx"
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name="Summary", index=False)
        by_group_df.to_excel(writer, sheet_name="By Group", index=False)
        by_category_df.to_excel(writer, sheet_name="By Category", index=False)
        by_status_df.to_excel(writer, sheet_name="By Status", index=False)
        df.to_excel(writer, sheet_name="Prompt Audit", index=False)

        # Basic formatting.
        for sheet in writer.book.worksheets:
            sheet.freeze_panes = "A2"
            for column_cells in sheet.columns:
                max_length = max(len(str(cell.value)) if cell.value is not None else 0 for cell in column_cells)
                sheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 12), 60)

    print(f"Saved outputs to: {outdir.resolve()}")
    print(f"Main report: {xlsx_path.resolve()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Process MCP evaluation prompts from evals.json.")
    parser.add_argument("--input", default="evals.json", help="Path to evals.json")
    parser.add_argument("--outdir", default="eval_reports", help="Directory for output reports")
    args = parser.parse_args()

    input_path = Path(args.input)
    outdir = Path(args.outdir)

    records = read_json_file(input_path)
    df = make_dataframe(records)
    write_outputs(df, outdir)


if __name__ == "__main__":
    main()
