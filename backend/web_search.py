"""
JARVIS Web Search Service
Retrieves real, verifiable web information and clickable citations using
Wikipedia REST API and DuckDuckGo Instant Answer API. Never fabricates results.
"""

import json
import re
import urllib.parse
import urllib.request
from typing import List, Dict, Any

USER_AGENT = "JARVIS-AI-Platform/2.0 (https://github.com/71382502145sanjaykumar-24/JARVIS)"


def search_web_sources(query: str, max_results: int = 4) -> Dict[str, Any]:
    """
    Searches live public knowledge APIs and returns structured results with clickable URLs.
    Returns {success, results: [{title, snippet, url}], message}.
    """
    clean_q = (query or "").strip()
    if not clean_q:
        return {"success": False, "results": [], "message": "Empty search query."}

    results: List[Dict[str, str]] = []

    # 1. Wikipedia OpenSearch + Summary API
    try:
        q_enc = urllib.parse.quote(clean_q)
        wiki_search_url = (
            f"https://en.wikipedia.org/w/api.php?action=opensearch&search={q_enc}"
            f"&limit={max_results}&namespace=0&format=json"
        )
        req = urllib.request.Request(wiki_search_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8"))
                titles = payload[1] if len(payload) > 1 else []
                descs = payload[2] if len(payload) > 2 else []
                urls = payload[3] if len(payload) > 3 else []
                for title, desc, url in zip(titles, descs, urls):
                    if url:
                        results.append({
                            "title": title,
                            "snippet": desc or f"Wikipedia article on {title}",
                            "url": url,
                        })
    except Exception:
        pass

    # 2. DuckDuckGo Instant Answer API fallback / supplement
    if len(results) < max_results:
        try:
            q_enc = urllib.parse.quote_plus(clean_q)
            ddg_url = f"https://api.duckduckgo.com/?q={q_enc}&format=json&no_html=1&skip_disambig=1"
            req = urllib.request.Request(ddg_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("AbstractText") and data.get("AbstractURL"):
                        results.append({
                            "title": data.get("Heading") or clean_q,
                            "snippet": data["AbstractText"],
                            "url": data["AbstractURL"],
                        })
                    for topic in data.get("RelatedTopics", [])[:3]:
                        if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                            results.append({
                                "title": topic["Text"].split(" - ")[0][:80],
                                "snippet": topic["Text"],
                                "url": topic["FirstURL"],
                            })
        except Exception:
            pass

    if not results:
        return {
            "success": False,
            "results": [],
            "message": "Web search returned no live results or search service is currently unavailable.",
        }

    return {
        "success": True,
        "results": results[:max_results],
        "message": f"Retrieved {len(results[:max_results])} live web sources.",
    }
