from fastapi import FastAPI, HTTPException
from models import QueryRequest, AgentResponse, RecommendationOption, Citation
from agent import process_query

app = FastAPI(title="Autonomous Travel Rebooking Agent")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/rebook", response_model=AgentResponse)
def rebook(request: QueryRequest):
    try:
        result = process_query(
            session_id=request.session_id,
            query=request.query,
            booking_info=request.booking_info.model_dump() if request.booking_info else None
        )

        recommendations = []
        for idx, (opt, explanation) in enumerate(zip(result["ranked"], result["explanations"]), start=1):
            itinerary = opt["itinerary"]
            recommendations.append(
                RecommendationOption(
                    rank=idx,
                    itinerary=[f["flight_id"] for f in itinerary],
                    airline_sequence=opt["airlines"],
                    total_stops=opt["stops"],
                    departure_time=opt["departure_time"],
                    arrival_time=opt["arrival_time"],
                    total_price=opt["total_price"],
                    price_delta=opt["price_delta"],
                    score=opt["score"],
                    explanation=explanation,
                    citations=[Citation(**c) for c in opt["citations"]]
                )
            )

        return AgentResponse(
            session_id=request.session_id,
            interpreted_constraints=result["constraints"],
            disrupted_flight=result["disrupted_flight"],
            recommendations=recommendations,
            refinement_context={
                "supports_followups": True,
                "examples": [
                    "Cheapest option only",
                    "Avoid more than 1 stop",
                    "Only same airline",
                    "Why is option 2 better than option 1?"
                ]
            },
            reasoning_summary=result["reasoning_summary"]
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))