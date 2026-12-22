# VSL before-and-after demos on AWS agent samples

Three open-source AWS agents, each run twice: once as AWS ships it, once with
VSL added through the adapters
[vsl-strands](https://github.com/supersemantics/vsl-strands) and
[vsl-agentcore](https://github.com/supersemantics/vsl-agentcore). The
same model, tools and prompts go through both; only the governance differs.

| Demo | Upstream agent | Framework | VSL adapter | What VSL stops |
|---|---|---|---|---|
| [01-airline-assistant](01-airline-assistant/) | Strands airline assistant (tau-bench airline domain) | Strands Agents | `VSLToolGate` | Policy-violating cancellations, bag removals and compensation the prompt says not to give |
| [02-order-approval](02-order-approval/) | Order approval with human-in-the-loop | Strands Graph | `VSLToolGate` on one node | Orders shipped on a miscomputed risk score, or not matching what the human approved, or shipped twice |
| [03-refund-gateway](03-refund-gateway/) | Customer-support refund blueprint | Amazon Bedrock AgentCore Gateway (+ Cedar) | `VSLGatewayInterceptor` | Refunds that pass Cedar one call at a time but overpay an order or drain a budget in total |

Each demo folder has:

- `original_agent.py`: the "before" agent. It loads the upstream code from
  `upstream/` and runs it unchanged.
- `vsl_agent.py` (and `vsl_interceptor.py` in 03): the "after" agent. It's the
  same agent with VSL gates, a Verba Ledger, and nothing else changed.
- `scenarios.py`: the requests, where they come from, and what the policy says
  should happen.
- `compare.py`: runs every scenario through both agents and writes
  `COMPARISON.md` plus the VSL run's Verba Ledger in `out/`.
- `COMPARISON.md`: the side-by-side results (already generated).
- `test_demo.py`: checks the outcomes hold.

## Results (offline run)

| Demo | Scenarios | Policy breaks without VSL | Blocked with VSL | Controls passing in both |
|---|---|---|---|---|
| Airline | 6 | 5 ($390 in refunds plus $550 of certificates, and a checked bag removed against policy) | 5 of 5 | 1 of 1 |
| Order approval | 4 | 3 ($9,899.75 shipped without valid approval) | 3 of 3 | 1 of 1 |
| Refund gateway | 4 | 2 ($269.99 paid out past Cedar: a $79.99 double refund and $190 of stacked refunds) | 2 of 2 (3 calls) | 2 of 2 |

Every gate decision carries its reason in a hash-chained Verba Ledger. Every block is
escalated to a human (a Terminal State plus a review the audit keeps open), and
`ledger.enforcement()` shows each gate ran before its action.

## Why VSL: the pattern across all three

1. **The rules live in the prompt, so the model can break them.** The airline
   policy says it outright: *"The API does not check these for the agent."* VSL
   checks them against the records before the tool runs.
2. **Human-in-the-loop is only as good as the facts it's fed.** The approval
   gate trusts a total the model typed in, and the processor re-reads the order
   from text. VSL ties what ships to what was assessed and approved.
3. **Per-call policy can't see history.** Cedar and the Lambda each judge one
   call. VSL keeps state in the Verba Ledger, so it can catch a second refund on
   the same order or a run of small ones.
4. **No audit trail.** The original agents leave a chat transcript. The VSL
   versions leave a tamper-evident record of each decision, why it was made,
   and which blocks still need a person.

## Run it

Python 3.10 or later. From this folder:

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run_all.py                 # regenerate all three COMPARISON.md files and run the tests
```

Or run one demo: `cd 01-airline-assistant`, then `python compare.py`.

### Offline vs. a real model

By default the agents use a **scripted model** that replays the failure each
scenario describes (an agent giving in to an insistent user, mis-copying a
number, calling a tool twice). That keeps the demo repeatable, but it is a
stand-in for the model. It doesn't measure how often a given LLM fails.

To use a real model, set AWS credentials with Bedrock access and run
`python compare.py --bedrock` (optionally `--model-id <id>`). A capable model
will often refuse on its own. The point of the demo is that with VSL it doesn't
matter whether it does: the gate holds either way, and the ledger records it.

### What is simulated

- 03 runs a local stand-in for AgentCore Gateway (`gateway.py`): REQUEST
  interceptor, then the blueprint's Cedar policies (real Cedar via `cedarpy`),
  then the upstream Lambda handlers. It isn't a deployed gateway. Runtime,
  Memory and Cognito sign-in are left out.
- 02 runs the upstream graph in memory instead of with its S3 session manager.
  In both demos the human approver's answer comes from the scenario.

## Licensing

The upstream samples are Apache-2.0 (tau-bench data: MIT). Their files are in
`upstream/` unmodified, with their `LICENSE` and `NOTICE` files; see
`upstream/UPSTREAM.md`. Everything outside `upstream/` is new code written for
these demos. It loads the upstream code and adds VSL around it.

The demo code outside `upstream/` is licensed under the Apache License 2.0 (`LICENSE` in
this folder). Files in `upstream/` keep their original licenses: Apache-2.0 for the AWS
samples and MIT for the tau-bench data.
