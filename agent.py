
import os
import re
from datetime import timedelta
from typing import Dict, Any, List, Tuple
from dotenv import load_dotenv
from openai import OpenAI

from memory import get_session, update_session
from tools import (
    FLIGHTS_BY_ID,
    build_candidate_itineraries,
    check_delays,
    calculate_cost_change,
    itinerary_total_price,
    itinerary_arrival_time,
    itinerary_departure_time,
    itinerary_airline_sequence,
    itinerary_stops,
    itinerary_risk_penalty,
    validate_connection,
)
from models import Citation

load_dotenv()


CITY_TO_AIRPORTS = {
    "dallas": ["DFW"],
    "new york": ["JFK", "LGA", "EWR"],
    "nyc": ["JFK", "LGA", "EWR"],
    "chicago": ["ORD"],
    "san francisco": ["SFO"],
    "los angeles": ["LAX"],
    "seattle": ["SEA"],
    "atlanta": ["ATL"],
    "denver": ["DEN"],
    "boston": ["BOS"],
    "miami": ["MIA"],
}


def infer_constraints(query: str, prior_constraints: Dict[str, Any] | None = None) -> Dict[str, Any]:
    q = query.lower()
    constraints = dict(prior_constraints or {})

    constraints.setdefault("priority", "balanced")
    constraints.setdefault("max_stops", 1)
    constraints.setdefault("same_airline_only", False)
    constraints.setdefault("top_k", 3)

    if "asap" in q or "earliest" in q or "reach" in q:
        constraints["priority"] = "earliest"
    if "cheap" in q or "cheapest" in q or "minimal cost" in q:
        constraints["priority"] = "cheapest" if "asap" not in q else "balanced"
    if "same airline" in q:
        constraints["same_airline_only"] = True
    if "avoid more than 1 stop" in q or "avoid connections" in q:
        constraints["max_stops"] = 1
    if "nonstop" in q or "non-stop" in q or "direct only" in q:
        constraints["max_stops"] = 0
    if "cheapest option only" in q:
        constraints["priority"] = "cheapest"
        constraints["top_k"] = 1
    if "top 2" in q:
        constraints["top_k"] = 2
    if "top 3" in q:
        constraints["top_k"] = 3

    return constraints


def extract_flight_id(query: str, booking_info: Dict[str, Any] | None) -> str | None:
    if booking_info and booking_info.get("flight_id"):
        return booking_info["flight_id"]

    match = re.search(r"\b[A-Z]{2}\d{2,4}\b", query.upper())
    if match:
        return match.group(0)
    return None


def derive_disrupted_flight(query: str, booking_info: Dict[str, Any] | None) -> Dict[str, Any]:
    flight_id = extract_flight_id(query, booking_info)
    if flight_id and flight_id in FLIGHTS_BY_ID:
        flight = FLIGHTS_BY_ID[flight_id].copy()
        delay_info = check_delays(flight_id)
        flight["status"] = delay_info["status"]
        flight["delay_minutes"] = delay_info["delay_minutes"]
        return flight

    if booking_info:
        return {
            "flight_id": booking_info.get("flight_id", "UNKNOWN"),
            "airline": booking_info.get("airline", "UNKNOWN"),
            "origin": booking_info.get("origin"),
            "destination": booking_info.get("destination"),
            "departure_time": booking_info.get("departure_time"),
            "arrival_time": booking_info.get("arrival_time"),
            "price": booking_info.get("price", 0),
            "status": "delayed" if "delay" in query.lower() else "canceled",
            "delay_minutes": 180 if "3 hour" in query.lower() else 0,
        }

    raise ValueError("Could not identify disrupted flight from query or booking info.")


def allowed_destinations_from_query(query: str, disrupted_flight: Dict[str, Any]) -> List[str]:
    q = query.lower()
    for city, airports in CITY_TO_AIRPORTS.items():
        if city in q:
            return airports
    return [disrupted_flight["destination"]]


def search_alternatives(disrupted_flight: Dict[str, Any]) -> List[List[Dict[str, Any]]]:
    departure_base = disrupted_flight["departure_time"]
    start = departure_base
    end_dt = parse_iso(disrupted_flight["departure_time"]) + timedelta(hours=14)
    end = end_dt.isoformat()

    destination_airports = [disrupted_flight["destination"]]
    all_itineraries = []
    for dest in destination_airports:
        all_itineraries.extend(
            build_candidate_itineraries(
                origin=disrupted_flight["origin"],
                destination=dest,
                time_window_start=start,
                time_window_end=end,
            )
        )
    return all_itineraries


def parse_iso(dt_str: str):
    from datetime import datetime
    return datetime.fromisoformat(dt_str)


def filter_and_validate_itineraries(
    itineraries: List[List[Dict[str, Any]]],
    disrupted_flight: Dict[str, Any],
    constraints: Dict[str, Any],
    query: str,
) -> List[Tuple[List[Dict[str, Any]], Dict[str, Any]]]:
    allowed_dests = allowed_destinations_from_query(query, disrupted_flight)
    valid = []

    for itinerary in itineraries:
        final_dest = itinerary[-1]["destination"]
        if final_dest not in allowed_dests:
            continue

        stops = itinerary_stops(itinerary)
        if stops > constraints.get("max_stops", 1):
            continue

        if constraints.get("same_airline_only"):
            if any(f["airline"] != disrupted_flight["airline"] for f in itinerary):
                continue

        exists = all(f["flight_id"] in FLIGHTS_BY_ID for f in itinerary)
        if not exists:
            continue

        is_valid, reason = validate_connection(itinerary)
        if not is_valid:
            continue

        valid.append((itinerary, {"validation_note": reason}))

    return valid


def rank_itineraries(
    validated_itineraries: List[Tuple[List[Dict[str, Any]], Dict[str, Any]]],
    disrupted_flight: Dict[str, Any],
    constraints: Dict[str, Any],
) -> List[Dict[str, Any]]:
    original_arrival = parse_iso(disrupted_flight["arrival_time"])

    ranked = []
    for itinerary, meta in validated_itineraries:
        arrival = parse_iso(itinerary_arrival_time(itinerary))
        minutes_late_vs_original = max(0, int((arrival - original_arrival).total_seconds() // 60))

        total_price = itinerary_total_price(itinerary)
        price_delta, policy_citations = calculate_cost_change(
            original_ticket=disrupted_flight,
            new_option_total_price=total_price,
            new_airline=itinerary[0]["airline"]
        )

        stops = itinerary_stops(itinerary)
        risk_penalty = itinerary_risk_penalty(itinerary)
        same_airline_boost = -10 if itinerary[0]["airline"] == disrupted_flight["airline"] else 0

        # Deterministic scoring
        arrival_score = minutes_late_vs_original
        price_penalty = max(0, price_delta) * 2
        stop_penalty = stops * 40

        score = float(arrival_score + price_penalty + stop_penalty + risk_penalty + same_airline_boost)

        if constraints.get("priority") == "earliest":
            score += max(0, price_delta) * 0.5
        elif constraints.get("priority") == "cheapest":
            score = score * 0.6 + max(0, price_delta) * 3 + stops * 20

        citations = []
        for f in itinerary:
            citations.append({
                "source": "flights.json",
                "reference_id": f["flight_id"],
                "note": f"{f['origin']} to {f['destination']} flight used in itinerary."
            })
        citations.extend(policy_citations)

        ranked.append({
            "itinerary": itinerary,
            "score": round(score, 2),
            "arrival_time": itinerary_arrival_time(itinerary),
            "departure_time": itinerary_departure_time(itinerary),
            "total_price": total_price,
            "price_delta": price_delta,
            "stops": stops,
            "airlines": itinerary_airline_sequence(itinerary),
            "citations": citations,
            "meta": meta,
        })

    ranked.sort(key=lambda x: x["score"])
    return ranked


def _fallback_explanation(option: Dict[str, Any], disrupted_flight: Dict[str, Any], rank: int) -> str:
    itinerary_ids = [f["flight_id"] for f in option["itinerary"]]
    return (
        f"Option {rank} uses {' -> '.join(itinerary_ids)}. "
        f"It arrives at {option['arrival_time']}, has {option['stops']} stop(s), "
        f"and changes total cost by {option['price_delta']:.2f}. "
        f"It scored well because it balances arrival time, cost, stops, and connection risk."
    )


def llm_justify(options: List[Dict[str, Any]], disrupted_flight: Dict[str, Any], constraints: Dict[str, Any]) -> List[str]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return [_fallback_explanation(opt, disrupted_flight, i + 1) for i, opt in enumerate(options)]

    compact_options = []
    for i, opt in enumerate(options, start=1):
        compact_options.append({
            "rank": i,
            "itinerary": [f["flight_id"] for f in opt["itinerary"]],
            "arrival_time": opt["arrival_time"],
            "price_delta": opt["price_delta"],
            "stops": opt["stops"],
            "score": opt["score"],
            "airlines": opt["airlines"],
        })

    prompt = f"""
You are a travel disruption assistant.
The final ranking is already decided deterministically. Do not change the order.

Disrupted flight:
{disrupted_flight}

User constraints:
{constraints}

Ranked options:
{compact_options}

Write one concise explanation for each option.
Each explanation must:
1. mention the flights used
2. mention arrival time
3. mention cost impact
4. mention trade-off
Keep each explanation under 60 words.
"""

    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        temperature=0.2,
        messages=[
            {"role": "system", "content": "You explain pre-ranked travel rebooking options concisely and do not invent facts."},
            {"role": "user", "content": prompt}
        ]
    )
    content = response.choices[0].message.content or ""
    lines = [line.strip("- ").strip() for line in content.split("\n") if line.strip()]

    explanations = []
    for i in range(len(options)):
        explanations.append(lines[i] if i < len(lines) else _fallback_explanation(options[i], disrupted_flight, i + 1))
    return explanations


def process_query(session_id: str, query: str, booking_info: Dict[str, Any] | None) -> Dict[str, Any]:
    session = get_session(session_id)
    prior_constraints = session.get("constraints", {})
    prior_results = session.get("last_ranked", [])

    is_compare_query = "why is option 2 better than option 1" in query.lower()

    if is_compare_query and prior_results:
        option1 = prior_results[0] if len(prior_results) > 0 else None
        option2 = prior_results[1] if len(prior_results) > 1 else None
        if not option1 or not option2:
            raise ValueError("Need at least two prior options for comparison.")

        reasoning = (
            f"Option 2 is better than option 1 only under a different trade-off lens. "
            f"Option 1 has score {option1['score']} and option 2 has score {option2['score']}. "
            f"Option 2 may offer a different airline/cost/connection pattern, but deterministic ranking placed option 1 first."
        )

        return {
            "constraints": prior_constraints,
            "disrupted_flight": session["disrupted_flight"],
            "ranked": prior_results[:2],
            "explanations": [
                "Previously ranked option 1 remains the best overall under the current criteria.",
                reasoning
            ],
            "reasoning_summary": reasoning,
        }

    constraints = infer_constraints(query, prior_constraints)
    disrupted_flight = session.get("disrupted_flight")
    if not disrupted_flight:
        disrupted_flight = derive_disrupted_flight(query, booking_info)

    status = disrupted_flight.get("status", "on_time")
    if status not in {"delayed", "canceled"}:
        delay_info = check_delays(disrupted_flight["flight_id"])
        disrupted_flight["status"] = delay_info["status"]
        disrupted_flight["delay_minutes"] = delay_info["delay_minutes"]

    if disrupted_flight["status"] not in {"delayed", "canceled"}:
        return {
            "constraints": constraints,
            "disrupted_flight": disrupted_flight,
            "ranked": [],
            "explanations": [],
            "reasoning_summary": "The flight is not delayed or canceled, so rebooking is not required."
        }

    itineraries = search_alternatives(disrupted_flight)
    validated = filter_and_validate_itineraries(itineraries, disrupted_flight, constraints, query)
    ranked = rank_itineraries(validated, disrupted_flight, constraints)
    top_ranked = ranked[:constraints.get("top_k", 3)]
    explanations = llm_justify(top_ranked, disrupted_flight, constraints)

    update_session(session_id, {
        "constraints": constraints,
        "last_ranked": top_ranked,
        "disrupted_flight": disrupted_flight,
    })

    return {
        "constraints": constraints,
        "disrupted_flight": disrupted_flight,
        "ranked": top_ranked,
        "explanations": explanations,
        "reasoning_summary": "Used deterministic ranking over validated itineraries after applying user constraints."
    }