"""Resolve SPEC ``agent_type`` against ``runtime-policy.json`` (Foundry Copilot harness opt-in).

The Foundry Microsoft Copilot harness (a prompt agent with ``harness.type:
microsoft_copilot_preview``) is preview. ``agent_type: harness`` resolves to
``harness`` only when the user opted in explicitly (``harness_opt_in_source: user``
with ``harness_opt_in_evidence``), acknowledged the preview and answered every
``harness_fit`` question without hitting a disqualifier. An agent-written value, a
missing field, an unknown fit answer or any disqualifier resolves to the hosted
default (``skills/_shared/foundry-only-agents.md`` item 2d).

``fit_verdict`` answers the separate pre-sales question "would the harness fit?"
from the ``harness_fit`` answers alone (used by threadlight-qualify and the design
template), without implying any opt-in.

``resolve_autopilot`` and ``autopilot_fit_verdict`` do the same for a Foundry
autopilot blueprint (preview, item 2e): ``autopilot_publish: blueprint`` keeps
``agent_type: hosted`` and resolves to ``blueprint`` only on the user's explicit,
preview-acknowledged opt-in with an ``autopilot_fit`` record and no disqualifier.
Unknown tenant prerequisites (Frontier, licences, seats, approver) do not refuse
the design; they keep ``publish_ready`` false.

Stdlib only, so blueprint tests, generate_only and the Cowork qualify bundle can
all call it.

CLI: ``python skills/_shared/agent_type_policy.py --spec specs/SPEC.md [--json | --verdict-md |
--autopilot-json | --autopilot-verdict-md | --foundation specs/foundation.md --model-gateway-json]``

``resolve_model_gateway`` is the Citadel model-path gate: when SPEC § 11b makes the hub
mandatory for model traffic and ``specs/foundation.md`` keeps the Copilot SDK, the design
stops until the SE chooses MAF or declares an alternative route (never proven here).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

POLICY_PATH = Path(__file__).resolve().parents[1] / "threadlight-design" / "references" / "runtime-policy.json"
_NULLS = ("", "null", "~", "none")


def load_policy(path: Path = POLICY_PATH) -> dict[str, Any]:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    # Cowork qualify bundle: the policy rides inside cost-runtime.zip as package data.
    from importlib import resources
    return json.loads(resources.files("harness_policy").joinpath("runtime-policy.json").read_text(encoding="utf-8"))


def _clean(raw: str, nulls: tuple[str, ...] = _NULLS) -> str | None:
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        end = raw.find(raw[0], 1)
        value = raw[1:end] if end > 0 else raw[1:]
    else:
        value = raw.split(" #", 1)[0].strip()
    return None if value.lower() in nulls else value


def spec_scalar(spec: str, key: str) -> str | None:
    """Top-level ``key: value`` from SPEC YAML; quoted values keep a ``#``, comments are dropped."""
    m = re.search(rf"^{re.escape(key)}:[ \t]*(.*)$", spec, re.M)
    return _clean(m.group(1)) if m else None


def spec_mapping(spec: str, key: str) -> dict[str, str | None] | None:
    """A one-level ``key:`` mapping (indented ``child: value`` lines) from SPEC YAML, or None."""
    m = re.search(rf"^{re.escape(key)}:[ \t]*(?:#.*)?$", spec, re.M)
    if not m:
        return None
    values: dict[str, str | None] = {}
    indent: int | None = None
    for line in spec[m.end():].splitlines()[1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        depth = len(line) - len(line.lstrip())
        if indent is not None and depth > indent:
            continue  # nested list items or mappings under a child (e.g. access_contracts)
        child = re.match(r"^[ \t]+([A-Za-z_][\w-]*):[ \t]*(.*)$", line)
        if not child or (indent is not None and depth != indent):
            break
        indent = depth
        # "none" is a real answer here (e.g. consequential_write_seam: none), not a null.
        values[child.group(1)] = _clean(child.group(2), ("", "null", "~"))
    return values


def _norm_region(value: str | None) -> str:
    return re.sub(r"[\s_-]", "", (value or "").lower())


def _bool(value: str | None) -> bool | None:
    lowered = (value or "").lower()
    return True if lowered == "true" else False if lowered == "false" else None


def evaluate_fit(fit: dict[str, Any], hosting: dict[str, Any], voice_frontend: str | None = None) -> list[dict[str, str]]:
    """Disqualifiers hit by the ``harness_fit`` answers; a missing or unknown answer is a hit."""
    hits: list[dict[str, str]] = []
    for rule in hosting["harness_disqualifiers"]:
        raw = fit.get(rule["fit_field"])
        answer = raw if raw is None or isinstance(raw, str) else str(raw).lower()
        if "disqualifies_unless" in rule:
            hit = _bool(answer) is not rule["disqualifies_unless"]
        elif "allowed_values_ref" in rule:
            allowed = {_norm_region(v) for v in hosting[rule["allowed_values_ref"]]}
            hit = _norm_region(answer) not in allowed
        else:
            hit = (answer or "").lower() not in rule["allowed_values"]
        for spec_key, spec_value in (rule.get("also_when_spec") or {}).items():
            hit = hit or (spec_key == "voice_frontend" and (voice_frontend or "").lower() == spec_value)
        if hit:
            hits.append({"id": rule["id"], "reason": f"{rule['id']}: harness_fit.{rule['fit_field']}={raw!r} ({rule['reason']})"})
    return hits


def fit_verdict(fit: dict[str, Any] | None, policy: dict[str, Any] | None = None,
                voice_frontend: str | None = None) -> dict[str, Any]:
    """``{verdict, reasons, disqualifiers, advisories}`` for the harness fit answers.

    ``not-assessed`` when no answer was recorded, ``not-fit`` on any disqualifier
    (including an unknown answer), else ``fit``. A fit verdict is not an opt-in.
    """
    hosting = (policy or load_policy())["agent_hosting"]
    if not fit:
        return {"verdict": "not-assessed", "reasons": [], "disqualifiers": [], "advisories": []}
    hits = evaluate_fit(fit, hosting, voice_frontend)
    advisories = []
    for question in hosting["harness_fit_questions"]:
        advisory = question.get("advisory_when")
        if advisory is not None and str(fit.get(question["field"])).lower() == str(advisory).lower():
            advisories.append(question["advisory"])
    return {"verdict": "not-fit" if hits else "fit", "reasons": [h["reason"] for h in hits],
            "disqualifiers": [h["id"] for h in hits], "advisories": advisories}


def verdict_markdown(verdict: dict[str, Any]) -> str:
    """The SPEC § 11e "Harness fit verdict" block (design template)."""
    lines = [f"**Harness fit verdict: {verdict['verdict']}**", "", "| Reason | Kind |", "| --- | --- |"]
    lines += [f"| {r} | disqualifier |" for r in verdict["reasons"]]
    lines += [f"| {a} | advisory |" for a in verdict["advisories"]]
    if not verdict["reasons"] and not verdict["advisories"]:
        lines.append("| no disqualifier hit | - |" if verdict["verdict"] == "fit" else "| harness_fit not answered | - |")
    return "\n".join(lines) + "\n"


def resolve(spec: str, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return ``{requested, agent_type, reasons, disqualifiers}`` for the SPEC text."""
    hosting = (policy or load_policy())["agent_hosting"]
    requested = (spec_scalar(spec, "agent_type") or hosting["default"]).lower()
    result: dict[str, Any] = {"requested": requested, "agent_type": requested, "reasons": [], "disqualifiers": []}
    if requested != "harness":
        return result

    reasons: list[str] = []
    if (spec_scalar(spec, "harness_opt_in_source") or "").lower() not in hosting["harness_opt_in_source_allowed"]:
        reasons.append("harness_opt_in_source must be 'user' (an agent-written agent_type: harness is not an opt-in)")
    if not spec_scalar(spec, "harness_opt_in_evidence"):
        reasons.append("harness_opt_in_evidence (quote of the user's request) is missing")
    if (spec_scalar(spec, "preview_acknowledged") or "").lower() != "true":
        reasons.append("preview_acknowledged must be true (the Copilot harness is preview)")
    fit = spec_mapping(spec, "harness_fit")
    if not fit:
        reasons.append("harness_fit record is missing")
        fit = {}

    hits = evaluate_fit(fit, hosting, voice_frontend=spec_scalar(spec, "voice_frontend"))
    disqualifiers = [hit["id"] for hit in hits]
    reasons += [hit["reason"] for hit in hits]

    result["reasons"], result["disqualifiers"] = reasons, disqualifiers
    if reasons:
        result["agent_type"] = hosting["refusal_route"]
    return result


def _rule_hit(rule: dict[str, Any], raw: Any, hosting: dict[str, Any]) -> bool:
    answer = raw if raw is None or isinstance(raw, str) else str(raw).lower()
    if "disqualifies_unless" in rule:
        return _bool(answer) is not rule["disqualifies_unless"]
    if "required_value" in rule:
        return _bool(answer) is not rule["required_value"]
    return (answer or "").lower() not in rule["allowed_values"]


def autopilot_fit_verdict(fit: dict[str, Any] | None, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{verdict, reasons, disqualifiers, advisories, pending_prerequisites, publish_ready}``.

    ``not-assessed`` without answers, ``not-fit`` on any disqualifier (an unknown answer
    is a hit), else ``fit``. Tenant prerequisites that are false or unknown are listed in
    ``pending_prerequisites`` and keep ``publish_ready`` false. A fit verdict is not an
    opt-in (skills/_shared/foundry-only-agents.md item 2e).
    """
    hosting = (policy or load_policy())["agent_hosting"]
    empty = {"verdict": "not-assessed", "reasons": [], "disqualifiers": [], "advisories": [],
             "pending_prerequisites": [rule["id"] for rule in hosting["autopilot_prerequisites"]],
             "publish_ready": False}
    if not fit:
        return empty
    reasons, disqualifiers, pending, advisories = [], [], [], []
    for rule in hosting["autopilot_disqualifiers"]:
        raw = fit.get(rule["fit_field"])
        if _rule_hit(rule, raw, hosting):
            disqualifiers.append(rule["id"])
            reasons.append(f"{rule['id']}: autopilot_fit.{rule['fit_field']}={raw!r} ({rule['reason']})")
    for rule in hosting["autopilot_prerequisites"]:
        if _rule_hit(rule, fit.get(rule["fit_field"]), hosting):
            pending.append(rule["id"])
    for question in hosting["autopilot_fit_questions"]:
        advisory = question.get("advisory_when")
        if advisory is not None and str(fit.get(question["field"])).lower() == str(advisory).lower():
            advisories.append(question["advisory"])
    return {"verdict": "not-fit" if disqualifiers else "fit", "reasons": reasons, "disqualifiers": disqualifiers,
            "advisories": advisories, "pending_prerequisites": pending,
            "publish_ready": not disqualifiers and not pending}


def autopilot_verdict_markdown(verdict: dict[str, Any], policy: dict[str, Any] | None = None) -> str:
    """The SPEC § 11e "Autopilot fit verdict" block (design template)."""
    hosting = (policy or load_policy())["agent_hosting"]
    prereq = {rule["id"]: rule["reason"] for rule in hosting["autopilot_prerequisites"]}
    lines = [f"**Autopilot fit verdict: {verdict['verdict']}** (tenant-ready: "
             f"{'yes' if verdict['publish_ready'] else 'no'})", "", "| Reason | Kind |", "| --- | --- |"]
    lines += [f"| {r} | disqualifier |" for r in verdict["reasons"]]
    lines += [f"| {p}: {prereq[p]} | pending prerequisite |" for p in verdict["pending_prerequisites"]]
    lines += [f"| {a} | advisory |" for a in verdict["advisories"]]
    if len(lines) == 4:
        lines.append("| no disqualifier hit | - |")
    return "\n".join(lines) + "\n"


def resolve_autopilot(spec: str, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{requested, autopilot_publish, reasons, disqualifiers, advisories, pending_prerequisites, publish_ready}``."""
    policy = policy or load_policy()
    hosting = policy["agent_hosting"]
    requested = (spec_scalar(spec, "autopilot_publish") or hosting["autopilot_publish_default"]).lower()
    result: dict[str, Any] = {"requested": requested, "autopilot_publish": "none", "reasons": [],
                              "disqualifiers": [], "advisories": [], "pending_prerequisites": [],
                              "publish_ready": False}
    if requested not in hosting["autopilot_publish_values"]:
        result["reasons"].append(f"autopilot_publish must be one of {hosting['autopilot_publish_values']}")
        return result
    if requested == "none":
        return result

    reasons: list[str] = []
    kinds = resolve(spec, policy)
    if {kinds["requested"], kinds["agent_type"]} != {hosting["autopilot_requires_agent_type"]}:
        reasons.append(f"agent_type {kinds['requested']!r}: only a Foundry hosted agent can be published "
                       "as an autopilot blueprint")
    if (spec_scalar(spec, "autopilot_opt_in_source") or "").lower() not in hosting["autopilot_opt_in_source_allowed"]:
        reasons.append("autopilot_opt_in_source must be 'user' (an agent-written autopilot_publish is not an opt-in)")
    if not spec_scalar(spec, "autopilot_opt_in_evidence"):
        reasons.append("autopilot_opt_in_evidence (quote of the user's request) is missing")
    if (spec_scalar(spec, "preview_acknowledged") or "").lower() != "true":
        reasons.append("preview_acknowledged must be true (Foundry autopilots are preview)")
    fit = spec_mapping(spec, "autopilot_fit")
    if not fit:
        reasons.append("autopilot_fit record is missing")
    verdict = autopilot_fit_verdict(fit or {"_": None}, policy)
    reasons += verdict["reasons"]
    result.update({"reasons": reasons, "disqualifiers": verdict["disqualifiers"], "advisories": verdict["advisories"],
                   "pending_prerequisites": verdict["pending_prerequisites"]})
    if not reasons:
        result["autopilot_publish"] = "blueprint"
        result["publish_ready"] = verdict["publish_ready"]
    return result


def _yes(value: str | None) -> bool | None:
    lowered = (value or "").lower()
    return True if lowered in ("yes", "true") else False if lowered in ("no", "false") else None


def resolve_model_gateway(spec: str, foundation: str | None, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Citadel model-path gate: SPEC § 11b against the framework locked in ``specs/foundation.md``.

    Returns ``{verdict, framework, choices, reasons, advisories, proven}``. ``verdict`` is
    ``not-applicable`` (no mandatory hub model path), ``ok`` (MAF), ``stop`` (the SE must
    choose ``switch-to-maf`` or ``declared-alternative-route``) or ``alternative-declared``
    (the SE's declared route, never proven by this check). A missing foundation means the
    policy default framework.
    """
    policy = policy or load_policy()
    rule = policy["model_gateway_constraints"]["copilot_sdk_citadel_model_path"]
    raw = (spec_scalar(foundation, "framework") if foundation else None) or policy["default"]["framework"]
    framework = policy.get("framework_aliases", {}).get(raw, raw)
    hub = spec_mapping(spec, "governance_hub") or {}
    result: dict[str, Any] = {"verdict": "not-applicable", "framework": framework, "choices": [],
                              "reasons": [], "advisories": [], "proven": None}
    if _yes(hub.get("required")) is not True or _yes(hub.get("model_traffic_via_hub")) is False:
        return result
    if framework != rule["framework"]:
        result["verdict"] = "ok"
        result["advisories"].append(
            f"MAF hosted agent resolving the Citadel Foundry connection (connectionName/model): "
            f"{rule['maf_hosted_connection_resolution']} ({rule['maf_hosted_connection_resolution_note']})")
        return result

    reasons = [f"governance_hub.model_traffic_via_hub={hub.get('model_traffic_via_hub')!r} with framework "
               f"{framework}: {rule['reason']} Evidence: \"{rule['evidence']['quote']}\" ({rule['evidence']['url']})"]
    route = (hub.get("copilot_sdk_model_route") or "").lower()
    source = (hub.get("copilot_sdk_route_source") or "").lower()
    if route not in rule["resolution_values"]:
        reasons.append("governance_hub.copilot_sdk_model_route is not set: the SE must choose "
                       + " or ".join(rule["resolution_values"]))
    elif source not in rule["resolution_source_allowed"] or not hub.get("copilot_sdk_route_evidence"):
        reasons.append("copilot_sdk_route_source must be 'user' with copilot_sdk_route_evidence "
                       "(the agent never chooses the route)")
    elif route == "switch-to-maf":
        reasons.append(f"switch-to-maf chosen but specs/foundation.md still has framework {framework}: "
                       f"{rule['switch_to_maf_requires']}")
    else:
        alternative = hub.get("copilot_sdk_alternative_route")
        known = rule["known_alternatives"].get(alternative or "", {})
        if not alternative:
            reasons.append("declared-alternative-route needs copilot_sdk_alternative_route")
        elif known.get("satisfies_hub_mandate") is False:
            reasons.append(f"{alternative}: {known['description']}")
        else:
            status = known.get("status", rule["other_alternative_status"])
            result.update({"verdict": "alternative-declared", "proven": False,
                           "advisories": [f"{alternative}: {status}, not proven by this check; live positive and "
                                          "negative evidence is required before claiming hub governance of "
                                          "model traffic"]})
            return result
    result.update({"verdict": "stop", "choices": list(rule["resolution_values"]), "reasons": reasons})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve SPEC agent_type against runtime-policy.json")
    parser.add_argument("--spec", required=True, help="path to specs/SPEC.md")
    parser.add_argument("--json", action="store_true", help="print the full JSON result")
    parser.add_argument("--verdict-md", action="store_true", help="print the SPEC § 11e harness fit verdict block")
    parser.add_argument("--autopilot-json", action="store_true", help="print the autopilot blueprint resolution")
    parser.add_argument("--autopilot-verdict-md", action="store_true",
                        help="print the SPEC § 11e autopilot fit verdict block")
    parser.add_argument("--foundation", help="path to specs/foundation.md (framework for --model-gateway-json)")
    parser.add_argument("--model-gateway-json", action="store_true",
                        help="print the Citadel model-path gate (SPEC § 11b vs the foundation framework)")
    args = parser.parse_args(argv)
    spec = Path(args.spec).read_text(encoding="utf-8")
    if args.model_gateway_json:
        foundation = Path(args.foundation) if args.foundation else None
        text = foundation.read_text(encoding="utf-8") if foundation and foundation.is_file() else None
        print(json.dumps(resolve_model_gateway(spec, text), indent=2, ensure_ascii=False))
        return 0
    if args.autopilot_json:
        print(json.dumps(resolve_autopilot(spec), indent=2))
        return 0
    if args.autopilot_verdict_md:
        print(autopilot_verdict_markdown(autopilot_fit_verdict(spec_mapping(spec, "autopilot_fit"))), end="")
        return 0
    if args.verdict_md:
        print(verdict_markdown(fit_verdict(spec_mapping(spec, "harness_fit"),
                                           voice_frontend=spec_scalar(spec, "voice_frontend"))), end="")
        return 0
    result = resolve(spec)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(result["agent_type"] + ("" if not result["reasons"] else " (" + "; ".join(result["reasons"]) + ")"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
