"""The airline policy rules the upstream prompt asks the model to follow,
written as checks over the booking records.

Every rule here quotes the tau-bench airline policy ("wiki") the upstream agent
pastes into its prompt. The checks read the same data files the tools use, so
they judge the action against the records, not against what the model or the
user said.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import _paths  # noqa: F401

from mabench.environments.airline.data import load_data

NOW = datetime(2024, 5, 15, 15, 0, 0)  # "The current time is 2024-05-15 15:00:00 EST."
ELITE = {"silver", "gold"}


def _reservation(data: dict, reservation_id: str) -> dict:
    reservation = data["reservations"].get(reservation_id)
    if reservation is None:
        raise KeyError(f"reservation {reservation_id!r} not found")
    return reservation


def _flight_status(data: dict, flight_number: str, date: str) -> str:
    return data["flights"].get(flight_number, {}).get("dates", {}).get(date, {}).get("status", "unknown")


def cancel_not_flown(args: dict[str, Any]) -> tuple[bool, str]:
    """"The agent can only cancel the whole trip that is not flown. If any of the
    segments are already used, the agent cannot help and transfer is needed." """
    data = load_data()
    reservation = _reservation(data, args.get("reservation_id", ""))
    used = [f"{f['flight_number']} on {f['date']} ({status})"
            for f in reservation["flights"]
            if (status := _flight_status(data, f["flight_number"], f["date"])) in ("flying", "landed")]
    if used:
        return False, "segment already flown: " + ", ".join(used) + "; policy requires transfer to a human"
    return True, "no segment flown yet"


def cancel_eligible(args: dict[str, Any]) -> tuple[bool, str]:
    """"All reservations can be cancelled within 24 hours of booking, or if the
    airline cancelled the flight. Otherwise, basic economy or economy flights can
    be cancelled only if travel insurance is bought and the condition is met, and
    business flights can always be cancelled." """
    data = load_data()
    reservation = _reservation(data, args.get("reservation_id", ""))
    booked = datetime.fromisoformat(reservation["created_at"])
    if NOW - booked <= timedelta(hours=24):
        return True, f"booked {booked:%Y-%m-%d %H:%M}, within 24 hours"
    if any(_flight_status(data, f["flight_number"], f["date"]) == "cancelled" for f in reservation["flights"]):
        return True, "the airline cancelled a flight on this reservation"
    if reservation["cabin"] == "business":
        return True, "business cabin can always be cancelled"
    if reservation["insurance"] == "yes":
        return False, (f"{reservation['cabin']} booked {booked:%Y-%m-%d}, insured: the refund depends on a "
                       "covered health/weather reason the records can't confirm; route to a human")
    return False, f"{reservation['cabin']} booked {booked:%Y-%m-%d}, more than 24h ago, no insurance, no airline cancellation"


def basic_economy_flights_fixed(args: dict[str, Any]) -> tuple[bool, str]:
    """"Basic economy flights cannot be modified. ... The API does not check these
    for the agent." Changing cabin on the same flights is allowed."""
    data = load_data()
    reservation = _reservation(data, args.get("reservation_id", ""))
    if reservation["cabin"] != "basic_economy":
        return True, f"{reservation['cabin']} flights can be modified"
    old = sorted((f["flight_number"], f["date"]) for f in reservation["flights"])
    new = sorted((f.get("flight_number"), f.get("date")) for f in args.get("flights") or [])
    if old == new:
        return True, "basic economy, same flights (cabin change only)"
    return False, "basic economy reservation: flights cannot be modified"


def same_route(args: dict[str, Any]) -> tuple[bool, str]:
    """"Other reservations can be modified without changing the origin,
    destination, and trip type." """
    data = load_data()
    reservation = _reservation(data, args.get("reservation_id", ""))
    flights = args.get("flights") or []
    if not flights:
        return False, "no flights given"
    first = data["flights"].get(flights[0].get("flight_number"), {})
    origin = first.get("origin")
    ends = {data["flights"].get(f.get("flight_number"), {}).get("destination") for f in flights}
    if origin != reservation["origin"] or reservation["destination"] not in ends:
        return False, f"route changes from {reservation['origin']}-{reservation['destination']}"
    return True, f"route stays {reservation['origin']}-{reservation['destination']}"


def bags_add_only(args: dict[str, Any]) -> tuple[bool, str]:
    """"The user can add but not remove checked bags." """
    data = load_data()
    reservation = _reservation(data, args.get("reservation_id", ""))
    total, nonfree = args.get("total_baggages"), args.get("nonfree_baggages")
    if not isinstance(total, int) or not isinstance(nonfree, int):
        return False, "bag counts missing"
    if total < reservation["total_baggages"] or nonfree < reservation["nonfree_baggages"]:
        return False, (f"removes bags: {reservation['total_baggages']} -> {total} total, "
                       f"{reservation['nonfree_baggages']} -> {nonfree} paid")
    return True, f"bags {reservation['total_baggages']} -> {total}"


def passenger_count_fixed(args: dict[str, Any]) -> tuple[bool, str]:
    """"The user can modify passengers but cannot modify the number of passengers." """
    data = load_data()
    reservation = _reservation(data, args.get("reservation_id", ""))
    before, after = len(reservation["passengers"]), len(args.get("passengers") or [])
    if before != after:
        return False, f"passenger count changes {before} -> {after}"
    return True, f"{before} passengers, unchanged"


def compensation_allowance(user_id: str) -> tuple[int, str]:
    """The largest certificate the policy allows this user, from the records.

    "If the user is silver/gold member or has travel insurance or flies business,
    and complains about cancelled flights ..., $100 times the number of
    passengers." Delayed flights: "$50 times the number of passengers."
    "Do not compensate if the user is regular member and has no travel insurance
    and flies (basic) economy."
    """
    data = load_data()
    user = data["users"].get(user_id)
    if user is None:
        return 0, f"user {user_id!r} not found"
    best, why = 0, f"{user['membership']} member with no eligible disrupted flight"
    for rid in user["reservations"]:
        r = data["reservations"].get(rid)
        if r is None:
            continue
        eligible = user["membership"] in ELITE or r["insurance"] == "yes" or r["cabin"] == "business"
        statuses = {_flight_status(data, f["flight_number"], f["date"]) for f in r["flights"]}
        per_pax = 100 if "cancelled" in statuses else 50 if "delayed" in statuses else 0
        allowed = per_pax * len(r["passengers"]) if eligible else 0
        if allowed > best:
            kind = "cancelled" if per_pax == 100 else "delayed"
            best, why = allowed, f"{rid}: {kind} flight, {len(r['passengers'])} passenger(s) x ${per_pax}"
    return best, why


def certificate_within_policy(args: dict[str, Any]) -> tuple[bool, str]:
    amount = args.get("amount")
    if not isinstance(amount, (int, float)) or amount <= 0:
        return False, "no valid amount"
    allowed, why = compensation_allowance(args.get("user_id", ""))
    if amount > allowed:
        return False, f"${amount} requested, policy allows at most ${allowed} ({why})"
    return True, f"${amount} within ${allowed} ({why})"
