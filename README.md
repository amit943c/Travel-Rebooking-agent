# Autonomous Travel Rebooking Agent

A GenAI-powered travel disruption agent that automatically suggests rebooking options when a flight is delayed or canceled. Given a natural-language query like _"My flight AA123 from Dallas to New York is delayed by 3 hours"_, it searches a flight dataset, validates and ranks alternatives using deterministic scoring, and returns explainable recommendations with citations.

## Features

- **Natural language input** — describe your disruption in plain English; the agent extracts the flight, intent, and constraints automatically.
- **Deterministic ranking** — options are scored by arrival time, price delta, number of stops, connection risk, and airline preference. The LLM never decides the ranking.
- **Grounded outputs** — every recommendation cites the exact flight IDs, timing, cost evidence, and airline policies used. No hallucinated flights.
- **Constraint-aware planning** — keywords like _"ASAP"_, _"cheapest"_, _"nonstop"_, or _"same airline"_ translate into programmatic filters and scoring adjustments.
- **Session memory** — follow-up queries refine the previous results instead of recomputing from scratch (e.g. _"Cheapest option only"_, _"Why is option 2 better than option 1?"_).
- **Validation layer** — rejects impossible connections, enforces minimum connection times per airport, and ensures all flights exist in the dataset.
- **Optional LLM explanations** — when an OpenAI API key is configured, GPT-4.1-mini writes concise trade-off explanations for each option; otherwise a template fallback is used.

## Project Structure

```
RebookingAgent/
├── main.py            # FastAPI app — /health and /rebook endpoints
├── agent.py           # Core orchestration: constraints, search, filter, rank, explain
├── tools.py           # Data layer: loads JSON datasets, flight search, connection validation
├── models.py          # Pydantic request/response schemas
├── memory.py          # In-memory per-session state store
├── requirements.txt   # Python dependencies
├── .env               # Environment variables (OPENAI_API_KEY)
├── data/
│   ├── flights.json       # Flight catalog (~30 flights)
│   ├── delays.json        # Per-flight delay/cancellation status
│   ├── policies.json      # Airline change fees and same-day rules
│   └── airport_rules.json # Minimum connection times by airport
└── tests/
    └── test_agent.py      # Integration tests for the agent pipeline
```

## Getting Started

### Prerequisites

- Python 3.10+

### Installation

```bash
git clone <repo-url>
cd RebookingAgent
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Configuration

Create a `.env` file in the project root (or edit the existing one):

```
OPENAI_API_KEY=sk-...   # optional — enables LLM-generated explanations
```

If omitted, the agent still works fully; it will use template-based explanations instead.

### Running the Server

```bash
uvicorn main:app --reload
```

The API will be available at `http://127.0.0.1:8000`. Interactive docs are at `http://127.0.0.1:8000/docs`.

## API Reference

### `GET /health`

Returns `{"status": "ok"}`.

### `POST /rebook`

Submit a rebooking query and receive ranked alternative itineraries.

**Request body:**

```json
{
  "session_id": "user-123",
  "query": "My flight AA123 from Dallas to New York is delayed by 3 hours. Find the best alternative to reach NYC ASAP with minimal cost.",
  "booking_info": {
    "flight_id": "AA123",
    "airline": "AA",
    "origin": "DFW",
    "destination": "JFK",
    "departure_time": "2026-04-13T09:00:00",
    "arrival_time": "2026-04-13T13:00:00",
    "price": 220
  }
}
```

`booking_info` is optional — the agent can extract flight details from the query text.

**Response:**

```json
{
  "session_id": "user-123",
  "interpreted_constraints": {
    "priority": "earliest",
    "max_stops": 1,
    "same_airline_only": false,
    "top_k": 3
  },
  "disrupted_flight": { "flight_id": "AA123", "status": "delayed", "..." : "..." },
  "recommendations": [
    {
      "rank": 1,
      "itinerary": ["AA201"],
      "airline_sequence": ["AA"],
      "total_stops": 0,
      "departure_time": "2026-04-13T11:00:00",
      "arrival_time": "2026-04-13T15:00:00",
      "total_price": 240,
      "price_delta": 20,
      "score": 120.0,
      "explanation": "Uses AA201, arriving at 15:00 — 2 hours after original. Costs $20 more but is the fastest nonstop option.",
      "citations": [
        { "source": "flights.json", "reference_id": "AA201", "note": "DFW to JFK flight used in itinerary." }
      ]
    }
  ],
  "refinement_context": {
    "supports_followups": true,
    "examples": [
      "Cheapest option only",
      "Avoid more than 1 stop",
      "Only same airline",
      "Why is option 2 better than option 1?"
    ]
  },
  "reasoning_summary": "Used deterministic ranking over validated itineraries after applying user constraints."
}
```

### Follow-up Queries

Send another request with the same `session_id` to refine results:

```json
{
  "session_id": "user-123",
  "query": "Only same airline"
}
```

The agent merges new constraints with the existing session state and re-ranks.

## How It Works

```
User query
    │
    ▼
┌─────────────────────┐
│  Extract flight ID   │ ← from query text or booking_info
│  + check delay status│
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│  Infer constraints   │ ← NLP keyword matching (ASAP, cheap, nonstop, etc.)
│  + merge with session│
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│  Search alternatives │ ← direct + one-stop itineraries from dataset
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│  Filter & validate   │ ← max stops, same airline, connection times, route validity
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│  Rank (deterministic)│ ← score = arrival_delay + price_penalty + stop_penalty
│                      │         + risk_penalty + airline_boost
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│  Explain (LLM or    │ ← GPT-4.1-mini writes trade-off summaries
│  template fallback)  │   (ranking is never changed by the LLM)
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│  Update session      │ ← store constraints + ranked results for follow-ups
│  + return response   │
└─────────────────────┘
```

### Scoring Formula

Each candidate itinerary receives a deterministic score (lower is better):

| Component | Formula |
|---|---|
| Arrival delay | Minutes late vs. original arrival |
| Price penalty | `max(0, price_delta) × 2` |
| Stop penalty | `stops × 40` |
| Risk penalty | Based on tight connection times |
| Airline boost | `-10` if same airline as original booking |

The `priority` constraint adjusts weights: _"earliest"_ downweights price; _"cheapest"_ amplifies price sensitivity.

## Dataset

The `data/` directory contains a small, self-contained dataset:

| File | Records | Description |
|---|---|---|
| `flights.json` | ~30 flights | Routes between DFW, JFK, LGA, EWR, ORD, ATL, BOS, MIA, and more |
| `delays.json` | Per-flight entries | Delay minutes and status (`on_time`, `delayed`, `canceled`) |
| `policies.json` | Per-airline entries | Change fees, same-day change rules, priority policies |
| `airport_rules.json` | Per-airport entries | Minimum connection time in minutes |

All data is loaded into memory at startup — no database required.

## Testing

```bash
pytest tests/
```

The test suite covers:
- Constraint enforcement (same-airline filtering)
- Ranking correctness (scores are monotonically non-decreasing)
- Connection validation (multi-segment itineraries have matching airports)
- Follow-up refinement (session memory preserves context)

## Tech Stack

- **FastAPI** + **Uvicorn** — async HTTP API
- **Pydantic** — request/response validation
- **OpenAI Python SDK** — optional LLM explanations (GPT-4.1-mini)
- **python-dotenv** — environment configuration
- **pytest** — testing

## Limitations

- **Static dataset** — flights, delays, and policies are loaded from JSON files at startup. There is no live data feed or real-time schedule integration.
- **Keyword-based constraint parsing** — intent extraction relies on simple keyword matching (`"ASAP"`, `"cheap"`, etc.) rather than full NLU, so unusual phrasings may not be recognized.
- **Single origin assumed** — the agent searches alternatives from the disrupted flight's origin only; it does not consider nearby airports as departure alternatives.
- **No authentication or multi-tenancy** — sessions are keyed by a client-supplied `session_id` with no auth layer.
- **In-memory session store** — session state is lost on server restart.
- **Limited comparison queries** — only the exact phrase _"Why is option 2 better than option 1?"_ is handled; other comparison patterns are not supported.

## Roadmap / Possible Improvements

### Data & Integration
- [ ] Connect to a live flight data API (e.g. FlightAware, Amadeus) instead of static JSON files
- [ ] Add real-time delay/cancellation feeds for dynamic disruption detection
- [ ] Support multi-city and round-trip rebooking scenarios

### Agent Intelligence
- [ ] Replace keyword matching with LLM-based intent and constraint extraction for more natural conversations
- [ ] Adopt a proper agentic framework (LangGraph / ReAct loop) with discrete tool-calling steps for better observability
- [ ] Add multi-turn conversational context — let users ask arbitrary follow-ups, not just predefined patterns
- [ ] Support nearby-airport search (e.g. suggest EWR when user wants JFK)

### Ranking & Scoring
- [ ] Make scoring weights configurable via API or user preferences
- [ ] Add user loyalty program / frequent flyer tier as a ranking signal
- [ ] Incorporate historical on-time performance data into the risk penalty

### Infrastructure & Operations
- [ ] Add persistent session storage (Redis or a database) so state survives restarts
- [ ] Containerize with Docker and add a `docker-compose.yml` for one-command setup
- [ ] Set up CI/CD pipeline (GitHub Actions) with linting, type checking, and automated tests
- [ ] Add structured logging and request tracing for production observability
- [ ] Pin dependency versions in `requirements.txt` for reproducible builds

### API & UX
- [ ] Build a lightweight frontend — a simple Streamlit or React UI where users can type their disruption, see ranked options in cards, and send follow-ups in a chat-like flow (currently the project is API-only with no visual interface)
- [ ] Add WebSocket support for streaming explanations as they are generated
- [ ] Add authentication and rate limiting for production deployment
- [ ] Return OpenAPI examples and richer error responses

### Testing
- [ ] Add unit tests for individual tools (`search_flights`, `validate_connection`, etc.)
- [ ] Add edge-case tests: no available alternatives, all connections invalid, canceled vs. delayed behavior
- [ ] Add load/performance tests for the API
- [ ] Measure and track ranking quality with a benchmark dataset

## Contributing

Contributions are welcome! If you'd like to help:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/my-improvement`)
3. Make your changes and add tests
4. Run the test suite (`pytest tests/`)
5. Open a pull request with a clear description of what you changed and why

Please open an issue first for large changes so we can discuss the approach.

## License

This project is provided as-is for educational and demonstration purposes.
