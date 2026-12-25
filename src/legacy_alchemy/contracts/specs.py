"""Contracts for the Analyst and Reviewer agents (platform-v1 task 15).

An agent's output is validated twice. Its shape is checked by the models below
(fields, types, rule ids, at least one citation per rule). Then
`validate_spec` and `validate_review` check it against the input the run was
given: the cited files, their line ranges and the module's source hash. Every
error names the field that failed (R6.4); an error inside a rule also names
the rule (R5.1).

The tables in migration 0006 store these models; the workflow writes them
(task 17).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Annotated, Any, Final, Literal, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

ANALYST_INPUT: Final = "analyst-input@1"
ANALYST_OUTPUT: Final = "analyst-output@1"
REVIEWER_INPUT: Final = "reviewer-input@1"
REVIEWER_OUTPUT: Final = "reviewer-output@1"

#: BR-<MODULE>-NNN, for example BR-CBACT04C-003
RULE_ID_PATTERN = r"^BR-[A-Z0-9][A-Z0-9_$#@-]*-\d{3}$"

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
RuleId = Annotated[str, StringConstraints(pattern=RULE_ID_PATTERN)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
RunId = Annotated[int, Field(ge=1)]
Confidence = Literal["high", "medium", "low"]

UNKNOWN = "unknown"


class ContractError(ValueError):
    """Output that does not meet its contract. `errors` name the failing
    fields, for example `rules[0] (BR-X-001).citations: ...`."""

    def __init__(self, contract: str, errors: list[str]) -> None:
        self.contract = contract
        self.errors = tuple(errors)
        super().__init__(f"{contract}: " + "; ".join(errors))


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------------------------------------------------------
# Analyst
# ---------------------------------------------------------------------------


class ContextFile(_Contract):
    """A file the module's context includes: its own source file, or one it
    includes (a copybook). Hash and length as when the context was issued."""

    path: Text
    sha256: Sha256
    lines: int = Field(ge=0)


class AnalystInput(_Contract):
    contract: Literal["analyst-input@1"] = ANALYST_INPUT
    run_id: RunId
    module_path: Text
    language: Text
    files: tuple[ContextFile, ...] = Field(min_length=1)
    #: units, calls, data access, dependency specs ... as the service builds them
    context: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _files(self) -> AnalystInput:
        paths = [f.path for f in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("files: a path is listed twice")
        if self.module_path not in paths:
            raise ValueError("files: the module's own file is missing")
        return self

    def file(self, path: str) -> ContextFile | None:
        return next((f for f in self.files if f.path == path), None)

    @property
    def source_sha256(self) -> str:
        own = self.file(self.module_path)
        assert own is not None  # checked by _files
        return own.sha256


class Citation(_Contract):
    path: Text
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

    @model_validator(mode="after")
    def _range(self) -> Citation:
        if self.end_line < self.start_line:
            raise ValueError("end_line is before start_line")
        return self


class Rule(_Contract):
    id: RuleId
    title: Text
    statement: Text
    citations: tuple[Citation, ...] = Field(min_length=1)
    confidence: Confidence


class AnalystContent(_Contract):
    """What the Analyst agent returns: the spec's content only. The workflow
    adds the run, the module and the source hash (`AnalystOutput.of`), so an
    agent cannot claim another run or echo a hash it did not check."""

    purpose: Text
    responsibilities: tuple[Text, ...] = Field(min_length=1)
    rules: tuple[Rule, ...] = ()  # none: the module has no business rules
    inputs_outputs: Text
    data_access: tuple[Text, ...] = ()
    error_handling: Text
    migration_notes: Text
    open_questions: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def _unique_rules(self) -> AnalystContent:
        ids = [r.id for r in self.rules]
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise ValueError(f"rules: {', '.join(twice)} used more than once")
        return self


class AnalystOutput(AnalystContent):
    """An L1 module spec (ARCHITECTURE.md section 7): the content plus what
    the workflow knows about the run."""

    contract: Literal["analyst-output@1"] = ANALYST_OUTPUT
    run_id: RunId
    module_path: Text
    source_sha256: Sha256

    @classmethod
    def of(cls, content: AnalystContent, given: AnalystInput) -> AnalystOutput:
        return cls(
            **content.model_dump(),
            run_id=given.run_id,
            module_path=given.module_path,
            source_sha256=given.source_sha256,
        )


# ---------------------------------------------------------------------------
# Reviewer
# ---------------------------------------------------------------------------


class Finding(_Contract):
    """A problem the Reviewer found, about one rule or one field."""

    rule_id: RuleId | None = None
    field: Text | None = None
    problem: Text

    @model_validator(mode="after")
    def _about_something(self) -> Finding:
        if self.rule_id is None and self.field is None:
            raise ValueError("a finding names a rule_id or a field")
        return self


class ReviewerInput(_Contract):
    contract: Literal["reviewer-input@1"] = REVIEWER_INPUT
    run_id: RunId
    spec: AnalystOutput
    files: tuple[ContextFile, ...] = Field(min_length=1)
    #: parts of the module that no rule cites (services/coverage.py)
    not_cited: tuple[dict[str, Any], ...] = ()

    @model_validator(mode="after")
    def _not_the_author(self) -> ReviewerInput:
        if self.run_id == self.spec.run_id:
            raise ValueError("run_id: a run may not review the spec it wrote")
        return self


class ReviewContent(_Contract):
    """What the Reviewer agent returns: its verdict and findings only."""

    verdict: Literal["accept", "reject"]
    findings: tuple[Finding, ...] = ()

    @model_validator(mode="after")
    def _verdict(self) -> ReviewContent:
        if self.verdict == "reject" and not self.findings:
            raise ValueError("findings: a rejection needs at least one finding")
        return self


class ReviewerOutput(ReviewContent):
    contract: Literal["reviewer-output@1"] = REVIEWER_OUTPUT
    run_id: RunId
    spec_run_id: RunId  # the Analyst run that wrote the reviewed spec

    @model_validator(mode="after")
    def _not_the_author(self) -> ReviewerOutput:
        if self.run_id == self.spec_run_id:
            raise ValueError("run_id: a run may not review the spec it wrote")
        return self

    @classmethod
    def of(cls, content: ReviewContent, given: ReviewerInput) -> ReviewerOutput:
        return cls(
            **content.model_dump(), run_id=given.run_id, spec_run_id=given.spec.run_id
        )


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------


class RunCost(_Contract):
    """Usage of one run. None means the runner did not report it (R8.3)."""

    run_id: RunId | None = None
    stage: Text
    module_path: Text | None = None
    agent: Text
    model: Text | None = None
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)

    def shown(self) -> dict[str, str]:
        """Tokens and cost for display: "unknown" when not reported, never 0."""
        return {
            "input_tokens": shown(self.input_tokens),
            "output_tokens": shown(self.output_tokens),
            "cost_usd": shown(self.cost_usd, "{:.4f}"),
        }


def shown(value: float | None, fmt: str = "{}") -> str:
    return UNKNOWN if value is None else fmt.format(value)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_M = TypeVar("_M", bound=_Contract)


def _location(loc: tuple[int | str, ...], raw: Any) -> str:
    """`rules[0] (BR-X-001).citations[1].end_line` from a Pydantic location."""
    out = ""
    node = raw
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
            node = (
                node[part]
                if isinstance(node, list | tuple) and part < len(node)
                else None
            )
            if isinstance(node, Mapping) and isinstance(node.get("id"), str):
                out += f" ({node['id']})"
        else:
            out += f".{part}" if out else str(part)
            node = node.get(part) if isinstance(node, Mapping) else None
    return out


def parse(model: type[_M], data: Mapping[str, Any] | str | bytes) -> _M:
    """*data* (a mapping or JSON) as *model*, or ContractError naming the
    failing fields."""
    contract = (
        str(model.model_fields["contract"].default)
        if "contract" in model.model_fields
        else model.__name__
    )
    try:
        raw = json.loads(data) if isinstance(data, str | bytes) else data
    except json.JSONDecodeError as exc:
        raise ContractError(contract, [f"not JSON: {exc}"]) from exc
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        errors = []
        for e in exc.errors():
            where = _location(tuple(e["loc"]), raw)
            message = str(e["msg"]).removeprefix("Value error, ")
            errors.append(f"{where}: {message}" if where else message)
        raise ContractError(contract, errors) from exc


def module_key(module_path: str) -> str:
    """The <MODULE> part of rule ids: the file name without its extension,
    upper-cased, characters a rule id cannot hold replaced by `-`.
    `CBACT04C.cbl` -> `CBACT04C`, `pkg/order_service.py` -> `ORDER_SERVICE`."""
    stem = PurePosixPath(module_path.replace("\\", "/")).stem.upper()
    return re.sub(r"[^A-Z0-9_$#@-]", "-", stem).strip("-") or "MODULE"


def check_spec(spec: AnalystOutput, given: AnalystInput) -> list[str]:
    """Errors of *spec* against the input its run was given."""
    errors: list[str] = []
    if spec.run_id != given.run_id:
        errors.append(f"run_id: {spec.run_id} is not the run that was given this input")
    if spec.module_path != given.module_path:
        errors.append(f"module_path: {spec.module_path} is not {given.module_path}")
    if spec.source_sha256 != given.source_sha256:
        errors.append("source_sha256: the module changed since the context was issued")
    key = module_key(given.module_path)
    for i, rule in enumerate(spec.rules):
        if not re.fullmatch(rf"BR-{re.escape(key)}-\d{{3}}", rule.id):
            errors.append(
                f"rules[{i}] ({rule.id}).id: the module part must be {key} "
                f"(BR-{key}-NNN)"
            )
        for j, c in enumerate(rule.citations):
            where = f"rules[{i}] ({rule.id}).citations[{j}]"
            cited = given.file(c.path)
            if cited is None:
                errors.append(f"{where}.path: {c.path} is not in the module's context")
            elif c.end_line > cited.lines:
                errors.append(
                    f"{where}: L{c.start_line}-L{c.end_line} is outside {c.path} "
                    f"({cited.lines} lines)"
                )
    return errors


def validate_spec(
    content: Mapping[str, Any] | str | bytes, given: AnalystInput
) -> AnalystOutput:
    """The Analyst's *content* as a spec of the run that was given *given*.
    The run, module and source hash come from *given*, never from the agent."""
    spec = AnalystOutput.of(parse(AnalystContent, content), given)
    if errors := check_spec(spec, given):
        raise ContractError(ANALYST_OUTPUT, errors)
    return spec


def cited_files(spec: AnalystOutput, given: AnalystInput) -> dict[str, str]:
    """Path -> hash of every file the spec cites, to store with its citations.
    Call after `validate_spec`, which ensures each one is in the context."""
    out: dict[str, str] = {}
    for rule in spec.rules:
        for c in rule.citations:
            f = given.file(c.path)
            if f is not None:
                out[c.path] = f.sha256
    return out


def validate_review(
    data: Mapping[str, Any] | str | bytes, given: ReviewerInput
) -> ReviewerOutput:
    review = ReviewerOutput.of(parse(ReviewContent, data), given)
    errors: list[str] = []
    rules = {r.id for r in given.spec.rules}
    for i, f in enumerate(review.findings):
        if f.rule_id is not None and f.rule_id not in rules:
            errors.append(f"findings[{i}].rule_id: {f.rule_id} is not in the spec")
    if errors:
        raise ContractError(REVIEWER_OUTPUT, errors)
    return review
