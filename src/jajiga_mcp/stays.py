"""Jajiga destinations, accommodation, review and nightly calendar reads."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .http import SITE, fetch
from .registry import tool

API = "https://api.jajiga.com/api"
RoomId = Annotated[int, Field(ge=1, le=999999999, description="Numeric room_id from jjg_search.")]
Limit = Annotated[int, Field(ge=1, le=18, description="Maximum number of results.")]
Page = Annotated[int, Field(ge=1, le=500, description="One-based page. Keep limit fixed when paging.")]


async def _api(path, expected, params=None):
    raw = await fetch(API + path, params)
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ToolError("Jajiga returned invalid JSON.") from exc
    if not isinstance(data, dict) or expected not in data:
        raise ToolError("Unexpected Jajiga response. Check the id or try again later.")
    return data


@tool("Find rental destinations")
async def jjg_places(
    query: Annotated[
        str, Field(min_length=1, max_length=80, description="Persian city, province or district, e.g. رامسر.")
    ],
    limit: Limit = 8,
) -> dict:
    """Find Jajiga location IDs, names and approximate rental counts."""
    if not query.strip():
        raise ToolError("Enter a destination.")
    data = await _api("/autocomplete", "items", {"phrase": query.strip()})
    return {
        "places": [
            {
                "location_id": str(p["id"]),
                "name": p["label"],
                "area": p.get("sub_label"),
                "kind": p.get("type"),
                "listed": p.get("rooms_count"),
            }
            for p in data["items"]
            if re.fullmatch(r"[pd]?[0-9]{1,9}", str(p.get("id", "")))
        ][:limit]
    }


def _card(r):
    rating = r.get("rating") or {}
    return {
        "room_id": r["id"],
        "title": r["title"],
        "city": r.get("city_name"),
        "province": r.get("province_name"),
        "bedrooms": r.get("bedrooms"),
        "area_m2": r.get("floor_area"),
        "max_guests": r.get("max_guest_number"),
        "rate_toman": r.get("price_after_discount", r.get("price")),
        "rating": rating.get("total"),
        "review_count": rating.get("count"),
        "instant": "is_instant" in (r.get("properties") or []),
        "url": f"{SITE}/room/{r['id']}",
    }


@tool("Search vacation rentals")
async def jjg_search(
    location_id: Annotated[
        str, Field(pattern=r"^[pd]?[0-9]{1,9}$", description="Location ID from jjg_places, e.g. 303 or d143.")
    ],
    instant: bool = False,
    page: Page = 1,
    limit: Limit = 6,
) -> dict:
    """List rentals in and near one location with prices, maximum guests and ratings.

    Set instant to restrict results to properties marked for instant booking.
    """
    data = await _api(
        "/search",
        "rooms",
        {
            "locations[]": location_id,
            "with[]": "rooms",
            "is_instant": 1 if instant else None,
            "page": page,
            "per_page": limit,
        },
    )
    rooms = data["rooms"]
    if not isinstance(rooms, dict) or not isinstance(rooms.get("items"), list):
        raise ToolError("Jajiga did not return a rental list.")
    pagination = rooms.get("pagination")
    if not isinstance(pagination, dict) or str(pagination.get("page", 1)) != str(page):
        raise ToolError("Jajiga did not return the requested page.")
    if not isinstance(pagination.get("total"), int):
        raise ToolError("Jajiga did not return a total.")
    rows = [r for r in rooms["items"] if not instant or "is_instant" in (r.get("properties") or [])]
    return {"total": pagination["total"], "page": page, "rooms": [_card(r) for r in rows[:limit]]}


@tool("Rental amenities and terms")
async def jjg_room(room_id: RoomId) -> dict:
    """Read capacity, amenities, policies, rates and rating details for a rental."""
    r = await _api(f"/room/{room_id}", "title")
    if r.get("id") != room_id:
        raise ToolError("Jajiga returned a different room.")
    rating = r.get("ratings") or {}
    return {
        "room_id": room_id,
        "title": r["title"],
        "city": r["city"]["name"],
        "province": r["province"]["name"],
        "types": r.get("types"),
        "area_m2": r.get("floor_area"),
        "bedrooms": r.get("bedrooms"),
        "included_guests": r.get("guest_number"),
        "max_guests": r.get("max_guest_number"),
        "min_nights": r.get("stays_min"),
        "min_rate_toman": r.get("min_price"),
        "extra_guest_toman": r.get("extra_price"),
        "instant": r.get("is_instant"),
        "arrival_from_hour": r.get("entrance_time_min"),
        "arrival_until_hour": r.get("entrance_time_max"),
        "departure_hour": r.get("leaving_time"),
        "amenities": [x["name"] for x in r.get("features") or []][:60],
        "rule_codes": r.get("rules"),
        "cancellation": r.get("cancellation_policy"),
        "ratings": {
            k: rating.get(k)
            for k in ("total", "count", "cleanliness", "accuracy", "location", "value", "communication")
        },
        "url": f"{SITE}/room/{room_id}",
    }


@tool("Nightly rates and blocked dates")
async def jjg_calendar(
    room_id: RoomId,
    start: Annotated[
        str | None, Field(description="First Gregorian date, YYYY-MM-DD. Defaults to the first posted night.")
    ] = None,
    limit: Annotated[int, Field(ge=1, le=60)] = 14,
) -> dict:
    """Read posted dates, nightly prices, minimum stays and blocks without reserving.

    Dates outside the published calendar have unknown availability. Prices exclude any additional guest fees.
    """
    if start is not None:
        try:
            if date.fromisoformat(start).isoformat() != start:
                raise ValueError
        except ValueError as exc:
            raise ToolError("Use a valid Gregorian date in YYYY-MM-DD format.") from exc
    data = await _api(f"/room/{room_id}/nights", "nights")
    room = data["room"]
    if room.get("id") != room_id:
        raise ToolError("Mismatched calendar.")
    rows = data["nights"]
    return {
        "room_id": room_id,
        "posted_until": rows[-1]["date"] if rows else None,
        "nights": [
            {
                "date": n["date"],
                "price_toman": n.get("price"),
                "blocked": bool(n.get("is_unavailable")),
                "instant": bool(n.get("is_instant")),
                "min_nights": n.get("stays_min", room.get("stays_min")),
            }
            for n in rows
            if not start or n["date"] >= start
        ][:limit],
    }


@tool("Rental review excerpts")
async def jjg_reviews(room_id: RoomId, page: Page = 1, limit: Annotated[int, Field(ge=1, le=10)] = 5) -> dict:
    """Read a page of guest ratings and short excerpts without author information."""
    data = await _api(f"/room/{room_id}/reviews", "items", {"page": page, "per_page": limit})
    pagination = data.get("pagination")
    items = data["items"]
    if not isinstance(pagination, dict) or not isinstance(items, list):
        raise ToolError("Jajiga did not return a review list.")
    total = pagination.get("total")
    if (
        pagination.get("page") != page
        or pagination.get("per_page") != limit
        or type(total) is not int
        or total < 0
        or (items and (page - 1) * limit + len(items) > total)
    ):
        raise ToolError("Jajiga did not return the requested review page.")
    return {
        "room_id": room_id,
        "page": page,
        "total": total,
        "reviews": [
            {
                "date": (r.get("created_at") or "")[:10],
                "rating": r.get("rating"),
                "excerpt": (r.get("content") or "")[:160],
            }
            for r in items[:limit]
        ],
    }


@tool("Similar rentals")
async def jjg_similar(room_id: RoomId, limit: Limit = 5) -> dict:
    """Find alternative rentals recommended by Jajiga for one listing."""
    data = await _api("/search", "rooms", {"similar[]": room_id, "with[]": "rooms", "per_page": limit})
    return {"room_id": room_id, "rooms": [_card(r) for r in data["rooms"]["items"] if r["id"] != room_id][:limit]}
