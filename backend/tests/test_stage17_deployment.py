from datetime import datetime, timezone, timedelta

from app.models.models import UTCDateTime


def test_utc_datetime_round_trip_normalizes_to_utc_for_naive_database_columns():
    column_type = UTCDateTime()
    source = datetime(2026, 11, 30, 12, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))

    stored = column_type.process_bind_param(source, dialect=None)
    restored = column_type.process_result_value(stored, dialect=None)

    assert stored == datetime(2026, 11, 30, 6, 30)
    assert stored.tzinfo is None
    assert restored == datetime(2026, 11, 30, 6, 30, tzinfo=timezone.utc)
