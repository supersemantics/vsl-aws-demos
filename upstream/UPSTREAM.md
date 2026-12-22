# Upstream sources

These folders hold files copied, **unmodified**, from two AWS open-source sample
repositories. The demos import and run them as they are; anything a demo adds
lives in the numbered demo folders, never here.

| Folder | Repository | Commit | License |
|---|---|---|---|
| `strands-agents-samples/` | https://github.com/strands-agents/samples | `7f8564d5fcda40cc79d1438f5184c450bd9daf16` (2026-12-16) | Apache-2.0 (`LICENSE`, `NOTICE`) |
| `agentcore-samples/` | https://github.com/awslabs/amazon-bedrock-agentcore-samples | `eea93a0075d48e4d61e5ac6c8264874033361e09` (2026-12-18) | Apache-2.0 (`LICENSE`, `NOTICE`) |

Within `strands-agents-samples/`, the airline sample's `data/tau-bench/` and
`data/ma-bench/` are derived from tau-bench (Sierra, MIT; `data/tau-bench/LICENSE`).

Only the files the demos need were copied:

- `strands-agents-samples/python/04-industry-use-cases/logistics/custom-orchestration-airline-assistant/`:
  `README.md`, `src/reAct_singleTurn.ipynb`, `src/requirements.txt`, all of `data/ma-bench/`,
  and from `data/tau-bench/`: `LICENSE`, `README.md`, `tau_bench/envs/airline/tasks_singleturn.json` and `wiki.md`.
- `strands-agents-samples/python/07-ux-demos/human-in-the-loop-approval-agent/`:
  `README.md`, `src/main.py`, `src/tools.py`, `src/data.py`, `src/pyproject.toml`.
- `agentcore-samples/05-blueprints/customer-support-agent-with-agentcore/`:
  `README.md`, `pyproject.toml`, `src/` (agent), `mcp/lambda/` (Lambda targets),
  `cdk/lib/stacks/agentcore-stack.ts` (gateway tool schemas and Cedar policies).

To refresh them, clone the repositories at a newer commit and copy the same paths.
(The demos were assembled from a cloud copy because this machine's sandbox couldn't reach GitHub.)

Apache-2.0 section 4 applies when redistributing: keep the `LICENSE` and `NOTICE`
files, and state that the demo folders are modifications/additions (see the
top-level `README.md`).
