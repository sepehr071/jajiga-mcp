import pytest

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_live_ramsar(client):
    places = (await client.call_tool("jjg_places", {"query": "رامسر"})).structured_content["places"]
    loc = next(p["location_id"] for p in places if p["name"] == "رامسر")
    rooms = (await client.call_tool("jjg_search", {"location_id": loc, "limit": 5})).structured_content["rooms"]
    assert 0 < len(rooms) <= 5
    room = next((x for x in rooms if x.get("review_count")), rooms[0])
    args = {"room_id": room["room_id"]}
    d = (await client.call_tool("jjg_room", args)).structured_content
    assert d["room_id"] == room["room_id"] and d["title"] and d["max_guests"] >= 1
    nights = (await client.call_tool("jjg_calendar", args)).structured_content["nights"]
    assert nights and len(nights) <= 14 and nights[0]["date"]
    reviews = (await client.call_tool("jjg_reviews", args)).structured_content
    assert "reviews" in reviews and isinstance(reviews["reviews"], list)
    similar = (await client.call_tool("jjg_similar", args)).structured_content["rooms"]
    assert similar and all(r["room_id"] != room["room_id"] for r in similar)


async def test_live_instant_filter(client):
    for page in (1, 2):
        data = (
            await client.call_tool("jjg_search", {"location_id": "186", "instant": True, "limit": 3, "page": page})
        ).structured_content
        assert data["page"] == page and data["rooms"] and all(r["instant"] for r in data["rooms"])
