"""Bucketed history for the dashboard charts.

The older *History queries return at most a few thousand raw rows, so long
ranges were cut off. Here SQLite averages the rows into a fixed number of time
buckets, which keeps the whole range and a small response.
"""

import time
from typing import Any, Dict, Optional

from sqlalchemy import text

from usb_json_reader import BME280_LIMITS

METRICS = {
    'temperature': ('temperature_readings', 'temperature_c'),
    'humidity': ('humidity_readings', 'humidity_percent'),
    'pressure': ('pressure_readings', 'pressure_hpa'),
    'co2': ('air_quality_readings', 'co2_ppm'),
    'nh3': ('air_quality_readings', 'nh3_ppm'),
    'alcohol': ('air_quality_readings', 'alcohol_ppm'),
    'aqi': ('air_quality_readings', 'aqi'),
    'power': ('smart_plug_readings', 'power_w'),
}

SPANS = {'day': 86400, 'week': 7 * 86400, 'month': 30 * 86400, 'year': 365 * 86400}

BUCKETS = 240

# Old rows include corrupted readings from before the reader rejected them.
# They stay in the database; charts and their low/average/high leave them out.
LIMITS = {
    'temperature': BME280_LIMITS['temperature_c'],
    'humidity': BME280_LIMITS['humidity_percent'],
    'pressure': BME280_LIMITS['pressure_hpa'],
    'co2': (1.0, 9999.0),  # 0 is no signal, 10000 is the sketch's clamp
}


def get_series(engine, metric: str, range_name: str, now: Optional[float] = None) -> Dict[str, Any]:
    """Returns the points and the overall low, average and high of one metric.

    Raises:
        ValueError: If the metric or the range is unknown.
    """
    if metric not in METRICS or range_name not in SPANS:
        raise ValueError(f'Unknown series: {metric}/{range_name}')
    # Table and column come from the fixed map above, never from the request.
    table, column = METRICS[metric]
    now = time.time() if now is None else now
    span = SPANS[range_name]
    bounds = LIMITS.get(metric)
    valid = f' AND {column} BETWEEN :low AND :high' if bounds else ''
    params = {'start': now - span, 'now': now, 'width': span / BUCKETS}
    if bounds:
        params['low'], params['high'] = bounds
    query = text(
        f'SELECT AVG(timestamp_unix), AVG({column}), MIN({column}), MAX({column}), COUNT({column}) '
        f'FROM {table} WHERE timestamp_unix >= :start AND timestamp_unix <= :now AND {column} IS NOT NULL{valid} '
        'GROUP BY CAST((timestamp_unix - :start) / :width AS INTEGER) ORDER BY 1'
    )
    with engine.connect() as connection:
        rows = connection.execute(query, params).fetchall()

    count = sum(row[4] for row in rows)
    return {
        'points': [{'t': row[0], 'v': row[1]} for row in rows],
        'low': min((row[2] for row in rows), default=None),
        'high': max((row[3] for row in rows), default=None),
        'average': sum(row[1] * row[4] for row in rows) / count if count else None,
    }
