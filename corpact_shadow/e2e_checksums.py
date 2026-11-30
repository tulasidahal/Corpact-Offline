"""Order-independent fingerprints of the *normalized* indicator input.

CRC32 sums are a weak, non-cryptographic change detector. Even with counts,
collisions and cancellation of multiple changes are possible. SHA256-128sum
sums two 64-bit limbs of each SHA256 row digest; stronger but not collision-free
or a cryptographic set commitment. Exact validation against the full path is
mandatory. SQL scans all scoped rows (including after-cutoff rows); LIMIT is
an overflow sentinel, NOT a bound on physical rows examined or server work.
"""
from collections import defaultdict
import hashlib
import zlib

from .engine import normalize, validate_panel

HASH_MODES = ('crc32', 'sha256-128sum')


def row_hash(s, day, cents, mode):
    payload = f'{s}|{day}|{cents}'.encode('ascii')
    if mode == 'crc32':
        return zlib.crc32(payload) & 0xffffffff, 0
    if mode == 'sha256-128sum':
        h = hashlib.sha256(payload).digest()
        return int.from_bytes(h[:8], 'big'), int.from_bytes(h[8:16], 'big')
    raise ValueError('Unknown hash mode')


def fingerprints(panel, mode):
    """Map: symbol -> (valid distinct dates, sum limb1, sum limb2)."""
    if mode not in HASH_MODES:
        raise ValueError('Unknown hash mode')
    result = {}
    for s, rows in panel.items():
        a = b = 0
        for day, cents in rows:
            x, y = row_hash(s, day, cents, mode)
            a += x
            b += y
        if rows:
            result[s] = (len(rows), a, b)
    return result


def dirty_symbols(previous, current):
    return sorted(s for s in previous.keys() | current.keys()
                  if previous.get(s) != current.get(s))


def assert_map_equal(expected, actual, label):
    dirty = dirty_symbols(expected, actual)
    if dirty:
        raise ValueError(f'{label}: checksum normalization mismatch for {len(dirty)} symbols: {dirty[:12]}; no valid experiment')


def checksum_sql(table, columns, date_mode, n_symbols, cap, timeout, mode):
    """MySQL 8.x SQL. table/columns MUST be quoted Django model identifiers.

    Values in the IN list and cutoff are bound parameters. Limits and timeout
    are validated integers, not user-provided SQL. CTE input cap+1 prevents a
    truncated result from being accepted; callers MUST check source counts.
    The decimal grammar is deliberately narrower than Python Decimal: if a
    valid driver value is outside this grammar, fail closed (do not round it
    differently). The SQL FLOAT->CHAR conversion is checked against the Python
    adapter on the complete captured panel before measurements are accepted.
    """
    if not (type(n_symbols) is int and 1 <= n_symbols <= 10000 and
            type(cap) is int and 1 <= cap <= 5000000 and
            type(timeout) is int and 1 <= timeout <= 300000):
        raise ValueError('Invalid SQL bounds')
    if mode not in HASH_MODES:
        raise ValueError('Unknown hash mode')
    s, d, c = (columns[k] for k in ('symbol', 'date', 'close'))
    placeholders = ','.join(['%s'] * n_symbols)
    if date_mode == 'iso':
        # Avoid permissive STR_TO_DATE accepting impossible calendar dates.
        day = """CASE WHEN dt REGEXP '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
          THEN CASE WHEN CAST(RIGHT(dt,2) AS UNSIGNED) <= DAY(LAST_DAY(CONCAT(LEFT(dt,7),'-01'))) THEN dt END END"""
    elif date_mode == 'epoch':
        # Calendar dates in UTC, independent of MySQL session time_zone.
        # Restrict to nonnegative integer epoch seconds within date range.
        day = """CASE WHEN dt REGEXP '^[0-9]{1,12}$' THEN
          CASE WHEN CAST(dt AS DECIMAL(20,0)) <= 253402300799
          THEN DATE_FORMAT(DATE_ADD('1970-01-01', INTERVAL (CAST(dt AS DECIMAL(20,0)) DIV 86400) DAY), '%%Y-%%m-%%d') END END"""
    else:
        raise ValueError('Unknown date mode')
    payload = "CONCAT(sym,'|',day_key,'|',CAST(lo AS CHAR))"
    if mode == 'crc32':
        h1, h2 = f'CRC32({payload})', '0'
    else:
        h1 = f'CAST(CONV(SUBSTRING(SHA2({payload},256),1,16),16,10) AS DECIMAL(65,0))'
        h2 = f'CAST(CONV(SUBSTRING(SHA2({payload},256),17,16),16,10) AS DECIMAL(65,0))'
    return f"""WITH scoped AS (
  SELECT UPPER(TRIM(CAST({s} AS CHAR))) AS sym,
         CAST({d} AS CHAR) AS dt, TRIM(CAST({c} AS CHAR)) AS px
  FROM {table} WHERE {s} IN ({placeholders}) LIMIT {cap+1}
), dates AS (
  SELECT sym, {day} AS day_key, px FROM scoped
), parsed AS (
  SELECT sym, day_key, px,
    CASE WHEN px REGEXP '^[+-]?([0-9]{{1,18}}([.][0-9]{{0,30}})?|[.][0-9]{{1,30}})$'
         THEN CAST(px AS DECIMAL(50,30))*100 END AS scaled,
    CASE WHEN day_key IS NULL THEN 1 ELSE 0 END AS bad_date,
    CASE WHEN day_key <= %s THEN 1 ELSE 0 END AS in_cutoff
  FROM dates
), rounded AS (
  SELECT sym, day_key, bad_date, in_cutoff,
    CASE WHEN in_cutoff=1 AND px IS NOT NULL AND px<>'' AND scaled IS NULL THEN 1 ELSE 0 END AS unsupported_close,
    CASE WHEN in_cutoff=1 AND scaled>0 THEN
      FLOOR(scaled) + CASE WHEN scaled-FLOOR(scaled)>0.5 OR
        (scaled-FLOOR(scaled)=0.5 AND MOD(FLOOR(scaled),2)=1) THEN 1 ELSE 0 END
    END AS rounded_cents
  FROM parsed
), normalized AS (
  SELECT sym, day_key, bad_date, unsupported_close,
    CASE WHEN rounded_cents BETWEEN 1 AND 1000000000000 THEN CAST(rounded_cents AS DECIMAL(20,0)) END AS cents
  FROM rounded
), per_key AS (
  SELECT sym, day_key, COUNT(*) AS physical_rows,
    SUM(bad_date) AS bad_dates, SUM(unsupported_close) AS bad_closes,
    MIN(cents) AS lo, MAX(cents) AS hi
  FROM normalized GROUP BY sym,day_key
)
SELECT /*+ MAX_EXECUTION_TIME({timeout}) */ sym,
  SUM(physical_rows) AS source_rows,
  SUM(bad_dates) AS bad_dates, SUM(bad_closes) AS unsupported_closes,
  SUM(CASE WHEN lo<>hi THEN 1 ELSE 0 END) AS conflicting_keys,
  COUNT(lo) AS valid_keys,
  COALESCE(SUM(CASE WHEN lo IS NOT NULL THEN {h1} END),0) AS hash1,
  COALESCE(SUM(CASE WHEN lo IS NOT NULL THEN {h2} END),0) AS hash2
FROM per_key GROUP BY sym ORDER BY sym"""


def decode_checksum_rows(rows, scope, cap, normalize_symbol):
    """No silent overflow, invalid date, unsupported conversion or conflict."""
    if len(rows) > len(scope):
        raise ValueError('Checksum result group cap exceeded')
    allowed = set(scope); seen = set(); result = {}; physical = 0
    for s, n, bad_d, bad_c, conflict, keys, a, b in rows:
        s = normalize_symbol(s)
        if s not in allowed or s in seen:
            raise ValueError('Unexpected or duplicate checksum group')
        seen.add(s); physical += int(n)
        if int(bad_d) or int(bad_c) or int(conflict):
            raise ValueError(f'Checksum source domain violation {s}: dates={bad_d}, unsupported closes={bad_c}, conflicting keys={conflict}')
        if int(keys):
            result[s] = (int(keys), int(a), int(b))
    if physical > cap:
        raise ValueError(f'Checksum input row cap exceeded ({cap}); no truncated map accepted')
    return result, {'checksum_input_rows': physical, 'checksum_result_rows': len(rows)}
