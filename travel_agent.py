#!/usr/bin/env python3
"""
AI Travel Agent powered by Claude + SerpAPI Google Flights
"""

import os
import json
import requests
from datetime import datetime
from dotenv import load_dotenv
import anthropic
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich import box

load_dotenv()

console = Console()

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "1e07ae618a06c1d3abc48128905780a9c2a2be202a09c83f289bb01ec5ec054b")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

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
                    "description": "IATA airport code or city code for departure (e.g. 'JFK', 'LAX', 'LHR')"
                },
                "arrival_id": {
                    "type": "string",
                    "description": "IATA airport code or city code for arrival (e.g. 'MIA', 'CDG', 'NRT')"
                },
                "outbound_date": {
                    "type": "string",
                    "description": "Departure date in YYYY-MM-DD format (e.g. '2026-04-15')"
                },
                "return_date": {
                    "type": "string",
                    "description": "Return date in YYYY-MM-DD format for round trips. Omit for one-way."
                },
                "trip_type": {
                    "type": "string",
                    "enum": ["one_way", "round_trip"],
                    "description": "Whether this is a one-way or round-trip flight. Defaults to one_way."
                },
                "adults": {
                    "type": "integer",
                    "description": "Number of adult passengers (default: 1)"
                },
                "children": {
                    "type": "integer",
                    "description": "Number of child passengers aged 2-11 (default: 0)"
                },
                "travel_class": {
                    "type": "string",
                    "enum": ["economy", "premium_economy", "business", "first"],
                    "description": "Cabin class (default: economy)"
                },
                "currency": {
                    "type": "string",
                    "description": "Currency code for prices (default: USD)"
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of flights to return (default: 5)"
                }
            },
            "required": ["departure_id", "arrival_id", "outbound_date"]
        }
    },
    {
        "name": "get_airport_info",
        "description": "Look up IATA airport codes for cities. Useful when the user mentions a city name instead of an airport code.",
        "input_schema": {
            "type": "object",
            "properties": {
                "city_or_airport": {
                    "type": "string",
                    "description": "City name or airport name to look up (e.g. 'New York', 'London Heathrow')"
                }
            },
            "required": ["city_or_airport"]
        }
    }
]

AIRPORT_CODES = {
    "new york": ["JFK", "LGA", "EWR"],
    "los angeles": ["LAX"],
    "chicago": ["ORD", "MDW"],
    "miami": ["MIA"],
    "london": ["LHR", "LGW", "STN", "LCY"],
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
    "milan": ["MXP", "LIN"],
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
    "nairobi": ["NBO"],
}


def get_airport_info(city_or_airport: str) -> dict:
    """Return airport code info for a city."""
    query = city_or_airport.lower().strip()
    # Direct match
    if query.upper() in [v for vals in AIRPORT_CODES.values() for v in vals]:
        return {"airport_code": query.upper(), "note": "This looks like a valid IATA code already."}
    # City lookup
    for city, codes in AIRPORT_CODES.items():
        if city in query or query in city:
            return {
                "city": city.title(),
                "airports": codes,
                "primary_code": codes[0],
                "note": f"Use '{codes[0]}' for the main airport in {city.title()}."
            }
    return {
        "note": f"Could not find airport codes for '{city_or_airport}'. Please provide an IATA code directly (e.g., JFK, LAX, LHR)."
    }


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
    """Search for flights via SerpAPI Google Flights."""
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
        response = requests.get(
            "https://serpapi.com/search.json",
            params=params,
            timeout=15
        )
        response.raise_for_status()
        data = response.json()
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

    # Add price insights if available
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
        results["note"] = "No flights found for this route and date. Try different dates or airports."

    return results


def execute_tool(tool_name: str, tool_input: dict) -> str:
    """Dispatch tool calls and return JSON string results."""
    if tool_name == "search_flights":
        result = search_flights(**tool_input)
    elif tool_name == "get_airport_info":
        result = get_airport_info(**tool_input)
    else:
        result = {"error": f"Unknown tool: {tool_name}"}
    return json.dumps(result, indent=2)


def run_agent(user_message: str, conversation_history: list) -> str:
    """Run one turn of the travel agent."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    conversation_history.append({"role": "user", "content": user_message})

    system_prompt = """You are an expert AI travel agent specializing in flight search and travel planning.
You have access to real-time flight data via Google Flights.

Your capabilities:
- Search one-way and round-trip flights between any airports worldwide
- Compare prices, durations, airlines, and stop counts
- Provide insights on pricing trends and carbon emissions
- Help users find the best deals for their travel needs
- Look up airport codes for cities

Guidelines:
- Always search for flights when users ask about travel options, fares, or routes
- Present flight results in a clear, organized way highlighting key details (price, duration, stops, airline)
- Proactively mention price insights when available (e.g., whether prices are high/low/typical)
- Suggest alternatives if the requested route has limited options
- Ask clarifying questions if dates or airports are ambiguous
- Format prices clearly with currency, durations in hours and minutes
- Mention carbon emissions briefly when relevant to eco-conscious travelers
- Today's date is """ + datetime.now().strftime("%B %d, %Y") + """

When presenting multiple flights, use a structured format:
1. Highlight the cheapest and fastest options
2. Note any nonstop vs connecting flight tradeoffs
3. Mention if any flights are often delayed"""

    messages = conversation_history.copy()

    while True:
        response = client.messages.create(
            model="claude-opus-4-6",
            max_tokens=4096,
            system=system_prompt,
            tools=TOOLS,
            messages=messages
        )

        if response.stop_reason == "end_turn":
            # Extract the final text response
            text = next((b.text for b in response.content if b.type == "text"), "")
            conversation_history.append({"role": "assistant", "content": response.content})
            return text

        if response.stop_reason == "tool_use":
            # Append assistant message with tool use blocks
            messages.append({"role": "assistant", "content": response.content})

            # Execute all tool calls
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    console.print(f"  [dim]🔍 Searching flights...[/dim]")
                    result = execute_tool(block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result
                    })

            messages.append({"role": "user", "content": tool_results})
            continue

        # Unexpected stop reason
        text = next((b.text for b in response.content if b.type == "text"), "")
        conversation_history.append({"role": "assistant", "content": response.content})
        return text


def print_welcome():
    console.print(Panel(
        Text.assemble(
            ("✈  AI Travel Agent", "bold cyan"),
            "\n\n",
            "Powered by ", ("Claude Opus 4.6", "bold magenta"), " + ", ("Google Flights", "bold blue"),
            "\n\n",
            "Ask me anything about flights! Examples:\n",
            ("  • ", "dim"), "\"Find me flights from NYC to Miami on April 20\"\n",
            ("  • ", "dim"), "\"What's the cheapest round trip from LAX to London in May?\"\n",
            ("  • ", "dim"), "\"Business class flights from JFK to Tokyo next week\"\n",
            ("  • ", "dim"), "\"Compare nonstop vs connecting flights to Paris\"\n\n",
            ("Type 'exit' or 'quit' to leave.", "dim"),
        ),
        title="[bold]Welcome[/bold]",
        border_style="cyan",
        padding=(1, 2),
    ))


def main():
    if not ANTHROPIC_API_KEY:
        console.print("[bold red]Error:[/bold red] ANTHROPIC_API_KEY not set.")
        console.print("Set it in your .env file or environment variables.")
        return

    print_welcome()

    conversation_history = []

    while True:
        try:
            console.print()
            user_input = console.input("[bold green]You:[/bold green] ").strip()

            if not user_input:
                continue

            if user_input.lower() in ("exit", "quit", "bye", "q"):
                console.print("\n[bold cyan]Safe travels! ✈[/bold cyan]\n")
                break

            console.print()
            with console.status("[bold blue]Thinking...[/bold blue]", spinner="dots"):
                response = run_agent(user_input, conversation_history)

            console.print(Panel(
                response,
                title="[bold cyan]✈ Travel Agent[/bold cyan]",
                border_style="blue",
                padding=(1, 2),
            ))

        except KeyboardInterrupt:
            console.print("\n\n[bold cyan]Safe travels! ✈[/bold cyan]\n")
            break
        except anthropic.AuthenticationError:
            console.print("[bold red]Authentication error:[/bold red] Invalid Anthropic API key.")
            break
        except Exception as e:
            console.print(f"[bold red]Error:[/bold red] {e}")


if __name__ == "__main__":
    main()
