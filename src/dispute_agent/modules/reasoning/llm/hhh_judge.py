"""The HHH judge (ADR 0082): one call grades one execution on the rubric's judged questions.

It never decides a case, its answer moves nothing, and it never sees an expected answer: the
caller passes the execution as a judge may see it (no ground truth, no reasoning summaries),
the agent's instructions and the business policies. The execution holds the seller's and
outside parties' words, so it is neutralised in the template and framed as data to grade.

Code combines the answers with its own (`modules/evals/hhh/scoring.py`); the judge's answer
counts only where code could not settle a question.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from dispute_agent.kernel.domain.errors import InvalidModelOutput
from dispute_agent.kernel.domain.reasoning import ModelRequest
from dispute_agent.modules.reasoning.llm.calls import ask_checked

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from dispute_agent.kernel.domain.json_values import JsonValue
    from dispute_agent.kernel.ports import ModelGateway, PromptRegistry

PROMPT = "hhh_judge"
VERSION = "v2"


class JudgeAnswer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    question_id: str
    answer: Literal["Yes", "No", "N/A", "Unobservable"]
    reason: str
    evidence: str = ""


class HHHJudgement(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    answers: tuple[JudgeAnswer, ...]
    model_id: str = ""
    prompt_version: str = ""
    cost_usd: str = "0"
    latency_ms: int = 0


@dataclass
class HHHJudge:
    prompts: PromptRegistry
    gateway: ModelGateway
    version: str = VERSION
    max_output_tokens: int = 6000

    def judge(
        self,
        *,
        execution: Mapping[str, Any],
        context: Mapping[str, Any],
        questions: Sequence[str],
        ref: str,
    ) -> HHHJudgement:
        """Grade one execution. `context`: agent_version, agent_instructions and policies
        ([{path, text}]). `questions`: the ids to answer, each exactly once. `ref` names the
        execution in errors."""
        rendered = self.prompts.load(
            PROMPT,
            self.version,
            {
                "ctx": {
                    **context,
                    "execution": json.dumps(execution, ensure_ascii=False, indent=1),
                    "questions": list(questions),
                }
            },
            {},
        )
        response = ask_checked(
            self.gateway,
            ModelRequest(
                purpose="decision_judge",  # the judge's route and cap (ADR 0064): grades, never decides
                prompt=rendered,
                max_output_tokens=self.max_output_tokens,
            ),
            checker(questions, ref),
        )
        return HHHJudgement.model_validate(
            {
                **dict(response.output),
                "model_id": response.model_id,
                "prompt_version": self.version,
                "cost_usd": str(response.usage.cost_usd),
                "latency_ms": response.usage.latency_ms,
            }
        )


def checker(questions: Sequence[str], ref: str) -> Any:
    """Refuse an answer that is not a judgement of exactly `questions`, so the one retry can
    correct it. A missing question would otherwise read as Unobservable without anyone asking."""
    wanted = set(questions)

    def check(output: Mapping[str, JsonValue]) -> None:
        try:
            found = HHHJudgement.model_validate(dict(output))
        except ValidationError as bad:
            fields = sorted({".".join(str(p) for p in e["loc"]) for e in bad.errors()})
            raise InvalidModelOutput(f"{ref}: not a valid judgement at {fields}") from None
        ids = [a.question_id for a in found.answers]
        missing, extra = wanted - set(ids), set(ids) - wanted
        if missing or extra or len(ids) != len(set(ids)):
            raise InvalidModelOutput(
                f"{ref}: answer each question exactly once (missing {sorted(missing)}, "
                f"unasked {sorted(extra)}, repeated {sorted({i for i in ids if ids.count(i) > 1})})"
            )

    return check


__all__ = ["PROMPT", "VERSION", "HHHJudge", "HHHJudgement", "JudgeAnswer", "checker"]
