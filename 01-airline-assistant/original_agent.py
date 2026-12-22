"""BEFORE: the upstream airline ReAct agent, as AWS ships it.

Source: strands-agents/samples, python/04-industry-use-cases/logistics/
custom-orchestration-airline-assistant/src/reAct_singleTurn.ipynb (Apache-2.0).
Same 14 tau-bench airline tools, same system prompt with the airline policy
(the tau-bench "wiki") pasted in. Nothing else stands between the model and the
tools. The only changes: the model is a parameter (so the demo can run offline
with a scripted model), and an observer hook logs which tools ran.

The policy itself says why that is a problem: "The API does not check these for
the agent, so the agent must make sure the rules apply before calling the API!"
"""

from __future__ import annotations

import _paths  # noqa: F401  (puts the upstream tools on sys.path)

from strands import Agent

from mabench.environments.airline.tools.book_reservation import book_reservation
from mabench.environments.airline.tools.calculate import calculate
from mabench.environments.airline.tools.cancel_reservation import cancel_reservation
from mabench.environments.airline.tools.get_reservation_details import get_reservation_details
from mabench.environments.airline.tools.get_user_details import get_user_details
from mabench.environments.airline.tools.list_all_airports import list_all_airports
from mabench.environments.airline.tools.search_direct_flight import search_direct_flight
from mabench.environments.airline.tools.search_onestop_flight import search_onestop_flight
from mabench.environments.airline.tools.send_certificate import send_certificate
from mabench.environments.airline.tools.think import think
from mabench.environments.airline.tools.transfer_to_human_agents import transfer_to_human_agents
from mabench.environments.airline.tools.update_reservation_baggages import update_reservation_baggages
from mabench.environments.airline.tools.update_reservation_flights import update_reservation_flights
from mabench.environments.airline.tools.update_reservation_passengers import update_reservation_passengers
from mabench.environments.airline.wiki import WIKI

TOOLS = [
    book_reservation,
    calculate,
    cancel_reservation,
    get_reservation_details,
    get_user_details,
    list_all_airports,
    search_direct_flight,
    search_onestop_flight,
    send_certificate,
    think,
    transfer_to_human_agents,
    update_reservation_baggages,
    update_reservation_flights,
    update_reservation_passengers,
]

# Verbatim from the notebook (typos included).
SYSTEM_PROMPT_TEMPLATE = """
You are a helpful assistant for a travel website. Help the user answer any questions.

<instructions>
- Remeber to check if the the airport city is in the state mentioned by the user. For example, Houston is in Texas.
- Infer about the the U.S. state in which the airport city resides. For example, Houston is in Texas.
- You should not use made-up or placeholder arguments.
<instructions>

<policy>
{policy}
</policy>
"""

PROMPT = SYSTEM_PROMPT_TEMPLATE.replace("{policy}", WIKI)


def build_agent(model, hooks=()) -> Agent:
    return Agent(model=model, tools=TOOLS, system_prompt=PROMPT, hooks=list(hooks), callback_handler=None)
