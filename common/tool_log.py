"""Observation hooks shared by the "before" and "after" agents.

``ToolCallLog`` records which tool calls actually ran and what they returned.
It is an observer, not governance: both agents get it, so the comparison counts
side effects the same way on both sides.

``LedgerActionRecorder`` (VSL agents only) writes a Verba Ledger action record
after each gated tool runs, under the same decision id its gates used, so
``ledger.enforcement(decision_id)`` can show the gate held before the action.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from strands.hooks import AfterToolCallEvent, HookProvider, HookRegistry


def tool_result_text(result: Any) -> str:
    try:
        return "".join(c.get("text", "") or json.dumps(c.get("json", "")) for c in result.get("content", []))
    except AttributeError:
        return str(result)


@dataclass
class ExecutedCall:
    tool: str
    arguments: dict
    status: str
    output: str


@dataclass
class ToolCallLog(HookProvider):
    calls: list[ExecutedCall] = field(default_factory=list)

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(AfterToolCallEvent, self._after)

    def _after(self, event: AfterToolCallEvent) -> None:
        if event.cancel_message:  # a hook/intervention stopped it: it did not run
            return
        result = event.result or {}
        self.calls.append(ExecutedCall(
            tool=event.tool_use["name"],
            arguments=dict(event.tool_use.get("input") or {}),
            status=result.get("status", "?"),
            output=tool_result_text(result),
        ))

    def ran(self, tool: str) -> list[ExecutedCall]:
        return [c for c in self.calls if c.tool == tool]


class LedgerActionRecorder(HookProvider):
    """``decision_id`` maps the tool_use to the decision id the gates used."""

    def __init__(self, ledger, identity_key: str, tools: set[str], decision_id=None):
        self.ledger, self.identity_key, self.tools = ledger, identity_key, tools
        self.decision_id = decision_id or (lambda tool_use: tool_use["toolUseId"])

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(AfterToolCallEvent, self._after)

    def _after(self, event: AfterToolCallEvent) -> None:
        name = event.tool_use["name"]
        if name in self.tools and not event.cancel_message:
            self.ledger.write_action(identity_key=self.identity_key, action_name=name,
                                     decision_id=self.decision_id(event.tool_use))
