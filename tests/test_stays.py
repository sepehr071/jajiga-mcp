import json

import pytest
from conftest import fixture

pytestmark = pytest.mark.anyio


async def test_location_search(client, site):
    site["/api/autocomplete"] = fixture("places.json")
    response = json.loads(fixture("search.json"))
    response["rooms"]["pagination"]["page"] = 2
    site["/api/search"] = json.dumps(response)
    places = (await client.call_tool("jjg_places", {"query": " رامسر ", "limit": 1})).structured_content["places"]
    assert site.calls[0].url.params["phrase"] == "رامسر"
    assert len(places) == 1 and places[0]["location_id"] == "303"
    search = (
        await client.call_tool("jjg_search", {"location_id": "303", "page": 2, "instant": True, "limit": 1})
    ).structured_content
    params = site.calls[-1].url.params
    assert (params["locations[]"], params["page"], params["is_instant"], params["per_page"]) == ("303", "2", "1", "1")
    assert len(search["rooms"]) == 1
    first = search["rooms"][0]
    assert first["room_id"] == 3186394 and first["rate_toman"] == 4990000 and first["instant"] is True
    assert first["rating"] == 4.9 and first["max_guests"] == 4


@pytest.mark.parametrize("limit", [1, 2])
async def test_instant_property_checked_before_limit(client, site, limit):
    response = json.loads(fixture("search.json"))
    response["rooms"]["items"].reverse()
    site["/api/search"] = json.dumps(response)
    args = {"location_id": "303", "limit": limit}
    filtered = (await client.call_tool("jjg_search", dict(args, instant=True))).structured_content
    assert [r["room_id"] for r in filtered["rooms"]] == [3186394]
    assert filtered["rooms"][0]["instant"] is True
    ordinary = (await client.call_tool("jjg_search", args)).structured_content
    assert ordinary["rooms"][0]["room_id"] == 3179456


async def test_reject_substituted_page(client, site):
    site["/api/search"] = fixture("search.json")
    assert (await client.call_tool("jjg_search", {"location_id": "303", "page": 2})).is_error


@pytest.mark.parametrize(
    "pagination",
    [
        {"total": 1},
        {"page": 1, "per_page": 3, "total": 20},
        {"page": 2, "per_page": 3, "total": 3},
        {"page": 2, "per_page": 2, "total": 20},
    ],
)
async def test_reject_unconfirmed_review_page(client, site, pagination):
    data = json.loads(fixture("reviews.json"))
    data["pagination"] = pagination
    site["/api/room/3186394/reviews"] = json.dumps(data)
    result = await client.call_tool("jjg_reviews", {"room_id": 3186394, "page": 2, "limit": 3})
    assert result.is_error


@pytest.mark.parametrize("page,count", [(2, 1), (500, 0)])
async def test_review_pagination(client, site, page, count):
    data = json.loads(fixture("reviews.json"))
    data["pagination"] = {"page": page, "per_page": 3, "count": count, "total": 4}
    data["items"] = data["items"][:count]
    site["/api/room/3186394/reviews"] = json.dumps(data)
    result = await client.call_tool("jjg_reviews", {"room_id": 3186394, "page": page, "limit": 3})
    assert result.structured_content["page"] == page
    assert len(result.structured_content["reviews"]) == count
    assert dict(site.calls[0].url.params) == {"page": str(page), "per_page": "3"}


async def test_room_and_related_reads(client, site):
    path = "/api/room/3186394"
    site[path] = fixture("room.json")
    site[path + "/reviews"] = fixture("reviews.json")
    site[path + "/nights"] = fixture("calendar.json")
    site["/api/search"] = fixture("search.json")
    args = {"room_id": 3186394}
    d = (await client.call_tool("jjg_room", args)).structured_content
    assert d["city"] == "رامسر" and d["extra_guest_toman"] == 1000000 and "wifi" in d["amenities"]
    assert d["min_rate_toman"] == 4990000 and "host" not in d
    nights = (await client.call_tool("jjg_calendar", dict(args, start="2026-12-15", limit=2))).structured_content[
        "nights"
    ]
    assert len(nights) == 2 and nights[0]["blocked"] and nights[1]["blocked"] is False
    assert nights[1]["price_toman"] == 5900000 and nights[0]["min_nights"] == 2
    reviews = (await client.call_tool("jjg_reviews", args)).structured_content["reviews"]
    assert reviews == [{"rating": 5, "date": "2026-12-05", "excerpt": "خانه تمیز بود."}]
    similar = (await client.call_tool("jjg_similar", args)).structured_content["rooms"]
    assert [r["room_id"] for r in similar] == [3179456] and site.calls[-1].url.params["similar[]"] == "3186394"


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("jjg_places", {"query": "   "}),
        ("jjg_search", {"location_id": "../admin"}),
        ("jjg_search", {"location_id": "303", "limit": 0}),
        ("jjg_room", {"room_id": -2}),
        ("jjg_calendar", {"room_id": 1, "start": "2026-02-31"}),
    ],
)
async def test_bad_arguments(client, site, tool, args):
    assert (await client.call_tool(tool, args)).is_error
    assert not site.calls


@pytest.mark.parametrize("body", ["<html>busy</html>", "[]", "{}"])
async def test_bad_reply(client, site, body):
    site["/api/autocomplete"] = body
    assert (await client.call_tool("jjg_places", {"query": "تهران"})).is_error


async def test_no_match(client, site):
    site["/api/search"] = '{"rooms":{"items":[],"pagination":{"total":0}}}'
    assert (await client.call_tool("jjg_search", {"location_id": "9999999"})).structured_content["rooms"] == []
