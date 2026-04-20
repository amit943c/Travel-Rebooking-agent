from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class BookingInfo(BaseModel):
    flight_id: Optional[str] = None
    airline: Optional[str] = None
    origin: Optional[str] = None
    destination: Optional[str] = None
    departure_time: Optional[str] = None
    arrival_time: Optional[str] = None
    price: Optional[float] = None


class QueryRequest(BaseModel):
    session_id: str
    query: str
    booking_info: Optional[BookingInfo] = None

class QueryResponse(BaseModel):
    session_id: str
    query: str
    booking_info: Optional[BookingInfo] = None

class Citation(BaseModel):
    source: str
    reference_id: str
    note: str

class RecommendationOption(BaseModel):
    rank: int
    itinerary: List[str]
    airline_sequence: List[str]
    total_stops: int
    departure_time: str
    arrival_time: str
    total_price: float
    price_delta: float
    score: float
    explanation: str
    citations: List[Citation]

class AgentResponse(BaseModel):
    session_id: str
    interpreted_constraints: Dict[str, Any]
    disrupted_flight: Optional[Dict[str, Any]] = None
    recommendations: List[RecommendationOption]
    refinement_context: Dict[str, Any] = Field(default_factory=dict)
    reasoning_summary: str
