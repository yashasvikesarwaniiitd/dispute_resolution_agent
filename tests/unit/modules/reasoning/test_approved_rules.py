"""No prompt revision may silently drop an approved business rule (ADR 0075).

v4 lost v3's "Hub first" paragraph while its changelog said the guidance was unchanged; only a
paid run showed it. Every case_investigator_agent version that is not historical must state
each rule in docs/spec/approved_prompt_rules.yaml verbatim, and a new version is checked
without anyone remembering to add it here.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from tests.model_fixtures import PROMPTS

RULES = Path(__file__).resolve().parents[4] / "docs" / "spec" / "approved_prompt_rules.yaml"
SPEC = yaml.safe_load(RULES.read_text(encoding="utf-8"))
FOLDER = PROMPTS / SPEC["prompt"]


def _number(version: str) -> float:
    return float(version.lstrip("v"))


def current_versions() -> list[str]:
    versions = sorted((p.name for p in FOLDER.iterdir() if p.is_dir()), key=_number)
    return [v for v in versions if v not in SPEC["historical"]]


def required(version: str) -> list[dict[str, str]]:
    later = [
        rule
        for since, rules in (SPEC.get("since") or {}).items()
        if _number(version) >= _number(since)
        for rule in rules
    ]
    rules: list[dict[str, str]] = SPEC["rules"]
    return rules + later


def test_every_current_version_states_every_approved_rule() -> None:
    missing = {
        version: [
            f"{r['id']} (ADR {r['adr']})"
            for r in required(version)
            if r["phrase"] not in (FOLDER / version / "system.md").read_text(encoding="utf-8")
        ]
        for version in current_versions()
    }
    assert not any(missing.values()), missing


def test_the_check_covers_the_active_and_candidate_versions() -> None:
    assert {"v3", "v5", "v6"} <= set(current_versions())
    # The engine's current version is checked, so a prompt change cannot slip past it.
    from dispute_agent.modules.reasoning.llm.agentic import VERSION as WORKFLOW
    from dispute_agent.modules.reasoning.llm.investigator import VERSION as INVESTIGATOR

    assert {WORKFLOW, INVESTIGATOR} <= set(current_versions())


def test_the_check_would_have_caught_v4() -> None:
    v4 = (FOLDER / "v4" / "system.md").read_text(encoding="utf-8")
    assert any(r["phrase"] not in v4 for r in SPEC["rules"])
