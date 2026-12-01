"""Observatory API that reports each aggregate's event stream and the outbox status."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


def collect_aggregate_stream_metadata(
    domains: list[Domain],
) -> list[dict[str, Any]]:
    """Return stream metadata for every aggregate registered in *domains*.

    Each dict also carries its ``Domain`` under ``_domain``.
    ``_serialize_aggregate`` strips that key. ``instance_count`` and ``head_position``
    start as ``None``.
    """
    aggregates: list[dict[str, Any]] = []

    for domain in domains:
        registry_dict = getattr(domain.registry, "aggregates", {})
        for record in registry_dict.values():
            agg_cls = record.cls
            meta = getattr(agg_cls, "meta_", None)

            stream_category = getattr(meta, "stream_category", None) if meta else None
            is_event_sourced = (
                getattr(meta, "is_event_sourced", False) if meta else False
            )

            aggregates.append(
                {
                    "name": record.name,
                    "qualname": record.qualname,
                    "domain": domain.name,
                    "stream_category": stream_category,
                    "is_event_sourced": is_event_sourced,
                    "instance_count": None,
                    "head_position": None,
                    "_domain": domain,
                }
            )

    return aggregates


def enrich_with_event_store_stats(
    aggregates: list[dict[str, Any]],
) -> None:
    """Set ``instance_count`` and ``head_position`` on each aggregate dict from the event store, in place.

    A failed event store read leaves its value ``None``.
    """
    for agg in aggregates:
        stream_category = agg.get("stream_category")
        if not stream_category:
            continue

        domain = agg["_domain"]
        try:
            with domain.domain_context():
                store = domain.event_store
                identifiers = store._stream_ids(stream_category)
                agg["instance_count"] = len(identifiers)
        except Exception:  # A missing count must not fail the listing.
            logger.debug(
                "Failed to get instance count for %s",
                agg["name"],
                exc_info=True,
            )

        try:
            with domain.domain_context():
                store = domain.event_store
                head = store.category_head_position(stream_category)
                agg["head_position"] = head if head >= 0 else None
        except Exception:  # A missing head position must not fail the listing.
            logger.debug(
                "Failed to get head position for %s",
                agg["name"],
                exc_info=True,
            )


def collect_outbox_status(domains: list[Domain]) -> dict[str, dict[str, Any]]:
    """Return the outbox counts of each domain, keyed by domain name.

    An outbox query that raises gives its domain an error status.
    """
    result: dict[str, dict[str, Any]] = {}
    for domain in domains:
        try:
            with domain.domain_context():
                outbox_repo = domain._get_outbox_repo("default")
                counts = outbox_repo.count_by_status()
                result[domain.name] = {"status": "ok", "counts": counts}
        except Exception:
            logger.debug("Failed to query outbox for %s", domain.name, exc_info=True)
            result[domain.name] = {
                "status": "error",
                "error": "Failed to query outbox",
            }
    return result


def _build_eventstore_summary(
    aggregates: list[dict[str, Any]],
) -> dict[str, Any]:
    total_instances = 0
    total_event_sourced = 0

    for agg in aggregates:
        if agg.get("is_event_sourced"):
            total_event_sourced += 1
        count = agg.get("instance_count")
        if count is not None:
            total_instances += count

    return {
        "total_aggregates": len(aggregates),
        "total_event_sourced": total_event_sourced,
        "total_instances": total_instances,
    }


def _serialize_aggregate(agg: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in agg.items() if not k.startswith("_")}


def create_eventstore_router(domains: list[Domain]) -> APIRouter:
    """Return the router for the ``/eventstore`` API."""
    router = APIRouter()

    @router.get("/eventstore/streams")
    async def list_streams() -> JSONResponse:
        """Return every aggregate stream with summary data and outbox status."""
        aggregates = collect_aggregate_stream_metadata(domains)

        try:
            enrich_with_event_store_stats(aggregates)
        except Exception:  # Stats are optional, so the streams are listed without them.
            logger.debug("Failed to enrich event store stats", exc_info=True)

        summary = _build_eventstore_summary(aggregates)

        outbox = collect_outbox_status(domains)

        return JSONResponse(
            content={
                "aggregates": [_serialize_aggregate(a) for a in aggregates],
                "summary": summary,
                "outbox": outbox,
            }
        )

    return router
