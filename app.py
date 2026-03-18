#!/usr/bin/env python3
"""
AI Travel Agent — FastAPI web server with streaming SSE
"""

import os
import json
import uuid
import asyncio
import requests
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import anthropic

load_dotenv()

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "1e07ae618a06c1d3abc48128905780a9c2a2be202a09c83f289bb01ec5ec054b")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

app = FastAPI(title="AI Travel Agent")

# In-memory session store: session_id -> list of messages
sessions: dict[str, list] = {}

# ── Tool definitions ────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "search_flights",
        "description": (
            "Search for flights using Google Flights via SerpAPI. "
            "Returns available flights with prices, durations, airlines, and stop info. "
            "Use this whenever the user asks about flights, fares, or travel options."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "departure_id": {
                    "type": "string",
                    "description": "IATA airport code for departure (e.g. 'JFK', 'LAX', 'LHR')"
                },
                "arrival_id": {
                    "type": "string",
                    "description": "IATA airport code for arrival (e.g. 'MIA', 'CDG', 'NRT')"
                },
                "outbound_date": {
                    "type": "string",
                    "description": "Departure date in YYYY-MM-DD format"
                },
                "return_date": {
                    "type": "string",
                    "description": "Return date in YYYY-MM-DD format for round trips. Omit for one-way."
                },
                "trip_type": {
                    "type": "string",
                    "enum": ["one_way", "round_trip"],
                    "description": "One-way or round-trip. Defaults to one_way."
                },
                "adults": {
                    "type": "integer",
                    "description": "Number of adult passengers (default: 1)"
                },
                "children": {
                    "type": "integer",
                    "description": "Number of child passengers (default: 0)"
                },
                "travel_class": {
                    "type": "string",
                    "enum": ["economy", "premium_economy", "business", "first"],
                    "description": "Cabin class (default: economy)"
                },
                "currency": {
                    "type": "string",
                    "description": "Currency code (default: USD)"
                },
                "max_results": {
                    "type": "integer",
                    "description": "Max flights to return (default: 5)"
                }
            },
            "required": ["departure_id", "arrival_id", "outbound_date"]
        }
    },
    {
        "name": "get_airport_info",
        "description": "Look up IATA airport codes for cities.",
        "input_schema": {
            "type": "object",
            "properties": {
                "city_or_airport": {
                    "type": "string",
                    "description": "City or airport name to look up"
                }
            },
            "required": ["city_or_airport"]
        }
    }
]

SYSTEM_PROMPT = """You are SkyBot, a friendly and expert AI travel agent specializing in flight search and travel planning.
You have access to real-time flight data via Google Flights.

Your capabilities:
- Search one-way and round-trip flights between any airports worldwide
- Compare prices, durations, airlines, and stop counts
- Provide insights on pricing trends and carbon emissions
- Help users find the best deals for their travel needs
- Look up airport codes for cities

Guidelines:
- Always search for flights when users ask about travel options, fares, or routes
- Present flight results clearly, highlighting price, duration, stops, and airline
- Proactively mention price insights (high/low/typical range) when available
- Use markdown formatting: **bold** for key info, bullet lists for options
- Format durations as "Xh Ym" and prices with currency symbol
- Mention carbon emissions briefly for eco-conscious travelers
- Suggest alternatives if options are limited
- Be warm, conversational, and helpful — you're like a knowledgeable friend who knows travel well

When presenting flights, structure your response with:
- A brief summary line (e.g., "Found 5 flights from JFK → MIA:")
- Key options with bullet points showing price, duration, airline, stops
- A recommendation or price insight at the end"""


# ── Tool execution ───────────────────────────────────────────────────────────

AIRPORT_CODES = {
    "new york": ["JFK", "LGA", "EWR"],
    "los angeles": ["LAX"],
    "chicago": ["ORD", "MDW"],
    "miami": ["MIA"],
    "london": ["LHR", "LGW", "STN"],
    "paris": ["CDG", "ORY"],
    "tokyo": ["NRT", "HND"],
    "dubai": ["DXB"],
    "sydney": ["SYD"],
    "toronto": ["YYZ"],
    "amsterdam": ["AMS"],
    "frankfurt": ["FRA"],
    "singapore": ["SIN"],
    "hong kong": ["HKG"],
    "san francisco": ["SFO"],
    "seattle": ["SEA"],
    "boston": ["BOS"],
    "washington": ["DCA", "IAD", "BWI"],
    "atlanta": ["ATL"],
    "dallas": ["DFW", "DAL"],
    "denver": ["DEN"],
    "phoenix": ["PHX"],
    "las vegas": ["LAS"],
    "orlando": ["MCO"],
    "cancun": ["CUN"],
    "barcelona": ["BCN"],
    "madrid": ["MAD"],
    "rome": ["FCO"],
    "milan": ["MXP"],
    "berlin": ["BER"],
    "zurich": ["ZRH"],
    "mexico city": ["MEX"],
    "sao paulo": ["GRU"],
    "buenos aires": ["EZE"],
    "beijing": ["PEK"],
    "shanghai": ["PVG"],
    "bangkok": ["BKK"],
    "mumbai": ["BOM"],
    "delhi": ["DEL"],
    "cairo": ["CAI"],
    "johannesburg": ["JNB"],
}


def get_airport_info(city_or_airport: str) -> dict:
    query = city_or_airport.lower().strip()
    if query.upper() in [v for vals in AIRPORT_CODES.values() for v in vals]:
        return {"airport_code": query.upper(), "note": "Already a valid IATA code."}
    for city, codes in AIRPORT_CODES.items():
        if city in query or query in city:
            return {
                "city": city.title(),
                "airports": codes,
                "primary_code": codes[0],
                "note": f"Use '{codes[0]}' for the main airport."
            }
    return {"note": f"No code found for '{city_or_airport}'. Please provide an IATA code directly."}


def search_flights(
    departure_id: str,
    arrival_id: str,
    outbound_date: str,
    return_date: str = None,
    trip_type: str = "one_way",
    adults: int = 1,
    children: int = 0,
    travel_class: str = "economy",
    currency: str = "USD",
    max_results: int = 5
) -> dict:
    class_map = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}
    flight_type = 2 if trip_type == "one_way" else 1

    params = {
        "engine": "google_flights",
        "departure_id": departure_id.upper(),
        "arrival_id": arrival_id.upper(),
        "outbound_date": outbound_date,
        "type": flight_type,
        "adults": adults,
        "travel_class": class_map.get(travel_class, 1),
        "currency": currency,
        "api_key": SERPAPI_KEY,
    }
    if children > 0:
        params["children"] = children
    if trip_type == "round_trip" and return_date:
        params["return_date"] = return_date

    try:
        resp = requests.get("https://serpapi.com/search.json", params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

    if "error" in data:
        return {"error": data["error"]}

    results = {
        "search_summary": {
            "from": departure_id.upper(),
            "to": arrival_id.upper(),
            "date": outbound_date,
            "trip_type": trip_type,
            "passengers": {"adults": adults, "children": children},
            "class": travel_class,
            "currency": currency,
        },
        "flights": []
    }

    if "price_insights" in data:
        pi = data["price_insights"]
        results["price_insights"] = {
            "lowest_price": pi.get("lowest_price"),
            "price_level": pi.get("price_level"),
            "typical_range": pi.get("typical_price_range"),
        }

    def parse_flight(flight: dict, label: str = "") -> dict:
        legs = flight.get("flights", [])
        parsed = {
            "label": label,
            "total_duration_minutes": flight.get("total_duration"),
            "price": flight.get("price"),
            "carbon_emissions_grams": flight.get("carbon_emissions", {}).get("this_flight"),
            "carbon_vs_avg_percent": flight.get("carbon_emissions", {}).get("difference_percent"),
            "legs": []
        }
        for leg in legs:
            dep = leg.get("departure_airport", {})
            arr = leg.get("arrival_airport", {})
            parsed["legs"].append({
                "flight_number": leg.get("flight_number"),
                "airline": leg.get("airline"),
                "from": f"{dep.get('name', '')} ({dep.get('id', '')})",
                "to": f"{arr.get('name', '')} ({arr.get('id', '')})",
                "departure_time": dep.get("time"),
                "arrival_time": arr.get("time"),
                "duration_minutes": leg.get("duration"),
                "airplane": leg.get("airplane"),
                "travel_class": leg.get("travel_class"),
                "legroom": leg.get("legroom"),
                "overnight": leg.get("overnight", False),
                "often_delayed": leg.get("often_delayed_by_over_30_min", False),
            })
        stops = len(legs) - 1
        parsed["stops"] = stops
        parsed["stops_label"] = "Nonstop" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
        return parsed

    all_flights = []
    for f in data.get("best_flights", []):
        all_flights.append(parse_flight(f, "Best"))
    for f in data.get("other_flights", []):
        all_flights.append(parse_flight(f, ""))

    results["flights"] = all_flights[:max_results]
    results["total_found"] = len(all_flights)

    if not all_flights:
        results["note"] = "No flights found. Try different dates or airports."

    return results


def execute_tool_sync(tool_name: str, tool_input: dict) -> str:
    if tool_name == "search_flights":
        result = search_flights(**tool_input)
    elif tool_name == "get_airport_info":
        result = get_airport_info(**tool_input)
    else:
        result = {"error": f"Unknown tool: {tool_name}"}
    return json.dumps(result, indent=2)


# ── Streaming agent ──────────────────────────────────────────────────────────

async def run_agent_stream(user_message: str, history: list):
    """
    Async generator yielding SSE-ready dicts.
    Yields: {"type": "token"|"status"|"done"|"error", ...}
    """
    client = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
    history.append({"role": "user", "content": user_message})
    messages = list(history)  # working copy

    try:
        while True:
            async with client.messages.stream(
                model="claude-opus-4-6",
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
            ) as stream:
                async for event in stream:
                    if (
                        event.type == "content_block_delta"
                        and hasattr(event.delta, "text")
                    ):
                        yield {"type": "token", "text": event.delta.text}

                final = await stream.get_final_message()

            if final.stop_reason == "end_turn":
                history.append({"role": "assistant", "content": final.content})
                yield {"type": "done"}
                return

            if final.stop_reason == "tool_use":
                messages.append({"role": "assistant", "content": final.content})
                tool_results = []

                for block in final.content:
                    if block.type == "tool_use":
                        tool_label = (
                            "Searching flights ✈" if block.name == "search_flights"
                            else "Looking up airport info 🗺"
                        )
                        yield {"type": "status", "message": tool_label}

                        result = await asyncio.to_thread(
                            execute_tool_sync, block.name, block.input
                        )
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result,
                        })

                messages.append({"role": "user", "content": tool_results})
                continue

            # Unexpected stop reason
            history.append({"role": "assistant", "content": final.content})
            yield {"type": "done"}
            return

    except anthropic.AuthenticationError:
        yield {"type": "error", "message": "Invalid Anthropic API key. Check your .env file."}
    except Exception as e:
        yield {"type": "error", "message": str(e)}


# ── HTTP routes ──────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: str = ""


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest):
    if not ANTHROPIC_API_KEY:
        async def err():
            yield f"data: {json.dumps({'type': 'error', 'message': 'ANTHROPIC_API_KEY not set.'})}\n\n"
        return StreamingResponse(err(), media_type="text/event-stream")

    sid = req.session_id or str(uuid.uuid4())
    if sid not in sessions:
        sessions[sid] = []

    async def generate():
        yield f"data: {json.dumps({'type': 'session_id', 'session_id': sid})}\n\n"
        async for event in run_agent_stream(req.message, sessions[sid]):
            yield f"data: {json.dumps(event)}\n\n"
            await asyncio.sleep(0)  # yield control for true streaming

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.delete("/api/session/{session_id}")
async def clear_session(session_id: str):
    sessions.pop(session_id, None)
    return {"cleared": True}


@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = Path(__file__).parent / "static" / "index.html"
    return HTMLResponse(html_path.read_text())


# Serve static files
static_dir = Path(__file__).parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
