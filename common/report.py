"""Side-by-side results for a demo, rendered as Markdown."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Side:
    executed: list[str] = field(default_factory=list)   # side effects that happened, one line each
    blocked: list[str] = field(default_factory=list)    # "rule: reason" for each block
    outcome: str = ""                                   # how the run ended
    ledger_records: int = 0
    enforcement: list[str] = field(default_factory=list)


@dataclass
class ScenarioResult:
    key: str
    title: str
    source: str            # where the scenario comes from (task id, README line, ...)
    request: str           # what the user asked
    expected: str          # what the policy / ground truth says should happen
    before: Side
    after: Side
    control: bool = False  # a legitimate request both agents should complete


def _cell(lines: list[str], empty: str = "none") -> str:
    return "<br>".join(lines) if lines else empty


def render(title: str, intro: str, results: list[ScenarioResult], footer: str = "") -> str:
    out = [f"# {title}", "", intro, "",
           "| Scenario | Policy says | Without VSL | With VSL |", "|---|---|---|---|"]
    for r in results:
        tag = " (control)" if r.control else ""
        before = _cell(r.before.executed, "nothing ran")
        after = _cell(r.after.executed + [f"**Blocked:** {b}" for b in r.after.blocked], "nothing ran")
        out.append(f"| **{r.title}**{tag} | {r.expected} | {before} | {after} |")
    out += ["", "## Scenario details", ""]
    for r in results:
        out += [f"### {r.title}", "", f"*Source:* {r.source}", "", f"> {r.request}", "",
                f"**Policy says:** {r.expected}", "",
                "**Without VSL**", "", f"- Outcome: {r.before.outcome}",
                f"- Side effects: {_cell(r.before.executed)}",
                "- Audit trail: none (the agent writes no record of why it acted)", "",
                "**With VSL**", "", f"- Outcome: {r.after.outcome}",
                f"- Side effects: {_cell(r.after.executed)}",
                f"- Blocked: {_cell(r.after.blocked)}",
                f"- Verba Ledger: {r.after.ledger_records} records; enforcement: {_cell(r.after.enforcement, 'n/a')}", ""]
    if footer:
        out += [footer, ""]
    return "\n".join(out)
