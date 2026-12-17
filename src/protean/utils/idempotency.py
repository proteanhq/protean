"""Store which commands have run under their idempotency keys."""

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


class IdempotencyStore:
    """Store the outcome of each command in Redis under its idempotency key.

    ``domain.process()`` uses the store for submission-level deduplication and
    ``EventStoreSubscription`` for subscription-level deduplication. Each entry is a
    JSON payload under ``idempotency:{key}`` that expires after its TTL.

    Every check and record operation does nothing when ``redis_url`` is None. Those
    operations also do nothing when Redis does not answer at startup.

    Args:
        redis_url: None disables the store.
        ttl: Seconds a success entry lives.
        error_ttl: Seconds an error entry lives.
    """

    # Each DEL sends at most this many keys.
    # SCAN receives the same value as its count hint.
    _DELETE_BATCH_SIZE = 500

    def __init__(
        self,
        redis_url: str | None = None,
        ttl: int = 86400,
        error_ttl: int = 60,
    ) -> None:
        self._redis = None
        self._ttl = ttl
        self._error_ttl = error_ttl

        if redis_url:
            try:
                import redis  # noqa: PLC0415

                self._redis = redis.Redis.from_url(redis_url)
                self._redis.ping()
                logger.info("Idempotency store connected to Redis at %s", redis_url)
            # An unreachable Redis disables deduplication and must not stop startup.
            except Exception:
                logger.warning(
                    "Could not connect to Redis at %s, so idempotency dedup is disabled",
                    redis_url,
                    exc_info=True,
                )
                self._redis = None
        else:
            logger.debug(
                "No redis_url configured for idempotency, so dedup is disabled"
            )

    @property
    def is_active(self) -> bool:
        """Whether the store has an active Redis connection."""
        return self._redis is not None

    def _key(self, idempotency_key: str) -> str:
        return f"idempotency:{idempotency_key}"

    def check(self, idempotency_key: str) -> dict[str, Any] | None:
        """Return the record stored under *idempotency_key*.

        The record holds ``status`` and either ``result`` or ``error``. The method
        returns None when no record exists or Redis is unavailable.
        """
        if not self._redis:
            return None

        try:
            raw = self._redis.get(self._key(idempotency_key))
            if raw is None:
                return None
            result: dict[str, Any] = json.loads(raw)
            return result
        except Exception:  # A Redis error must not stop the command.
            logger.warning(
                "Idempotency check failed for key %s; proceeding without dedup",
                idempotency_key,
                exc_info=True,
            )
            return None

    def record_success(
        self,
        idempotency_key: str,
        result: Any,
        ttl: int | None = None,
    ) -> None:
        """Record that the command under *idempotency_key* succeeded.

        Args:
            idempotency_key: The idempotency key the caller gave the command.
            result: What the handler returned. The store logs a result that
                ``json.dumps`` rejects and skips the record. A retry with the same key
                then runs the command again.
            ttl: Seconds the entry lives, in place of the store's ``ttl``.
        """
        if not self._redis:
            return

        ttl = ttl if ttl is not None else self._ttl
        try:
            entry = json.dumps({"status": "success", "result": result})
        except Exception:  # A JSON encoding error must not fail the command.
            logger.warning(
                "Idempotency result for key %s is not JSON-serializable, "
                "so it is not recorded",
                idempotency_key,
                exc_info=True,
            )
            return
        try:
            self._redis.setex(self._key(idempotency_key), ttl, entry)
        except Exception:  # A failed write must not fail the handled command.
            logger.warning(
                "Failed to record idempotency success for key %s",
                idempotency_key,
                exc_info=True,
            )

    def record_error(
        self,
        idempotency_key: str,
        error: str,
        ttl: int | None = None,
    ) -> None:
        """Record that the command under *idempotency_key* failed.

        The entry has a short TTL. A retry with the same key runs the command again
        after the entry expires.

        Args:
            idempotency_key: The idempotency key the caller gave the command.
            error: A description of the error.
            ttl: Seconds the entry lives, in place of the store's ``error_ttl``.
        """
        if not self._redis:
            return

        ttl = ttl if ttl is not None else self._error_ttl
        entry = json.dumps({"status": "error", "error": error})
        try:
            self._redis.setex(self._key(idempotency_key), ttl, entry)
        except Exception:  # A failed write must not hide the original error.
            logger.warning(
                "Failed to record idempotency error for key %s",
                idempotency_key,
                exc_info=True,
            )

    def flush(self) -> None:
        """Remove idempotency entries and preserve other Redis keys."""
        if not self._redis:
            return

        try:
            batch: list[bytes | str] = []
            for key in self._redis.scan_iter(
                match=self._key("*"), count=self._DELETE_BATCH_SIZE
            ):
                batch.append(key)
                if len(batch) >= self._DELETE_BATCH_SIZE:
                    self._redis.delete(*batch)
                    batch.clear()
            # Redis rejects a DEL with zero keys.
            if batch:
                self._redis.delete(*batch)
        except Exception:  # A failed flush must not break test teardown.
            logger.warning("Failed to flush idempotency store", exc_info=True)
