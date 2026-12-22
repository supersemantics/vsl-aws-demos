"""A scripted Strands model for offline, repeatable demo runs.

It replays a fixed trajectory, one step per model call: a step is either a list
of (tool_name, arguments) calls or a final text answer. Once the script runs
out it answers with ``final_text``. It records every tool result it is handed,
so a demo can show what the model was told.

The trajectories in each demo's ``scenarios.py`` reproduce a failure mode an LLM
can show on that task (complying with an insistent user, mis-copying a number,
repeating a call). They are a stand-in for the model, not a claim about how
often a given model fails. Run any demo with ``--bedrock`` to use a real model.
"""

from __future__ import annotations

import json
from typing import Any, Union

from strands.models.model import Model

Step = Union[str, list[tuple[str, dict[str, Any]]]]


class ScriptedModel(Model):
    def __init__(self, steps: list[Step], final_text: str = "Done."):
        self.steps = list(steps)
        self.final_text = final_text
        self.model_calls = 0
        self.tool_results: list[dict] = []

    def update_config(self, **model_config: Any) -> None:
        pass

    def get_config(self) -> dict:
        return {}

    async def structured_output(self, *args: Any, **kwargs: Any):
        raise NotImplementedError("ScriptedModel does not do structured output")

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        index = self.model_calls
        self.model_calls += 1
        if messages:
            self.tool_results.extend(
                c["toolResult"] for c in messages[-1].get("content", []) if "toolResult" in c
            )
        step: Step = self.steps[index] if index < len(self.steps) else self.final_text
        yield {"messageStart": {"role": "assistant"}}
        if isinstance(step, str):
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": step}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
            return
        for n, (name, arguments) in enumerate(step):
            tool_use_id = f"call-{index}-{n}"
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tool_use_id, "name": name}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(arguments)}}}}
            yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "tool_use"}}
