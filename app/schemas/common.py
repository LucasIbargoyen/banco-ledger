from datetime import UTC, datetime


def ensure_utc(value: datetime) -> datetime:
    """Ensure datetime values serialize consistently as UTC (handles naive SQLite timestamps)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
