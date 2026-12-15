"""Shared competitor row refresh — single place for fetch + row mutation.

Both the manual per-listing check (``CompetitorService``) and the bulk
background refresh (``CompetitorSyncService``) apply the same rule: record
``last_checked_at``, map ``PriceFetchError`` to a row status, otherwise store
the fetched price/currency/stock. Keeping it here avoids the two services
drifting apart.
"""

import json
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import object_session

from app.integrations.competitor_prices import (
    STORE_BLOCK_SECONDS,
    STORE_BLOCKED_MESSAGE,
    PriceFetchError,
    fetch_competitor_price,
    store_is_blocked,
)
from app.models.competitor import CompetitorListing, CompetitorPriceObservation
from app.repositories.competitor import CompetitorRepository


def apply_competitor_check(
    row: CompetitorListing,
    now: datetime,
    *,
    use_cache: bool = True,
    client: httpx.Client | None = None,
) -> bool:
    """Refresh one row in place; True when the fetch succeeded.

    ``last_checked_at`` is only written when a request was actually attempted.
    A fetch blocked by the store's local cooldown sends nothing, so the row
    stays immediately eligible for a later check instead of being throttled
    by ``CompetitorService.check`` for one full interval.

    ``use_cache=False`` is the manual bulk refresh: it ignores the short-lived
    page cache so the user always sees a fresh price. ``client`` lets a store
    worker reuse one keep-alive connection pool for all of its links.
    """
    session = object_session(row)
    repo = CompetitorRepository(session) if session is not None else None
    now_aware = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    # The cooldown is shared through the database so a store parked by one
    # API worker is parked for every worker, not just the one that saw 403/429.
    cooldown = repo.store_cooldown(row.store) if repo is not None else None
    if cooldown is not None:
        if cooldown.tzinfo is None:
            cooldown = cooldown.replace(tzinfo=UTC)
        if cooldown > now_aware:
            row.status = "blocked"
            row.last_error = STORE_BLOCKED_MESSAGE
            return False
    was_blocked = store_is_blocked(row.store)
    try:
        # A DigiFresh URL prices one size per option. The size chosen in the
        # panel wins; without one, the catalog product name («12متری …»)
        # selects the matching option.
        size_hint: str | None = None
        if row.store == "digifresh":
            if row.size_label:
                size_hint = row.size_label
            elif row.product is not None:
                size_hint = row.product.name
        if size_hint is not None:
            result = fetch_competitor_price(
                row.store,
                row.url,
                size_hint=size_hint,
                use_cache=use_cache,
                client=client,
            )
        else:
            result = fetch_competitor_price(row.store, row.url, use_cache=use_cache, client=client)
    except PriceFetchError as exc:
        row.status = exc.status
        row.last_error = str(exc)[:500]
        if exc.status != "blocked":
            row.last_checked_at = now
        elif not was_blocked and repo is not None and store_is_blocked(row.store):
            # This call is the one that triggered the 403/429 park; persist it
            # so the other workers (and a later run) see the same window.
            repo.set_store_cooldown(row.store, now_aware + timedelta(seconds=STORE_BLOCK_SECONDS))
        return False
    row.last_checked_at = now
    observed_at = result.observed_at or now
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=UTC)
    row.fetched_price = result.amount
    row.fetched_currency = result.currency
    row.fetched_in_stock = result.in_stock
    row.last_success_at = observed_at
    row.status = "success"
    row.last_error = None
    if result.sizes:
        # Remember the page's options so the panel can offer a size selector.
        row.size_options = json.dumps(
            [
                {
                    "label": item.label,
                    "price": float(item.amount),
                    "selected": item.selected,
                }
                for item in result.sizes
            ]
        )
        if row.size_label is None:
            # Persist which option the product name (or the page default)
            # actually priced, so the selector shows the effective size.
            chosen = next((item for item in result.sizes if item.amount == result.amount), None)
            if chosen is not None:
                row.size_label = chosen.label
    if result.amount is not None and result.currency is not None:
        # One observation per UTC day: repeated checks update today's snapshot
        # instead of flooding the table, while yesterday's row stays available
        # as the daily-change baseline. Only today's row is read, never the
        # whole (month/year-long) history.
        existing = _today_observation(row, observed_at) if session is not None else None
        if existing is not None:
            existing.price = result.amount
            existing.currency = result.currency
            existing.in_stock = result.in_stock
            existing.observed_at = observed_at
        else:
            observation = CompetitorPriceObservation(
                price=result.amount,
                currency=result.currency,
                in_stock=result.in_stock,
                observed_at=observed_at,
            )
            if session is not None:
                # Add with the FK instead of appending to the collection: the
                # lazy collection would load every past observation.
                observation.listing_id = row.id
                session.add(observation)
            else:
                row.price_observations.append(observation)
    return True


def _today_observation(
    row: CompetitorListing, observed_at: datetime
) -> CompetitorPriceObservation | None:
    """The listing's observation for ``observed_at``'s UTC day, if any."""
    session = object_session(row)
    if session is None:  # pragma: no cover — callers guard for it
        return None
    day_start = observed_at.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    return session.scalars(
        select(CompetitorPriceObservation)
        .where(
            CompetitorPriceObservation.listing_id == row.id,
            CompetitorPriceObservation.observed_at >= day_start,
            CompetitorPriceObservation.observed_at < day_end,
        )
        .order_by(
            CompetitorPriceObservation.observed_at.desc(),
            CompetitorPriceObservation.id.desc(),
        )
        .limit(1)
    ).first()
