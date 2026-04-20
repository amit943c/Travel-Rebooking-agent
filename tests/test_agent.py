from agent import process_query

def test_constraint_and_ranking_and_invalid_route_rejection():
    session_id = "test_session_1"

    result = process_query(
        session_id=session_id,
        query="My flight AA123 from Dallas to New York is delayed by 3 hours. Find the best alternative to reach NYC ASAP with minimal cost and explain your recommendation.",
        booking_info=None
    )

    assert len(result["ranked"]) >= 1

    scores = [r["score"] for r in result["ranked"]]
    assert scores == sorted(scores)

    follow_up = process_query(
        session_id=session_id,
        query="Only same airline and cheapest option only",
        booking_info=None
    )

    assert len(follow_up["ranked"]) == 1
    assert all(f["airline"] == "AA" for f in follow_up["ranked"][0]["itinerary"])


    for ranked in result["ranked"]:
        itinerary = ranked["itinerary"]
        if len(itinerary) > 1:
            for i in range(len(itinerary) - 1):
                assert itinerary[i]["destination"] == itinerary[i+1]["origin"]

    