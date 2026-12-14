#!/usr/bin/env python3
"""eval_yaml.py — scaffold `evals/azure.eval.yaml` for a Threadlight pilot (#209, #210).

Two evals over one golden set split into an optimizer part and a held-out part:

* ``<agent>-gate``: held-out rows only. The custom rubric gets an explicit
  ``dataMapping`` so the judge sees the trajectory (``sample.output_items``,
  ``sample.tool_calls``) and the expected answer (``item.ground_truth``).
  Without it ``azd ai eval init`` maps a custom rubric to ``sample.output_text``
  only. Every built-in gets an explicit mapping with its documented inputs only
  (Learn, agent evaluators, "Required inputs"); ``tool_definitions`` come from
  the dataset (``{{item.tool_definitions}}``) when the rows carry them.
  * No tools: rubric + ``builtin.task_adherence`` (query, response), not
    ``builtin.task_completion``, which scores correct refusals and escalations
    as failures.
  * Tool-using agent (rows carry ``tool_definitions``): rubric +
    ``builtin.tool_call_accuracy`` (query, response, ``tool_calls``,
    tool_definitions). ``builtin.task_adherence`` is not a default here: its
    judge never receives the tool calls (``"tool_calls": ""`` in every judge
    input of the Agentic Loop SDD run, v16-19, whatever the mapping), so it
    fails retrieval rows on "TOOL_CALLS is empty". ``--gate-builtin`` overrides.
* ``<agent>-optimizer-input``: optimizer rows, same rubric + task adherence,
  **no** ``dataMapping``. ``azd ai agent optimize --eval`` rejects an evaluator
  with ``dataMapping`` ("optimization cannot represent"). The held-out rows are
  never given to the optimizer.

Subcommands (stdlib only):

    split     golden.jsonl -> <agent>-optimize.jsonl + <agent>-heldout.jsonl
              (--tool-definitions tools.json adds them to every row)
    scaffold  write azure.eval.yaml (and raise the rubric pass_threshold to >= 0.7)
    validity  an eval run export -> VALID | INVALID (exit 3): a row with tool
              calls whose judge input carried empty TOOL_CALLS is not a result
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

MIN_ROWS = 50
HELDOUT_FRACTION = 0.3
MIN_RUBRIC_PASS_THRESHOLD = 0.7
TOOL_CALL_EVALUATOR = "builtin.tool_call_accuracy"
TASK_ADHERENCE = "builtin.task_adherence"
OPTIMIZER_BUILTIN = TASK_ADHERENCE
# Documented inputs per built-in (Learn, agent evaluators, "Required inputs").
BUILTIN_INPUTS = {
    "builtin.task_adherence": ("query", "response", "tool_definitions"),
    "builtin.intent_resolution": ("query", "response"),
    "builtin.task_completion": ("query", "response", "tool_definitions"),
    "builtin.tool_call_accuracy": ("query", "response", "tool_calls", "tool_definitions"),
    "builtin.tool_selection": ("query", "response", "tool_calls", "tool_definitions"),
    "builtin.tool_input_accuracy": ("query", "response", "tool_definitions"),
    "builtin.tool_output_utilization": ("query", "response", "tool_definitions"),
}
SOURCES = {"query": "{{item.query}}", "response": "{{sample.output_items}}",
           "tool_calls": "{{sample.tool_calls}}", "tool_definitions": "{{item.tool_definitions}}",
           "ground_truth": "{{item.ground_truth}}"}


def gate_mapping(tool_definitions: bool) -> tuple[tuple[str, str], ...]:
    """The custom rubric's trajectory mapping on the gate eval."""
    return (("query", SOURCES["query"]), ("response", SOURCES["response"]),
            ("ground_truth", SOURCES["ground_truth"]), ("tool_calls", SOURCES["tool_calls"]),
            ("tool_definitions", SOURCES["tool_definitions"] if tool_definitions else "{{sample.tool_definitions}}"))


GATE_MAPPING = gate_mapping(False)


def default_gate_builtins(tool_definitions: bool) -> list[str]:
    return [TOOL_CALL_EVALUATOR] if tool_definitions else [TASK_ADHERENCE]


def builtin_mapping(name: str, tool_definitions: bool) -> tuple[tuple[str, str], ...]:
    inputs = BUILTIN_INPUTS.get(name, ("query", "response"))
    return tuple((key, SOURCES[key]) for key in inputs if key != "tool_definitions" or tool_definitions)


def _rows(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for index, row in enumerate(rows):
        missing = [k for k in ("name", "query", "ground_truth") if not row.get(k)]
        if missing:
            raise ValueError(f"{path}:{index + 1}: row needs {', '.join(missing)}")
    names = [r["name"] for r in rows]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: duplicate row names")
    return rows


def split(rows: list[dict], fraction: float = HELDOUT_FRACTION) -> tuple[list[dict], list[dict]]:
    """Deterministic split stratified by ``category`` (else one stratum): each
    stratum sends at least one row to held-out when it has two or more."""
    strata: dict[str, list[dict]] = {}
    for row in rows:
        strata.setdefault(str(row.get("category", "")), []).append(row)
    optimize, heldout = [], []
    for key in sorted(strata):
        members = sorted(strata[key], key=lambda r: hashlib.sha256(r["name"].encode()).hexdigest())
        count = round(len(members) * fraction)
        if len(members) >= 2:
            count = max(1, min(count, len(members) - 1))
        heldout += members[:count]
        optimize += members[count:]
    order = {r["name"]: i for i, r in enumerate(rows)}
    return (sorted(optimize, key=lambda r: order[r["name"]]),
            sorted(heldout, key=lambda r: order[r["name"]]))


def _q(value: str) -> str:
    return json.dumps(value)


def render(agent: str, rubric: str, rubric_source: str, judge: str,
           optimize_file: str, heldout_file: str, *, tool_definitions: bool = False,
           gate_builtins: list[str] | None = None) -> str:
    """Render azure.eval.yaml. Paths are relative to the YAML file."""
    builtins = list(gate_builtins) if gate_builtins is not None else default_gate_builtins(tool_definitions)
    lines = [
        "# Generated by threadlight-evals scripts/eval_yaml.py. Commit it.",
        f"# {agent}-gate: held-out rows, trajectory-mapped rubric; the release gate.",
        f"# {agent}-optimizer-input: optimizer rows, no dataMapping; only for",
        f"#   azd ai agent optimize --eval {agent}-optimizer-input",
        "evaluators:",
        f"  - name: {rubric}",
        f"    source: {rubric_source}",
        "datasets:",
        f"  - name: {agent}-optimize",
        f"    file: {optimize_file}",
        f"  - name: {agent}-heldout",
        f"    file: {heldout_file}",
        "evals:",
    ]
    for name, dataset, mapped in ((f"{agent}-gate", f"{agent}-heldout", True),
                                  (f"{agent}-optimizer-input", f"{agent}-optimize", False)):
        lines += [
            f"  - name: {name}",
            f"    dataset: {dataset}",
            "    evaluationLevel: turn",
            "    evaluators:",
            f"      - evaluator: {rubric}",
        ]
        if mapped:
            # Stored mappings are immutable: a distinct criterion name keeps them apart.
            lines.append(f"        name: {rubric}-trajectory")
        lines += ["        initializationParameters:", f"          model: {judge}"]
        if mapped:
            lines.append("        dataMapping:")
            lines += [f"          {key}: {_q(value)}" for key, value in gate_mapping(tool_definitions)]
        for builtin in (builtins if mapped else [OPTIMIZER_BUILTIN]):
            lines += [f"      - evaluator: {builtin}"]
            if mapped:
                # Explicit documented inputs; a new criterion name, since the azd
                # default mapping (stored, immutable) added tool_calls.
                lines.append(f"        name: {builtin.split('.', 1)[1]}-mapped")
            lines += ["        initializationParameters:", f"          model: {judge}"]
            if mapped:
                lines.append("        dataMapping:")
                lines += [f"          {key}: {_q(value)}" for key, value in builtin_mapping(builtin, tool_definitions)]
        lines += [
            "    target:",
            "      type: agent",
            f"      name: {agent}",
        ]
    return "\n".join(lines) + "\n"


# --- validity: did the judge receive the tool calls? -----------------------------------

_EMPTY_TOOL_CALLS = re.compile(r'\\*"tool_calls\\*"\s*:\s*(?:\\*"\\*"|\[\s*\]|null)')
_REASON_EMPTY = re.compile(
    r"TOOL_CALLS\W{0,3}(?:\w+\W+){0,3}(?:is|are|was|were)\s+(?:empty|missing|absent)"
    r"|no tool calls (?:were )?(?:provided|recorded|shown)"
    r"|(?:retrieval|tool use) (?:is |was )?not corroborated", re.I)


def _row_has_tool_calls(source: dict) -> bool:
    calls = source.get("sample.tool_calls")
    if isinstance(calls, list) and calls:
        return True
    items = source.get("sample.output_items")
    return isinstance(items, list) and any(
        isinstance(i, dict) and str(i.get("type", "")).endswith(("function_call", "mcp_call", "tool_call"))
        for i in items)


def _judge_input(result: dict) -> str:
    props = result.get("properties") or {}
    text = props.get("sample_input")
    if not text:
        sample = result.get("sample") or {}
        text = json.dumps(sample.get("input")) if sample.get("input") is not None else ""
    return str(text or "")


def validity(export: dict) -> dict:
    """VALID | INVALID for an eval run export (``{"items": [...]}`` from the run's output items).

    A result is invalid when its row has tool calls and either the judge input
    carries an empty ``tool_calls`` field or the judge's reason says TOOL_CALLS
    was empty: the score measured a missing input, not the agent.
    """
    invalid, rows = [], 0
    for item in export.get("items") or []:
        source = item.get("datasource_item") or {}
        if not _row_has_tool_calls(source):
            continue
        rows += 1
        row = str(source.get("id") or source.get("name") or item.get("id") or "")
        for result in item.get("results") or []:
            name = str(result.get("name") or result.get("metric") or "")
            if _EMPTY_TOOL_CALLS.search(_judge_input(result)):
                invalid.append({"row": row, "evaluator": name, "why": "judge input: empty tool_calls"})
            elif _REASON_EMPTY.search(str(result.get("reason") or "")):
                invalid.append({"row": row, "evaluator": name, "why": "judge reason: empty TOOL_CALLS"})
    return {"verdict": "INVALID" if invalid else "VALID", "rows_with_tool_calls": rows, "invalid": invalid}


def _raise_threshold(rubric_path: Path) -> float | None:
    data = json.loads(rubric_path.read_text(encoding="utf-8"))
    current = data.get("pass_threshold")
    if not isinstance(current, (int, float)) or current < MIN_RUBRIC_PASS_THRESHOLD:
        data["pass_threshold"] = MIN_RUBRIC_PASS_THRESHOLD
        rubric_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return current
    return None


def _tool_definitions(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    tools = data.get("tools") if isinstance(data, dict) else data
    if not isinstance(tools, list) or not all(isinstance(t, dict) and t.get("name") for t in tools):
        raise ValueError(f"{path}: expected a list of tool definitions with a name")
    return tools


def _rows_have_tool_definitions(path: Path) -> bool:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            return bool(json.loads(line).get("tool_definitions"))
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("split", help="split a golden set into optimize and held-out files")
    sp.add_argument("golden", type=Path)
    sp.add_argument("--agent", required=True)
    sp.add_argument("--out-dir", type=Path, default=Path("evals/datasets"))
    sp.add_argument("--tool-definitions", type=Path,
                    help="JSON list of the agent's tool definitions, added to every row as tool_definitions")
    sc = sub.add_parser("scaffold", help="write evals/azure.eval.yaml")
    sc.add_argument("--agent", required=True)
    sc.add_argument("--rubric", required=True, help="custom rubric evaluator name")
    sc.add_argument("--rubric-file", type=Path, required=True, help="rubric JSON (from azd ai eval generate)")
    sc.add_argument("--judge-model", required=True)
    sc.add_argument("--evals-dir", type=Path, default=Path("evals"))
    sc.add_argument("--gate-builtin", action="append", default=None, metavar="EVALUATOR",
                    help="gate built-in evaluator(s) next to the rubric (repeatable); default: "
                         "builtin.tool_call_accuracy when the rows carry tool_definitions, else builtin.task_adherence")
    va = sub.add_parser("validity", help="VALID / INVALID verdict for an eval run export (exit 3 = INVALID)")
    va.add_argument("export", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "validity":
        verdict = validity(json.loads(args.export.read_text(encoding="utf-8")))
        print(json.dumps(verdict, indent=2))
        return 3 if verdict["verdict"] == "INVALID" else 0

    if args.cmd == "split":
        rows = _rows(args.golden)
        if args.tool_definitions:
            tools = _tool_definitions(args.tool_definitions)
            rows = [{**row, "tool_definitions": tools} for row in rows]
        optimize, heldout = split(rows)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        for name, part in (("optimize", optimize), ("heldout", heldout)):
            (args.out_dir / f"{args.agent}-{name}.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in part), encoding="utf-8")
        print(f"{len(rows)} rows -> optimize {len(optimize)}, held-out {len(heldout)}")
        if len(rows) < MIN_ROWS:
            print(f"WARNING: {len(rows)} golden rows < {MIN_ROWS}; EVAL-107 stays must-fix", file=sys.stderr)
        return 0

    evals_dir = args.evals_dir
    datasets = evals_dir / "datasets"
    for part in ("optimize", "heldout"):
        if not (datasets / f"{args.agent}-{part}.jsonl").is_file():
            print(f"missing {datasets}/{args.agent}-{part}.jsonl; run `split` first", file=sys.stderr)
            return 2
    rubric = args.rubric_file.resolve()
    raised = _raise_threshold(rubric)
    source = Path(os.path.relpath(rubric, evals_dir.resolve())).as_posix()
    tool_definitions = _rows_have_tool_definitions(datasets / f"{args.agent}-heldout.jsonl")
    text = render(args.agent, args.rubric, source if source.startswith("..") else f"./{source}",
                  args.judge_model, f"./datasets/{args.agent}-optimize.jsonl",
                  f"./datasets/{args.agent}-heldout.jsonl", tool_definitions=tool_definitions,
                  gate_builtins=args.gate_builtin)
    (evals_dir / "azure.eval.yaml").write_text(text, encoding="utf-8")
    if raised is not None:
        print(f"rubric pass_threshold {raised} -> {MIN_RUBRIC_PASS_THRESHOLD}")
    print(f"wrote {evals_dir / 'azure.eval.yaml'}: {args.agent}-gate, {args.agent}-optimizer-input")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
