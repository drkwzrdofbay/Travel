#!/usr/bin/env python3
"""
SEO Super Agent — Tool Implementations
Integrations: Google Analytics 4, Google Search Console,
              Shopify Admin API, PageSpeed Insights, SerpAPI
"""

import os
import re
import json
import requests
from datetime import datetime, timedelta
from urllib.parse import urlparse
from dotenv import load_dotenv

load_dotenv()

# ── Config ────────────────────────────────────────────────────────────────────

SERPAPI_KEY             = os.getenv("SERPAPI_KEY", "")
GA4_PROPERTY_ID         = os.getenv("GA4_PROPERTY_ID", "")
GOOGLE_SERVICE_ACCOUNT_JSON = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "")
SEARCH_CONSOLE_SITE_URL = os.getenv("SEARCH_CONSOLE_SITE_URL", "")
SHOPIFY_SHOP_DOMAIN     = os.getenv("SHOPIFY_SHOP_DOMAIN", "")
SHOPIFY_ACCESS_TOKEN    = os.getenv("SHOPIFY_ACCESS_TOKEN", "")
PAGESPEED_API_KEY       = os.getenv("GOOGLE_PAGESPEED_API_KEY", "")


# ── Google Auth ───────────────────────────────────────────────────────────────

def _google_creds(scopes: list):
    """Load Google service-account credentials from env JSON."""
    if not GOOGLE_SERVICE_ACCOUNT_JSON:
        raise ValueError(
            "GOOGLE_SERVICE_ACCOUNT_JSON not set. "
            "Add your service account key JSON (as a single-line string) to .env"
        )
    try:
        from google.oauth2.service_account import Credentials
        info = json.loads(GOOGLE_SERVICE_ACCOUNT_JSON)
        return Credentials.from_service_account_info(info, scopes=scopes)
    except ImportError:
        raise ImportError(
            "Run: pip install google-auth google-api-python-client google-analytics-data"
        )
    except json.JSONDecodeError:
        raise ValueError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON.")


# ── Google Analytics 4 ────────────────────────────────────────────────────────

def get_organic_traffic(
    start_date: str = "30daysAgo",
    end_date: str = "today",
    breakdown: str = "date",
) -> dict:
    """
    Fetch organic search traffic from GA4.
    breakdown: 'date' | 'landingPage' | 'country' | 'device'
    """
    if not GA4_PROPERTY_ID:
        return {"error": "GA4_PROPERTY_ID not set in .env"}
    try:
        from google.analytics.data_v1beta import BetaAnalyticsDataClient
        from google.analytics.data_v1beta.types import (
            RunReportRequest, DateRange, Dimension, Metric,
            FilterExpression, Filter,
        )

        creds = _google_creds(["https://www.googleapis.com/auth/analytics.readonly"])
        client = BetaAnalyticsDataClient(credentials=creds)

        dim_map = {
            "date": "date",
            "landingPage": "landingPage",
            "country": "country",
            "device": "deviceCategory",
        }
        primary_dim = dim_map.get(breakdown, "date")

        request = RunReportRequest(
            property=f"properties/{GA4_PROPERTY_ID}",
            dimensions=[Dimension(name=primary_dim)],
            metrics=[
                Metric(name="sessions"),
                Metric(name="totalUsers"),
                Metric(name="screenPageViews"),
                Metric(name="bounceRate"),
                Metric(name="averageSessionDuration"),
                Metric(name="newUsers"),
            ],
            date_ranges=[DateRange(start_date=start_date, end_date=end_date)],
            dimension_filter=FilterExpression(
                filter=Filter(
                    field_name="sessionDefaultChannelGrouping",
                    string_filter=Filter.StringFilter(
                        match_type=Filter.StringFilter.MatchType.EXACT,
                        value="Organic Search",
                    ),
                )
            ),
            limit=50,
        )

        response = client.run_report(request)

        rows, total_sessions, total_users, total_pv = [], 0, 0, 0
        for row in response.rows:
            dims    = {response.dimension_headers[i].name: row.dimension_values[i].value
                       for i in range(len(response.dimension_headers))}
            metrics = {response.metric_headers[i].name: row.metric_values[i].value
                       for i in range(len(response.metric_headers))}
            s = int(metrics.get("sessions", 0))
            u = int(metrics.get("totalUsers", 0))
            p = int(metrics.get("screenPageViews", 0))
            total_sessions += s; total_users += u; total_pv += p
            rows.append({
                "dimension": dims.get(primary_dim, ""),
                "sessions": s,
                "users": u,
                "pageviews": p,
                "bounce_rate": f"{float(metrics.get('bounceRate', 0)) * 100:.1f}%",
                "avg_session_duration_sec": round(float(metrics.get("averageSessionDuration", 0)), 1),
                "new_users": int(metrics.get("newUsers", 0)),
            })

        return {
            "status": "success",
            "period": {"start": start_date, "end": end_date},
            "breakdown": breakdown,
            "totals": {
                "organic_sessions": total_sessions,
                "organic_users": total_users,
                "organic_pageviews": total_pv,
            },
            "data": rows,
        }

    except (ImportError, ValueError) as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"GA4 error: {str(e)}"}


# ── Google Search Console ─────────────────────────────────────────────────────

def get_keyword_performance(
    start_date: str = None,
    end_date: str = None,
    dimensions: list = None,
    top_n: int = 50,
) -> dict:
    """
    Fetch keyword performance from Google Search Console.
    Returns queries with clicks, impressions, CTR, avg position,
    and highlights quick-win opportunities (positions 4–20).
    """
    if not SEARCH_CONSOLE_SITE_URL:
        return {"error": "SEARCH_CONSOLE_SITE_URL not set in .env"}

    # Search Console data lags ~3 days
    if not end_date:
        end_date   = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")
    if not start_date:
        start_date = (datetime.now() - timedelta(days=33)).strftime("%Y-%m-%d")

    try:
        from googleapiclient.discovery import build

        creds   = _google_creds(["https://www.googleapis.com/auth/webmasters.readonly"])
        service = build("searchconsole", "v1", credentials=creds)

        dims = dimensions or ["query"]
        body = {
            "startDate":  start_date,
            "endDate":    end_date,
            "dimensions": dims,
            "rowLimit":   min(top_n, 500),
        }
        response = (
            service.searchanalytics()
            .query(siteUrl=SEARCH_CONSOLE_SITE_URL, body=body)
            .execute()
        )

        rows, total_clicks, total_impressions = [], 0, 0
        for row in response.get("rows", []):
            c = int(row.get("clicks", 0))
            imp = int(row.get("impressions", 0))
            ctr = float(row.get("ctr", 0))
            pos = float(row.get("position", 0))
            total_clicks += c
            total_impressions += imp
            keys = row.get("keys", [])
            rows.append({
                "keys": {dims[i]: keys[i] for i in range(min(len(dims), len(keys)))},
                "clicks": c,
                "impressions": imp,
                "ctr": f"{ctr * 100:.2f}%",
                "avg_position": round(pos, 1),
            })

        rows.sort(key=lambda x: x["clicks"], reverse=True)

        opportunities = [
            r for r in rows
            if 3 < r["avg_position"] <= 20 and r["impressions"] > 50
        ][:10]

        avg_ctr = f"{total_clicks / total_impressions * 100:.2f}%" if total_impressions else "0%"

        return {
            "status": "success",
            "period": {"start": start_date, "end": end_date},
            "site": SEARCH_CONSOLE_SITE_URL,
            "totals": {
                "total_clicks": total_clicks,
                "total_impressions": total_impressions,
                "avg_ctr": avg_ctr,
            },
            "top_keywords": rows[:top_n],
            "quick_win_opportunities": opportunities,
        }

    except (ImportError, ValueError) as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Search Console error: {str(e)}"}


# ── Shopify ───────────────────────────────────────────────────────────────────

def _shopify(method: str, endpoint: str, data: dict = None) -> dict:
    if not SHOPIFY_SHOP_DOMAIN or not SHOPIFY_ACCESS_TOKEN:
        raise ValueError("SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN must be set in .env")
    url = f"https://{SHOPIFY_SHOP_DOMAIN}/admin/api/2024-01/{endpoint}"
    headers = {
        "X-Shopify-Access-Token": SHOPIFY_ACCESS_TOKEN,
        "Content-Type": "application/json",
    }
    resp = requests.request(method, url, headers=headers, json=data, timeout=15)
    resp.raise_for_status()
    return resp.json()


def analyze_shopify_seo(limit: int = 50) -> dict:
    """
    Audit the Shopify store: products, pages, and collections for
    missing/poor meta tags, thin content, and missing image alt text.
    Returns prioritized issues and recommendations.
    """
    try:
        issues = []
        stats = {"products": 0, "pages": 0, "critical": 0, "warnings": 0}
        products_out, pages_out = [], []

        # ── Products ──────────────────────────────────────────────────────────
        data = _shopify("GET", f"products.json?limit={limit}&fields=id,title,handle,body_html,images")
        for product in data.get("products", []):
            pid    = product["id"]
            title  = product.get("title", "")
            body   = product.get("body_html", "") or ""
            handle = product.get("handle", "")
            images = product.get("images", [])
            text   = re.sub(r"<[^>]+>", " ", body).strip()
            p_issues = []

            if len(title) < 20:
                p_issues.append({"type": "critical", "msg": f"Title too short ({len(title)} chars). Target 50-60."})
            elif len(title) > 70:
                p_issues.append({"type": "warning", "msg": f"Title too long ({len(title)} chars). Trim to ≤60."})

            if len(text) < 150:
                p_issues.append({"type": "critical", "msg": f"Thin description ({len(text)} chars). Write 300+ words."})

            missing_alt = [img for img in images if not img.get("alt")]
            if missing_alt:
                p_issues.append({"type": "warning", "msg": f"{len(missing_alt)} image(s) missing alt text."})

            for pi in p_issues:
                issues.append({**pi, "resource": "product", "id": pid, "title": title})
                stats["critical" if pi["type"] == "critical" else "warnings"] += 1

            products_out.append({
                "id": pid, "title": title, "handle": handle,
                "url": f"https://{SHOPIFY_SHOP_DOMAIN}/products/{handle}",
                "issues": p_issues, "images": len(images), "missing_alt": len(missing_alt),
            })
            stats["products"] += 1

        # ── Pages ─────────────────────────────────────────────────────────────
        pdata = _shopify("GET", "pages.json?limit=50&fields=id,title,handle,body_html")
        for page in pdata.get("pages", []):
            pid    = page["id"]
            title  = page.get("title", "")
            body   = page.get("body_html", "") or ""
            handle = page.get("handle", "")
            text   = re.sub(r"<[^>]+>", " ", body).strip()
            p_issues = []

            if len(title) < 20:
                p_issues.append({"type": "critical", "msg": f"Title too short ({len(title)} chars)."})
            elif len(title) > 70:
                p_issues.append({"type": "warning", "msg": f"Title too long ({len(title)} chars)."})
            if len(text) < 200:
                p_issues.append({"type": "warning", "msg": f"Thin page content ({len(text)} chars)."})

            for pi in p_issues:
                issues.append({**pi, "resource": "page", "id": pid, "title": title})
                stats["critical" if pi["type"] == "critical" else "warnings"] += 1

            pages_out.append({
                "id": pid, "title": title, "handle": handle,
                "url": f"https://{SHOPIFY_SHOP_DOMAIN}/pages/{handle}",
                "issues": p_issues,
            })
            stats["pages"] += 1

        issues.sort(key=lambda x: 0 if x["type"] == "critical" else 1)

        recs = []
        msgs = [i["msg"] for i in issues]
        if any("Thin" in m for m in msgs):
            recs.append("Expand product descriptions to 300+ words with target keywords included naturally.")
        if any("alt" in m for m in msgs):
            recs.append("Add descriptive alt text to all product images; include primary keyword where natural.")
        if any("Title too short" in m for m in msgs):
            recs.append("Expand titles to include key differentiators: material, use case, or brand.")
        if any("Title too long" in m for m in msgs):
            recs.append("Trim titles to ≤60 characters to prevent SERP truncation.")
        recs += [
            "Add JSON-LD Product schema markup for rich-result eligibility.",
            "Set unique meta descriptions (150-160 chars) on every product and collection page.",
            "Enable canonical tags on paginated collection pages to consolidate link equity.",
        ]

        return {
            "status": "success",
            "shop": SHOPIFY_SHOP_DOMAIN,
            "stats": stats,
            "top_issues": issues[:20],
            "products": products_out,
            "pages": pages_out,
            "recommendations": recs,
        }

    except ValueError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Shopify API error: {str(e)}"}


def update_shopify_product_seo(
    product_id: int,
    seo_title: str = None,
    seo_description: str = None,
    body_html: str = None,
) -> dict:
    """
    Update a Shopify product's SEO title, meta description, and/or body.
    seo_title maps to the 'global.title_tag' metafield.
    seo_description maps to the 'global.description_tag' metafield.
    """
    try:
        updated = []

        if body_html:
            _shopify("PUT", f"products/{product_id}.json",
                     {"product": {"id": product_id, "body_html": body_html}})
            updated.append("body_html")

        for key, value in [("title_tag", seo_title), ("description_tag", seo_description)]:
            if not value:
                continue
            _shopify("POST", f"products/{product_id}/metafields.json", {
                "metafield": {
                    "namespace": "global",
                    "key": key,
                    "value": value,
                    "type": "single_line_text_field",
                }
            })
            updated.append(f"metafield:{key}")

        return {
            "status": "success",
            "product_id": product_id,
            "updated_fields": updated,
            "message": f"Product {product_id} SEO fields updated successfully.",
        }

    except ValueError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Failed to update product SEO: {str(e)}"}


# ── PageSpeed Insights ────────────────────────────────────────────────────────

def get_page_speed_insights(url: str, strategy: str = "mobile") -> dict:
    """
    Run Google PageSpeed Insights / Lighthouse on a URL.
    strategy: 'mobile' | 'desktop'
    Returns Core Web Vitals, category scores, and failed SEO checks.
    """
    params = {
        "url": url,
        "strategy": strategy,
        "category": ["performance", "seo", "accessibility", "best-practices"],
    }
    if PAGESPEED_API_KEY:
        params["key"] = PAGESPEED_API_KEY

    try:
        resp = requests.get(
            "https://www.googleapis.com/pagespeedonline/v5/runPagespeed",
            params=params, timeout=45,
        )
        resp.raise_for_status()
        data = resp.json()

        cats   = data.get("lighthouseResult", {}).get("categories", {})
        audits = data.get("lighthouseResult", {}).get("audits", {})

        def score(cat): return round(cats[cat]["score"] * 100) if cats.get(cat, {}).get("score") is not None else "N/A"

        cwv = {
            "lcp":          audits.get("largest-contentful-paint",  {}).get("displayValue", "N/A"),
            "cls":          audits.get("cumulative-layout-shift",    {}).get("displayValue", "N/A"),
            "fcp":          audits.get("first-contentful-paint",     {}).get("displayValue", "N/A"),
            "tti":          audits.get("interactive",                {}).get("displayValue", "N/A"),
            "speed_index":  audits.get("speed-index",               {}).get("displayValue", "N/A"),
            "tbt":          audits.get("total-blocking-time",        {}).get("displayValue", "N/A"),
        }

        seo_audit_ids = {
            "meta-description", "document-title", "link-text", "crawlable-anchors",
            "is-crawlable", "robots-txt", "image-alt", "hreflang", "canonical",
            "font-size", "tap-targets", "structured-data",
        }
        failed_seo = [
            {"id": k, "title": v.get("title"), "score": v.get("score")}
            for k, v in audits.items()
            if k in seo_audit_ids and v.get("score", 1) < 1
        ]

        opportunities = [
            {"id": k, "title": v.get("title"), "savings": v.get("displayValue")}
            for k, v in audits.items()
            if v.get("details", {}).get("type") == "opportunity" and v.get("score", 1) < 0.9
        ][:8]

        return {
            "status": "success",
            "url": url,
            "strategy": strategy,
            "scores": {
                "performance":    score("performance"),
                "seo":            score("seo"),
                "accessibility":  score("accessibility"),
                "best_practices": score("best-practices"),
            },
            "core_web_vitals": cwv,
            "failed_seo_checks": failed_seo,
            "performance_opportunities": opportunities,
        }

    except requests.exceptions.RequestException as e:
        return {"error": f"PageSpeed API error: {str(e)}"}
    except Exception as e:
        return {"error": f"PageSpeed analysis error: {str(e)}"}


# ── On-Page SEO Audit ─────────────────────────────────────────────────────────

def audit_page_seo(url: str) -> dict:
    """
    Crawl a URL and perform a full on-page SEO audit:
    title, meta description, headings, images, links,
    canonical, robots, structured data, HTTPS, word count.
    Returns an SEO score (0-100) and graded issues list.
    """
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; SEOSuperAgent/1.0)"}
        resp = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        final_url = resp.url
        if resp.status_code != 200:
            return {"error": f"Page returned HTTP {resp.status_code}", "url": url}
        html = resp.text

        def extract(pat, flags=re.IGNORECASE | re.DOTALL):
            m = re.search(pat, html, flags)
            return m.group(1).strip() if m else None

        def extract_all(pat, flags=re.IGNORECASE | re.DOTALL):
            return re.findall(pat, html, flags)

        title      = extract(r"<title[^>]*>(.*?)</title>")
        meta_desc  = (extract(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']')
                      or extract(r'<meta[^>]+content=["\'](.*?)["\'][^>]+name=["\']description["\']'))
        canonical  = extract(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\'](.*?)["\']')
        robots     = extract(r'<meta[^>]+name=["\']robots["\'][^>]+content=["\'](.*?)["\']')
        og_title   = extract(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\'](.*?)["\']')
        og_desc    = extract(r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\'](.*?)["\']')
        og_image   = extract(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](.*?)["\']')

        h1s        = [re.sub(r"<[^>]+>", "", t).strip() for t in extract_all(r"<h1[^>]*>(.*?)</h1>")]
        h2s        = [re.sub(r"<[^>]+>", "", t).strip() for t in extract_all(r"<h2[^>]*>(.*?)</h2>")]
        h3s        = extract_all(r"<h3[^>]*>(.*?)</h3>")

        img_tags       = extract_all(r"<img[^>]+>")
        imgs_no_alt    = [t for t in img_tags if "alt=" not in t.lower()]
        imgs_empty_alt = [t for t in img_tags if re.search(r'alt=["\']["\']', t, re.IGNORECASE)]

        all_links   = extract_all(r'<a[^>]+href=["\'](.*?)["\']')
        base_domain = urlparse(url).netloc
        internal_links = [l for l in all_links if base_domain in l or l.startswith("/")]
        external_links = [l for l in all_links if l.startswith("http") and base_domain not in l]

        word_count  = len(re.sub(r"<[^>]+>", " ", html).split())
        has_schema  = bool(re.search(r"application/ld\+json", html, re.IGNORECASE))
        is_https    = final_url.startswith("https://")

        issues, score = [], 100

        def flag(severity, check, msg, penalty):
            nonlocal score
            issues.append({"severity": severity, "check": check, "message": msg})
            score -= penalty

        t_len = len(title) if title else 0
        if not title:                    flag("critical", "Title tag",        "Missing <title> tag",                                   20)
        elif t_len < 30:                 flag("warning",  "Title tag",        f"Too short ({t_len} chars). Target 50-60.",               5)
        elif t_len > 70:                 flag("warning",  "Title tag",        f"Too long ({t_len} chars). Will truncate in SERPs.",       5)

        d_len = len(meta_desc) if meta_desc else 0
        if not meta_desc:                flag("critical", "Meta description", "Missing meta description",                               15)
        elif d_len < 70:                 flag("warning",  "Meta description", f"Too short ({d_len} chars). Target 150-160.",              5)
        elif d_len > 165:                flag("warning",  "Meta description", f"Too long ({d_len} chars). Will be clipped.",              5)

        if not h1s:                      flag("critical", "H1 heading",       "No H1 heading found",                                   15)
        elif len(h1s) > 1:               flag("warning",  "H1 heading",       f"Multiple H1 tags ({len(h1s)}). Use exactly one.",        5)

        if imgs_no_alt:                  flag("warning",  "Image alt text",   f"{len(imgs_no_alt)} image(s) missing alt attribute",     5)
        if not canonical:                flag("warning",  "Canonical tag",    "No canonical URL tag found",                              5)
        if not is_https:                 flag("critical", "HTTPS",            "Page is not served over HTTPS",                         20)
        if word_count < 300:             flag("warning",  "Content length",   f"Thin content ({word_count} words). Target 500+.",       10)
        if not has_schema:               flag("info",     "Structured data",  "No JSON-LD schema found. Add for rich-result eligibility.", 3)
        if not og_image:                 flag("info",     "Open Graph",       "No og:image. Social shares won't show a preview image.",   2)
        if robots and re.search(r"noindex|nofollow", robots, re.IGNORECASE):
            flag("critical", "Robots meta", f"Restrictive robots directive: {robots}", 30)

        score = max(0, score)
        grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D" if score >= 40 else "F"

        return {
            "status": "success",
            "url": final_url,
            "seo_score": score,
            "grade": grade,
            "http_status": resp.status_code,
            "meta": {
                "title": title, "title_length": t_len,
                "meta_description": meta_desc, "meta_description_length": d_len,
                "canonical": canonical, "robots": robots,
            },
            "open_graph": {"og_title": og_title, "og_description": og_desc, "og_image": og_image},
            "headings": {
                "h1": h1s, "h2_count": len(h2s), "h2_samples": h2s[:5], "h3_count": len(h3s),
            },
            "content": {"word_count": word_count, "has_structured_data": has_schema, "is_https": is_https},
            "images": {"total": len(img_tags), "missing_alt": len(imgs_no_alt), "empty_alt": len(imgs_empty_alt)},
            "links": {"internal": len(internal_links), "external": len(external_links)},
            "issues": issues,
            "issues_summary": {
                "critical": sum(1 for i in issues if i["severity"] == "critical"),
                "warnings": sum(1 for i in issues if i["severity"] == "warning"),
                "info":     sum(1 for i in issues if i["severity"] == "info"),
            },
        }

    except requests.exceptions.RequestException as e:
        return {"error": f"Failed to fetch page: {str(e)}"}
    except Exception as e:
        return {"error": f"Audit error: {str(e)}"}


# ── Keyword Research via SerpAPI ──────────────────────────────────────────────

def research_keywords(
    seed_keyword: str,
    location: str = "United States",
    language: str = "en",
) -> dict:
    """
    Research keyword opportunities: related searches, People Also Ask,
    SERP features, and top-10 organic results for a seed keyword.
    """
    if not SERPAPI_KEY:
        return {"error": "SERPAPI_KEY not configured"}
    try:
        params = {
            "engine": "google",
            "q": seed_keyword,
            "location": location,
            "hl": language,
            "gl": "us",
            "num": 10,
            "api_key": SERPAPI_KEY,
        }
        resp = requests.get("https://serpapi.com/search.json", params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        related = [r.get("query", "") for r in data.get("related_searches", [])]
        paa     = [q.get("question", "") for q in data.get("related_questions", [])]

        organic = [
            {
                "position": r.get("position"),
                "title":    r.get("title"),
                "url":      r.get("link"),
                "snippet":  r.get("snippet"),
                "domain":   urlparse(r.get("link", "")).netloc,
            }
            for r in data.get("organic_results", [])[:10]
        ]

        features = []
        if data.get("answer_box"):           features.append("Featured Snippet / Answer Box")
        if data.get("knowledge_graph"):      features.append("Knowledge Graph")
        if data.get("related_questions"):    features.append(f"People Also Ask ({len(paa)} questions)")
        if data.get("shopping_results"):     features.append("Shopping Results")
        if data.get("local_results"):        features.append("Local Pack")
        if data.get("inline_videos"):        features.append("Video Carousel")
        if data.get("top_stories"):          features.append("Top Stories")

        content_recs = []
        if paa:
            content_recs.append(f"Answer these PAA questions in your content: {' | '.join(paa[:3])}")
        if "Featured Snippet" in str(features):
            content_recs.append("Structure a direct answer (40-60 words) at the top of your page to capture the Featured Snippet.")
        if related:
            content_recs.append(f"Cover related topics for topical authority: {', '.join(related[:4])}")
        if "Shopping Results" in features:
            content_recs.append("Ensure your Shopify products have complete titles, prices, and images — Google surfaces Shopping results for this query.")

        return {
            "status": "success",
            "keyword": seed_keyword,
            "location": location,
            "serp_features": features,
            "top_organic_results": organic,
            "related_keywords": related,
            "people_also_ask": paa,
            "content_recommendations": content_recs,
            "total_results_estimate": data.get("search_information", {}).get("total_results"),
        }

    except requests.exceptions.RequestException as e:
        return {"error": f"SerpAPI error: {str(e)}"}
    except Exception as e:
        return {"error": f"Keyword research error: {str(e)}"}


def track_keyword_ranking(
    keyword: str,
    site_domain: str = None,
    location: str = "United States",
) -> dict:
    """
    Check where your site ranks for a keyword.
    Checks top-100 Google results and returns your position plus top competitors.
    """
    domain = site_domain or SHOPIFY_SHOP_DOMAIN or SEARCH_CONSOLE_SITE_URL
    if not domain:
        return {"error": "Provide site_domain or set SHOPIFY_SHOP_DOMAIN in .env"}

    parsed       = urlparse(domain if "://" in domain else f"https://{domain}")
    clean_domain = parsed.netloc or parsed.path

    if not SERPAPI_KEY:
        return {"error": "SERPAPI_KEY not configured"}
    try:
        resp = requests.get(
            "https://serpapi.com/search.json",
            params={"engine": "google", "q": keyword, "location": location,
                    "num": 100, "api_key": SERPAPI_KEY},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        organic = data.get("organic_results", [])

        ranking = next(
            ({"position": r["position"], "url": r.get("link"), "title": r.get("title"),
              "snippet": r.get("snippet")}
             for r in organic if clean_domain in r.get("link", "")),
            {"position": "Not in top 100", "url": None},
        )

        competitors = [
            {"position": r["position"], "domain": urlparse(r.get("link", "")).netloc,
             "title": r.get("title"), "url": r.get("link")}
            for r in organic[:5] if clean_domain not in r.get("link", "")
        ][:3]

        return {
            "status": "success",
            "keyword": keyword,
            "your_site": clean_domain,
            "your_ranking": ranking,
            "top_competitors": competitors,
            "timestamp": datetime.now().isoformat(),
        }

    except Exception as e:
        return {"error": f"Ranking check error: {str(e)}"}
