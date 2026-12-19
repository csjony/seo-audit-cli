"""Search Console performance data, and before/after comparisons (e.g. around a migration)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]


class SearchAnalytics(Protocol):
    def query(self, site_url: str, body: dict[str, Any]) -> dict[str, Any]: ...


class GoogleSearchAnalytics:
    """The real API, authenticated with a service account added as a user on the property."""

    def __init__(self, credentials_file: str) -> None:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds = service_account.Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
            credentials_file, scopes=SCOPES
        )
        self._service = build("searchconsole", "v1", credentials=creds, cache_discovery=False)

    def query(self, site_url: str, body: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = self._service.searchanalytics().query(siteUrl=site_url, body=body).execute()
        return result


@dataclass(frozen=True)
class Row:
    key: str
    clicks: float
    impressions: float
    ctr: float
    position: float


def fetch(api: SearchAnalytics, site: str, start: date, end: date, dimension: str = "page") -> list[Row]:
    """All rows for the period, paging through the API's 25,000-row limit."""
    return list(_pages(api, site, start, end, dimension))


def _pages(api: SearchAnalytics, site: str, start: date, end: date, dimension: str) -> Iterator[Row]:
    start_row = 0
    while True:
        body = {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": [dimension],
            "rowLimit": 25_000,
            "startRow": start_row,
            "dataState": "final",
        }
        rows = api.query(site, body).get("rows", [])
        for r in rows:
            yield Row(r["keys"][0], r["clicks"], r["impressions"], r["ctr"], r["position"])
        if len(rows) < 25_000:
            return
        start_row += len(rows)


@dataclass(frozen=True)
class Change:
    key: str
    clicks_before: float
    clicks_after: float
    position_before: float | None
    position_after: float | None

    @property
    def click_change(self) -> float:
        return self.clicks_after - self.clicks_before


def compare(before: list[Row], after: list[Row], min_clicks: float = 10) -> list[Change]:
    """Pages or queries whose clicks moved most between two periods, biggest losses first."""
    b = {r.key: r for r in before}
    a = {r.key: r for r in after}
    changes = []
    for key in b.keys() | a.keys():
        rb, ra = b.get(key), a.get(key)
        cb, ca = (rb.clicks if rb else 0.0), (ra.clicks if ra else 0.0)
        if max(cb, ca) < min_clicks:
            continue
        changes.append(Change(key, cb, ca, rb.position if rb else None, ra.position if ra else None))
    return sorted(changes, key=lambda c: c.click_change)
