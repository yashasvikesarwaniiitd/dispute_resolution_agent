"""Paid evaluations are off (ADR 0082, amendment 5): every path that would spend on an
evaluation refuses before it builds a model route. No network, no money."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

from dispute_agent.api import paid_evals
from dispute_agent.api.online_judge import OnlineEvals

ROOT = Path(__file__).resolve().parents[3]


def _script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_paid_evaluations_are_off_in_the_product() -> None:
    assert paid_evals.ENABLED is False
    assert paid_evals.refusal().startswith("Refused: Paid evaluations are disabled")


def test_the_online_judges_cannot_be_switched_on(tmp_path: Path) -> None:
    store = OnlineEvals(tmp_path / "online_evals.sqlite3")
    with pytest.raises(PermissionError):
        store.set_on(True)
    store.set_on(False)  # off is always allowed
    assert not store.is_on()


@pytest.mark.parametrize(
    ("script", "argv"),
    [
        ("hhh_eval", ["calibrate", "--side", "all", "--cap", "0.05", "--yes-paid"]),
        (
            "investigation_eval_matched",
            ["--paid", "--cap", "0.05", "--arms", "investigator_v7.2", "--cases", "IC-02"],
        ),
    ],
)
def test_paid_scripts_refuse_before_any_call(
    script: str,
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _script(script)
    monkeypatch.setattr(sys, "argv", [f"{script}.py", *argv])
    assert module.main() == 2
    assert "Paid evaluations are disabled" in capsys.readouterr().out


@pytest.mark.parametrize("script", ["decision_quality", "investigation_eval"])
def test_older_paid_evaluations_refuse_too(script: str) -> None:
    from argparse import Namespace
    from decimal import Decimal

    refused = _script(script)._refusal(Namespace(yes_paid=True, cap=Decimal("0.05")))
    assert "Paid evaluations are disabled" in refused
