"""Judgment search through the Indian Kanoon API.

https://api.indiankanoon.org/documentation/

The API bills per page of results, so it is used only when someone asks for case
law, is signed in, and the daily budget (shared with eCourts lookups) allows it.
Results are cached. Only the search excerpt is used, and it is labelled as one.
"""
import html
import logging
import os
import re

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://api.indiankanoon.org"
# From the API documentation's billing example: 7 pages for Rs 3.50.
SEARCH_COST = 0.50
CACHE_SECONDS = 3 * 24 * 60 * 60
COURTS = "supremecourt,highcourts"


class CaseLawError(Exception):
    pass


def _plain(value):
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+([,.;:)])", r"\1", text)


def normalise(payload, limit):
    results = []
    docs = payload.get("docs") if isinstance(payload, dict) else None
    for doc in docs if isinstance(docs, list) else []:
        if not isinstance(doc, dict) or not str(doc.get("tid", "")).isdigit():
            continue
        results.append(
            {
                "id": str(doc["tid"]),
                "title": _plain(doc.get("title"))[:200] or "Untitled judgment",
                "court": _plain(doc.get("docsource"))[:100] or "Court not given",
                "date": _plain(doc.get("publishdate"))[:20] or None,
                "excerpt": _plain(doc.get("headline"))[:600],
                "url": f"https://indiankanoon.org/doc/{doc['tid']}/",
            }
        )
    return results[:limit]


class CaseLawClient:
    def __init__(self, token="", base_url=BASE_URL, timeout=12):
        self.token = (token or "").strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    @classmethod
    def from_env(cls):
        return cls(token=os.getenv("INDIAN_KANOON_TOKEN"), base_url=os.getenv("INDIAN_KANOON_BASE_URL") or BASE_URL)

    @property
    def configured(self):
        return bool(self.token)

    def search(self, phrase, budget, who, limit=4):
        """`budget` is the ECourtsClient whose cache and daily caps are shared.

        Raises BudgetExceeded when a cap is reached and CaseLawError otherwise.
        """
        query = re.sub(r"\s+", " ", re.sub(r"\b(doctypes|fromdate|todate|sortby|title|cite|author|bench)\s*:", " ", phrase)).strip()
        key = f"kanoon:{query.lower()}"
        cached = budget.store.cache_get(key)
        if cached is not None:
            return cached[:limit]

        budget.store.reserve(who, SEARCH_COST, budget.user_daily_limit, budget.global_daily_limit)
        try:
            response = requests.post(
                f"{self.base_url}/search/",
                params={"formInput": f"{query} doctypes: {COURTS}", "pagenum": 0},
                headers={"Authorization": f"Token {self.token}", "Accept": "application/json"},
                timeout=self.timeout,
            )
            if not response.ok:
                raise CaseLawError(f"status {response.status_code}")
            results = normalise(response.json(), 10)
        except (requests.RequestException, ValueError, CaseLawError) as exc:
            budget.store.refund(who, SEARCH_COST)
            logger.warning("Indian Kanoon search failed: %s", exc if isinstance(exc, CaseLawError) else type(exc).__name__)
            raise CaseLawError("search failed") from exc
        budget.store.cache_set(key, results, CACHE_SECONDS)
        return results[:limit]
