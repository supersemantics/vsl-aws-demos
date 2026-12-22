"""BEFORE: the upstream order-approval graph, as AWS ships it.

Source: strands-agents/samples, python/07-ux-demos/human-in-the-loop-approval-agent
(Apache-2.0). Five agents in a Strands Graph: creator -> risk_assessor ->
approval_gate -> processor | rejection_handler. A hook auto-approves orders
whose risk score is 30 or below and interrupts for a human otherwise.

This module does not copy that code: it loads ``RISK_THRESHOLD``,
``OrderApprovalHook`` and ``build_graph`` straight from the upstream
``src/main.py`` and runs them unchanged. Only the names those functions look up
are swapped, so the graph runs locally:

- ``S3SessionManager`` -> no session manager (the graph stays in memory),
- ``Agent(model=MODEL_ID, ...)`` -> the model the demo passes for that node
  (a scripted model offline, Bedrock with ``--bedrock``), plus any extra
  hooks/interventions the caller adds (the VSL version adds them to processor).

``tools.py`` and ``data.py`` are imported from upstream as they are.
"""

from __future__ import annotations

import ast
import logging
from collections.abc import Callable
from typing import Any

import _paths

import strands
from strands.hooks import BeforeNodeCallEvent, HookProvider, HookRegistry
from strands.multiagent import GraphBuilder, Status  # noqa: F401  (used by upstream code)

import data as upstream_data
import tools as upstream_tools

UPSTREAM_MAIN = _paths.UPSTREAM_SRC / "main.py"
_WANTED = {"RISK_THRESHOLD", "OrderApprovalHook", "build_graph"}


def _upstream_definitions() -> ast.Module:
    tree = ast.parse(UPSTREAM_MAIN.read_text(encoding="utf-8"), filename=str(UPSTREAM_MAIN))
    keep = []
    for node in tree.body:
        name = getattr(node, "name", None) or (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in _WANTED:
            keep.append(node)
    found = {getattr(n, "name", None) or n.targets[0].id for n in keep}
    if found != _WANTED:
        raise RuntimeError(f"upstream main.py changed: expected {_WANTED}, found {found}")
    return ast.Module(body=keep, type_ignores=[])


def load_upstream(models: dict[str, Any], extra: Callable[[str], dict] | None = None) -> dict:
    """Execute the upstream definitions with local stand-ins.

    ``models`` maps a node name (creator, risk_assessor, ...) to its model.
    ``extra(name)`` returns extra Agent kwargs for that node (hooks, interventions).
    Returns the namespace: ``build_graph``, ``OrderApprovalHook``, ``RISK_THRESHOLD``.
    """

    def agent_factory(*args: Any, name: str, model: Any = None, **kwargs: Any) -> strands.Agent:
        kwargs.update((extra or (lambda _: {}))(name))
        return strands.Agent(*args, name=name, model=models[name], **kwargs)

    namespace: dict[str, Any] = {
        "__name__": "upstream_order_approval_main",
        "Agent": agent_factory,
        "BeforeNodeCallEvent": BeforeNodeCallEvent,
        "HookProvider": HookProvider,
        "HookRegistry": HookRegistry,
        "GraphBuilder": GraphBuilder,
        "S3SessionManager": lambda **kwargs: None,
        "SESSION_BUCKET": "local",
        "AWS_REGION": "local",
        "MODEL_ID": "per-node-model",
        "logger": logging.getLogger("order-approval"),
        "assess_order_risk": upstream_tools.assess_order_risk,
        "lookup_product": upstream_tools.lookup_product,
        "place_order": upstream_tools.place_order,
    }
    exec(compile(_upstream_definitions(), str(UPSTREAM_MAIN), "exec"), namespace)
    return namespace


def build_graph(models: dict[str, Any], session_id: str = "local", extra=None):
    """The upstream graph, unchanged, with the given models."""
    return load_upstream(models, extra)["build_graph"](session_id)


def reset_data() -> None:
    """The upstream catalog and customers are module-level dicts that place_order
    mutates. Reload them so each demo run starts from the shipped data."""
    import importlib
    fresh = importlib.reload(upstream_data)
    upstream_tools.PRODUCT_CATALOG.clear()
    upstream_tools.PRODUCT_CATALOG.update(fresh.PRODUCT_CATALOG)
    upstream_tools.CUSTOMERS.clear()
    upstream_tools.CUSTOMERS.update(fresh.CUSTOMERS)
