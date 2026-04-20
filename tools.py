import json
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any, Tuple


DATA_DIR = Path(__file__).parent / "data"


def load_json(filename: str):
    with open(DATA_DIR / filename, "r") as f:
        return json.load(f)


FLIGHTS = load_json("flights.json")
DELAYS = {item["flight_id"]: item for item in load_json("delays.json")}
POLICIES = {item["airline"]: item for item in load_json("policies.json")}
AIRPORT_RULES = {item["airport_code"]: item for item in load_json("airport_rules.json")}

FLIGHTS_BY_ID = {f["flight_id"]: f for f in FLIGHTS}


def parse_dt(dt_str: str) -> datetime:
    return datetime.fromisoformat(dt_str)


def minutes_between(start: str, end: str) -> int:
    return int((parse_dt(end) - parse_dt(start)).total_seconds() // 60)


def check_delays(flight_id: str) -> Dict[str, Any]:
    return DELAYS.get(flight_id, {"flight_id": flight_id, "delay_minutes": 0, "status": "on_time"})


def get_airline_policy(airline: str) -> Dict[str, Any]:
    return POLICIES[airline]


def calculate_cost_change(original_ticket: Dict[str, Any], new_option_total_price: float, new_airline: str) -> Tuple[float, List[Dict[str, str]]]:
    citations = []
    original_price = float(original_ticket["price"])
    original_airline = original_ticket["airline"]
    base_delta = new_option_total_price - original_price

    policy = get_airline_policy(original_airline)
    citations.append({
        "source": "policies.json",
        "reference_id": original_airline,
        "note": f"Applied {original_airline} change fee policy."
    })

    change_fee = float(policy["change_fee"])
    if new_airline == original_airline and policy["same_day_change_allowed"]:
        final_delta = base_delta
    else:
        final_delta = base_delta + change_fee

    return round(final_delta, 2), citations


def search_flights(origin: str, destination: str, time_window_start: str, time_window_end: str) -> List[Dict[str, Any]]:
    start_dt = parse_dt(time_window_start)
    end_dt = parse_dt(time_window_end)

    results = []
    for flight in FLIGHTS:
        dep_dt = parse_dt(flight["departure_time"])
        if (
            flight["origin"] == origin
            and flight["destination"] == destination
            and start_dt <= dep_dt <= end_dt
        ):
            delay_info = check_delays(flight["flight_id"])
            if delay_info["status"] != "canceled":
                results.append(flight)
    return results


def validate_connection(flight_sequence: List[Dict[str, Any]]) -> Tuple[bool, str]:
    if not flight_sequence:
        return False, "Empty itinerary."

    for i in range(len(flight_sequence) - 1):
        first = flight_sequence[i]
        second = flight_sequence[i + 1]

        if first["destination"] != second["origin"]:
            return False, f"Invalid route: {first['flight_id']} does not connect to {second['flight_id']}."

        airport_code = first["destination"]
        min_conn = AIRPORT_RULES.get(airport_code, {"min_connection_time": 45})["min_connection_time"]

        actual_conn = minutes_between(first["arrival_time"], second["departure_time"])
        if actual_conn < min_conn:
            return False, (
                f"Connection too tight at {airport_code}: "
                f"{actual_conn} minutes, minimum required {min_conn}."
            )

    return True, "Valid itinerary."


def _find_one_stop_options(origin: str, destination: str, time_window_start: str, time_window_end: str) -> List[List[Dict[str, Any]]]:
    start_dt = parse_dt(time_window_start)
    end_dt = parse_dt(time_window_end)

    first_legs = []
    for flight in FLIGHTS:
        dep_dt = parse_dt(flight["departure_time"])
        if flight["origin"] == origin and start_dt <= dep_dt <= end_dt:
            if check_delays(flight["flight_id"])["status"] != "canceled":
                first_legs.append(flight)

    itineraries = []
    for first in first_legs:
        connection_airport = first["destination"]
        second_legs = search_flights(
            origin=connection_airport,
            destination=destination,
            time_window_start=first["arrival_time"],
            time_window_end=time_window_end
        )
        for second in second_legs:
            candidate = [first, second]
            is_valid, _ = validate_connection(candidate)
            if is_valid:
                itineraries.append(candidate)

    return itineraries


def build_candidate_itineraries(origin: str, destination: str, time_window_start: str, time_window_end: str) -> List[List[Dict[str, Any]]]:
    direct = [[f] for f in search_flights(origin, destination, time_window_start, time_window_end)]
    one_stop = _find_one_stop_options(origin, destination, time_window_start, time_window_end)
    return direct + one_stop


def itinerary_total_price(itinerary: List[Dict[str, Any]]) -> float:
    return round(sum(float(f["price"]) for f in itinerary), 2)


def itinerary_arrival_time(itinerary: List[Dict[str, Any]]) -> str:
    return itinerary[-1]["arrival_time"]


def itinerary_departure_time(itinerary: List[Dict[str, Any]]) -> str:
    return itinerary[0]["departure_time"]


def itinerary_airline_sequence(itinerary: List[Dict[str, Any]]) -> List[str]:
    return [f["airline"] for f in itinerary]


def itinerary_stops(itinerary: List[Dict[str, Any]]) -> int:
    return max(0, len(itinerary) - 1)


def itinerary_risk_penalty(itinerary: List[Dict[str, Any]]) -> float:
    if len(itinerary) == 1:
        return 0.0

    penalty = 0.0
    for i in range(len(itinerary) - 1):
        first = itinerary[i]
        second = itinerary[i + 1]
        conn_minutes = minutes_between(first["arrival_time"], second["departure_time"])
        min_conn = AIRPORT_RULES.get(first["destination"], {"min_connection_time": 45})["min_connection_time"]
        buffer_minutes = conn_minutes - min_conn
        if buffer_minutes < 30:
            penalty += 25.0
        elif buffer_minutes < 60:
            penalty += 10.0
    return penalty