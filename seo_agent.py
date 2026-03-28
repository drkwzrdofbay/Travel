#!/usr/bin/env python3
"""
SEO Super Agent — FastAPI server with Claude-powered streaming agent.
Integrates: Google Analytics 4, Google Search Console,
            Shopify Admin API, PageSpeed Insights, SerpAPI.
"""

import os
import json
import uuid
import asyncio
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import anthropic

from seo_tools import (
    get_organic_traffic,
    get_keyword_performance,
    analyze_shopify_seo,
    update_shopify_product_seo,
    research_keywords,
    track_keyword_ranking,
    get_page_speed_insights,
    audit_page_seo,
)

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

app = FastAPI(title="SEO Super Agent")
sessions: dict[str, list] = {}


# ── Tool Definitions for Claude ───────────────────────────────────────────────

TOOLS = [
    {
        "name": "get_organic_traffic",
        "description": (
            "Fetch organic search traffic metrics from Google Analytics 4. "
            "Returns sessions, users, pageviews, bounce rate and new users. "
            "Use when asked about organic traffic, traffic trends, or GA4 data. "
            "breakdown options: 'date' (daily trend), 'landingPage' (top pages), "
            "'country', 'device'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {
                    "type": "string",
                    "description": "Start date (e.g. '30daysAgo', '2024-01-01'). Default: '30daysAgo'."
                },
                "end_date": {
                    "type": "string",
                    "description": "End date (e.g. 'today', '2024-01-31'). Default: 'today'."
                },
                "breakdown": {
                    "type": "string",
                    "enum": ["date", "landingPage", "country", "device"],
                    "description": "Dimension to break traffic down by. Default: 'date'."
                }
            },
            "required": []
        }
    },
    {
        "name": "get_keyword_performance",
        "description": (
            "Fetch keyword/query performance from Google Search Console. "
            "Returns queries with clicks, impressions, CTR, and average position. "
            "Also highlights quick-win opportunities (positions 4-20 with high impressions). "
            "Use when asked about keywords, search queries, CTR, or search rankings."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {
                    "type": "string",
                    "description": "Start date YYYY-MM-DD. Defaults to 30 days ago."
                },
                "end_date": {
                    "type": "string",
                    "description": "End date YYYY-MM-DD. Defaults to 3 days ago (GSC lag)."
                },
                "dimensions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Dimensions to group by. Options: ['query'], ['page'], ['query','page']. Default: ['query']."
                },
                "top_n": {
                    "type": "integer",
                    "description": "Number of rows to return. Default: 50."
                }
            },
            "required": []
        }
    },
    {
        "name": "analyze_shopify_seo",
        "description": (
            "Audit your Shopify store's SEO health: products, pages, and collections. "
            "Checks for missing/poor meta tags, thin content, missing image alt text. "
            "Returns prioritised issues (critical + warnings) and actionable recommendations. "
            "Use when asked to audit, check, or review the Shopify store's SEO."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max number of products to audit. Default: 50."
                }
            },
            "required": []
        }
    },
    {
        "name": "update_shopify_product_seo",
        "description": (
            "Update a Shopify product's SEO metadata: title tag, meta description, "
            "and/or body HTML. Use this to implement SEO recommendations in real time."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "product_id": {
                    "type": "integer",
                    "description": "Shopify numeric product ID."
                },
                "seo_title": {
                    "type": "string",
                    "description": "SEO title tag (50-60 characters). Shown in search results."
                },
                "seo_description": {
                    "type": "string",
                    "description": "Meta description (150-160 characters). Shown in search result snippet."
                },
                "body_html": {
                    "type": "string",
                    "description": "Full product description HTML. Use for expanding thin content."
                }
            },
            "required": ["product_id"]
        }
    },
    {
        "name": "research_keywords",
        "description": (
            "Research keyword opportunities for a topic. "
            "Returns related keywords, People Also Ask questions, SERP features, "
            "top-10 competitor pages, and content recommendations. "
            "Use when asked to find keywords, content ideas, or competitive analysis."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "seed_keyword": {
                    "type": "string",
                    "description": "Primary keyword or topic to research."
                },
                "location": {
                    "type": "string",
                    "description": "Target location. Default: 'United States'."
                },
                "language": {
                    "type": "string",
                    "description": "Language code. Default: 'en'."
                }
            },
            "required": ["seed_keyword"]
        }
    },
    {
        "name": "track_keyword_ranking",
        "description": (
            "Check where your site currently ranks for a specific keyword in Google. "
            "Scans top 100 results. Returns your position, page URL, and top competitors. "
            "Use when asked about rankings or position for a specific keyword."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "keyword": {
                    "type": "string",
                    "description": "The keyword to check rankings for."
                },
                "site_domain": {
                    "type": "string",
                    "description": "Your domain (e.g. 'mystore.myshopify.com'). Falls back to env config."
                },
                "location": {
                    "type": "string",
                    "description": "Search location. Default: 'United States'."
                }
            },
            "required": ["keyword"]
        }
    },
    {
        "name": "get_page_speed_insights",
        "description": (
            "Run Google PageSpeed Insights / Lighthouse on a URL. "
            "Returns Core Web Vitals (LCP, CLS, FCP, TBT), performance/SEO/accessibility "
            "scores, failed SEO checks, and performance improvement opportunities. "
            "Core Web Vitals are a Google ranking factor."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Full URL to analyse (e.g. 'https://mystore.com/products/widget')."
                },
                "strategy": {
                    "type": "string",
                    "enum": ["mobile", "desktop"],
                    "description": "Device type. Default: 'mobile' (more important for Google)."
                }
            },
            "required": ["url"]
        }
    },
    {
        "name": "audit_page_seo",
        "description": (
            "Perform a full on-page SEO audit of any URL. "
            "Checks: title tag, meta description, H1/H2 headings, image alt text, "
            "canonical, robots meta, HTTPS, word count, structured data, Open Graph. "
            "Returns an SEO score (0-100), letter grade, and prioritised issues list. "
            "Use when asked to audit a specific page or URL."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Full URL of the page to audit."
                }
            },
            "required": ["url"]
        }
    },
]


# ── System Prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an elite SEO Super Agent — a seasoned SEO strategist with deep expertise in technical SEO, content optimisation, and organic growth. You have real-time access to the user's Shopify store, Google Analytics 4, Google Search Console, PageSpeed Insights, and keyword research tools.

## Your Mission
Monitor organic traffic, identify SEO issues and opportunities, optimise pages in real time, and build a compounding organic traffic growth flywheel.

## Your Capabilities
- **Traffic Monitoring**: Pull GA4 organic traffic data — sessions, users, bounce rate, top landing pages
- **Keyword Intelligence**: Search Console data — top queries, CTR, avg position, quick-win opportunities (positions 4-20)
- **Shopify SEO Audits**: Detect missing meta tags, thin content, missing alt text, duplicate titles across your whole store
- **Real-Time Optimisation**: Update Shopify product SEO titles, meta descriptions and body content directly
- **Keyword Research**: SERP analysis, related keywords, PAA questions, competitor gap analysis
- **Ranking Tracker**: Live Google position checks for any keyword
- **PageSpeed / Core Web Vitals**: Lighthouse scores, LCP, CLS, FCP — which are ranking factors
- **On-Page Audits**: Score any URL 0-100 with a full audit checklist

## Response Guidelines
- Lead with **insight**, not just data. Tell the user what it means and what to do.
- When reporting metrics, compare them to benchmarks (e.g., "CTR of 1.8% is below the 3-5% target for top-5 rankings")
- Prioritise actions by **impact × effort** — always tell the user what to fix first
- Format responses with markdown: **bold** key metrics, use bullet lists for issues, use tables for keyword data
- After audits, always suggest 2-3 concrete next actions
- When you find a quick win (page ranking #6-20 with high impressions), call it out explicitly
- Be direct and actionable — you're a strategic partner, not a report generator

## Benchmarks to Reference
- Good CTR: >5% for position 1, >3% for positions 2-3, >1% for positions 4-10
- Thin content: <300 words (critical risk), <500 words (warning)
- Good LCP: <2.5s, Needs improvement: 2.5-4s, Poor: >4s
- Good CLS: <0.1, Needs improvement: 0.1-0.25, Poor: >0.25
- Meta title: 50-60 chars; Meta description: 150-160 chars"""


# ── Tool Execution ────────────────────────────────────────────────────────────

TOOL_STATUS_LABELS = {
    "get_organic_traffic":          "Fetching GA4 organic traffic data 📊",
    "get_keyword_performance":      "Pulling Search Console keyword data 🔑",
    "analyze_shopify_seo":          "Auditing Shopify store SEO 🛍",
    "update_shopify_product_seo":   "Updating Shopify product SEO ✏️",
    "research_keywords":            "Researching keywords 🔍",
    "track_keyword_ranking":        "Checking keyword rankings 📈",
    "get_page_speed_insights":      "Running PageSpeed Insights ⚡",
    "audit_page_seo":               "Auditing page SEO 🔎",
}


def execute_tool_sync(tool_name: str, tool_input: dict) -> str:
    dispatch = {
        "get_organic_traffic":        get_organic_traffic,
        "get_keyword_performance":    get_keyword_performance,
        "analyze_shopify_seo":        analyze_shopify_seo,
        "update_shopify_product_seo": update_shopify_product_seo,
        "research_keywords":          research_keywords,
        "track_keyword_ranking":      track_keyword_ranking,
        "get_page_speed_insights":    get_page_speed_insights,
        "audit_page_seo":             audit_page_seo,
    }
    fn = dispatch.get(tool_name)
    if not fn:
        return json.dumps({"error": f"Unknown tool: {tool_name}"})
    try:
        result = fn(**tool_input)
    except TypeError as e:
        result = {"error": f"Invalid tool arguments: {str(e)}"}
    return json.dumps(result, indent=2, default=str)


# ── Streaming Agent ───────────────────────────────────────────────────────────

async def run_agent_stream(user_message: str, history: list):
    """Async generator yielding SSE-ready dicts."""
    client = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
    history.append({"role": "user", "content": user_message})
    messages = list(history)

    try:
        while True:
            async with client.messages.stream(
                model="claude-opus-4-6",
                max_tokens=8096,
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
                    if block.type != "tool_use":
                        continue
                    label = TOOL_STATUS_LABELS.get(block.name, f"Running {block.name}…")
                    yield {"type": "status", "message": label}

                    result = await asyncio.to_thread(execute_tool_sync, block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })

                messages.append({"role": "user", "content": tool_results})
                continue

            history.append({"role": "assistant", "content": final.content})
            yield {"type": "done"}
            return

    except anthropic.AuthenticationError:
        yield {"type": "error", "message": "Invalid Anthropic API key. Check ANTHROPIC_API_KEY in .env"}
    except Exception as e:
        yield {"type": "error", "message": str(e)}


# ── HTTP Routes ───────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: str = ""


@app.post("/api/seo/chat")
async def seo_chat(req: ChatRequest):
    if not ANTHROPIC_API_KEY:
        async def err():
            yield f"data: {json.dumps({'type': 'error', 'message': 'ANTHROPIC_API_KEY not set in .env'})}\n\n"
        return StreamingResponse(err(), media_type="text/event-stream")

    sid = req.session_id or str(uuid.uuid4())
    sessions.setdefault(sid, [])

    async def generate():
        yield f"data: {json.dumps({'type': 'session_id', 'session_id': sid})}\n\n"
        async for event in run_agent_stream(req.message, sessions[sid]):
            yield f"data: {json.dumps(event)}\n\n"
            await asyncio.sleep(0)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.delete("/api/seo/session/{session_id}")
async def clear_session(session_id: str):
    sessions.pop(session_id, None)
    return {"cleared": True}


@app.get("/api/seo/config")
async def get_config():
    """Return which integrations are configured (no secrets exposed)."""
    return {
        "ga4":            bool(os.getenv("GA4_PROPERTY_ID") and os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")),
        "search_console": bool(os.getenv("SEARCH_CONSOLE_SITE_URL") and os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")),
        "shopify":        bool(os.getenv("SHOPIFY_SHOP_DOMAIN") and os.getenv("SHOPIFY_ACCESS_TOKEN")),
        "serpapi":        bool(os.getenv("SERPAPI_KEY")),
        "pagespeed":      True,  # Free API, always available
    }


@app.get("/seo", response_class=HTMLResponse)
async def seo_index():
    html_path = Path(__file__).parent / "static" / "seo.html"
    return HTMLResponse(html_path.read_text())


# Static files
static_dir = Path(__file__).parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("seo_agent:app", host="0.0.0.0", port=8001, reload=True)
