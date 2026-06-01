"""
04 — Window Functions
======================
Window functions compute a value for each row using a "window" of related
rows — without collapsing them into groups.  They are the single biggest
productivity upgrade for analytics SQL.

Syntax:  function() OVER (
             [PARTITION BY col, ...]
             [ORDER BY col ...]
             [ROWS|RANGE|GROUPS BETWEEN start AND end]
         )

Run: uv run python 04_window_functions.py
"""

from _db_utils import section, subsection, connect, run, script

conn = connect()
script(conn, """
CREATE TABLE sales (
    sale_id   INTEGER PRIMARY KEY,
    rep       TEXT,
    region    TEXT,
    sale_date TEXT,
    amount    REAL
);
INSERT INTO sales VALUES
  (1,  'Alice', 'East', '2024-01-05', 5000),
  (2,  'Bob',   'East', '2024-01-12', 3200),
  (3,  'Carol', 'West', '2024-01-15', 7800),
  (4,  'Alice', 'East', '2024-02-03', 4500),
  (5,  'Bob',   'East', '2024-02-18', 6100),
  (6,  'Carol', 'West', '2024-02-22', 2900),
  (7,  'Dave',  'West', '2024-02-25', 9100),
  (8,  'Alice', 'East', '2024-03-01', 8200),
  (9,  'Dave',  'West', '2024-03-10', 3400),
  (10, 'Bob',   'East', '2024-03-28', 4800),
  (11, 'Carol', 'West', '2024-04-05', 6600),
  (12, 'Dave',  'West', '2024-04-18', 5500),
  (13, 'Alice', 'East', '2024-04-30', 7100),
  (14, 'Eve',   'West', '2024-04-15', 4200);
""")

# ══════════════════════════════════════════════════════════════
# 1. ANATOMY OF A WINDOW CLAUSE
# ══════════════════════════════════════════════════════════════
section("1. Anatomy of a Window Clause")

print("""
  PARTITION BY : divides rows into independent windows (like GROUP BY but
                 rows are NOT collapsed — each row still appears in output)

  ORDER BY     : defines the logical ordering within each partition.
                 Without ORDER BY, the window is the entire partition.
                 With ORDER BY, the default frame is RANGE UNBOUNDED PRECEDING
                 to CURRENT ROW (a "running" frame).

  Frame spec   : controls which rows relative to the current row are included.
                 ROWS   — physical row count
                 RANGE  — logical range by value (requires single ORDER BY col)
                 GROUPS — groups of peer rows (PostgreSQL 11+)

  Frame boundaries:
    UNBOUNDED PRECEDING  — from the first row of the partition
    N PRECEDING          — N rows/range units before current
    CURRENT ROW
    N FOLLOWING
    UNBOUNDED FOLLOWING  — to the last row of the partition

  Common frames:
    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW    ← running total
    ROWS BETWEEN 2 PRECEDING AND CURRENT ROW            ← 3-row moving avg
    ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING ← whole partition
""")

# ══════════════════════════════════════════════════════════════
# 2. RANKING FUNCTIONS
# ══════════════════════════════════════════════════════════════
section("2. Ranking Functions")

run(conn, """
SELECT rep, region, amount,
       ROW_NUMBER() OVER (PARTITION BY region ORDER BY amount DESC) AS row_num,
       RANK()       OVER (PARTITION BY region ORDER BY amount DESC) AS rnk,
       DENSE_RANK() OVER (PARTITION BY region ORDER BY amount DESC) AS dense_rnk,
       NTILE(3)     OVER (PARTITION BY region ORDER BY amount DESC) AS tercile
FROM sales
ORDER BY region, amount DESC
""", label="ROW_NUMBER / RANK / DENSE_RANK / NTILE")

print("""
  ROW_NUMBER   : unique sequential number — no ties, arbitrary tiebreak
  RANK         : ties share same rank, gaps follow  (1,1,3,4)
  DENSE_RANK   : ties share same rank, NO gaps      (1,1,2,3)
  NTILE(n)     : divides rows into n buckets as evenly as possible

  Use ROW_NUMBER when you need exactly one row per group (top-N per group).
  Use RANK/DENSE_RANK when ties should be visible.
  Use NTILE for bucketing / percentile bands.
""")

subsection("Top-1 per partition using ROW_NUMBER")
run(conn, """
SELECT rep, region, amount AS best_sale
FROM (
    SELECT rep, region, amount,
           ROW_NUMBER() OVER (PARTITION BY region ORDER BY amount DESC) AS rn
    FROM   sales
) ranked
WHERE rn = 1
""", label="Best sale per region (deterministic with ROW_NUMBER)")

# ══════════════════════════════════════════════════════════════
# 3. AGGREGATE WINDOW FUNCTIONS
# ══════════════════════════════════════════════════════════════
section("3. Aggregate Window Functions")

run(conn, """
SELECT rep, region, sale_date, amount,
       SUM(amount)   OVER (PARTITION BY region ORDER BY sale_date
                           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
                                             AS running_total,
       AVG(amount)   OVER (PARTITION BY region ORDER BY sale_date
                           ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
                                             AS moving_avg_3,
       SUM(amount)   OVER (PARTITION BY region) AS region_total,
       ROUND(100.0 * amount /
             SUM(amount) OVER (PARTITION BY region), 1) AS pct_of_region
FROM   sales
ORDER  BY region, sale_date
""", label="Running total, 3-row moving avg, % of region")

print("""
  ROWS vs RANGE frame for running totals:
    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
      → includes exactly the rows above (physical)
    RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW  (the DEFAULT)
      → includes ALL rows with the same ORDER BY value as current row
      → can cause unexpected jumps when there are ties on the order column

  Best practice: always specify ROWS explicitly unless you intend RANGE semantics.
""")

# ══════════════════════════════════════════════════════════════
# 4. NAVIGATION FUNCTIONS: LAG / LEAD
# ══════════════════════════════════════════════════════════════
section("4. Navigation — LAG and LEAD")

run(conn, """
SELECT rep, sale_date, amount,
       LAG(amount, 1, 0) OVER (PARTITION BY rep ORDER BY sale_date)
                              AS prev_sale,
       amount - LAG(amount, 1, 0) OVER (PARTITION BY rep ORDER BY sale_date)
                              AS change_from_prev,
       LEAD(amount, 1)    OVER (PARTITION BY rep ORDER BY sale_date)
                              AS next_sale
FROM   sales
ORDER  BY rep, sale_date
""", label="LAG / LEAD: period-over-period change")

print("""
  LAG(expr, offset, default)  — looks back  offset rows (default=1)
  LEAD(expr, offset, default) — looks ahead offset rows (default=1)
  default value replaces NULL when there is no row at that offset.

  Use case: month-over-month growth, detect gaps in time series,
            compute inter-event durations.
""")

# ══════════════════════════════════════════════════════════════
# 5. FIRST_VALUE / LAST_VALUE / NTH_VALUE
# ══════════════════════════════════════════════════════════════
section("5. FIRST_VALUE / LAST_VALUE / NTH_VALUE")

run(conn, """
SELECT rep, region, sale_date, amount,
       FIRST_VALUE(amount) OVER (PARTITION BY rep ORDER BY sale_date
                                  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
                              AS first_ever_sale,
       LAST_VALUE(amount)  OVER (PARTITION BY rep ORDER BY sale_date
                                  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
                              AS last_ever_sale,
       NTH_VALUE(amount,2) OVER (PARTITION BY rep ORDER BY sale_date
                                  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
                              AS second_sale
FROM   sales
ORDER  BY rep, sale_date
""", label="FIRST_VALUE / LAST_VALUE / NTH_VALUE (note: frame must be explicit)")

print("""
  LAST_VALUE trap: the default frame is RANGE UNBOUNDED PRECEDING TO CURRENT ROW.
  This means LAST_VALUE returns the CURRENT ROW'S value, not the partition's last.
  Always add:  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
  to get the true last value of the partition.
""")

# ══════════════════════════════════════════════════════════════
# 6. PERCENT_RANK and CUME_DIST
# ══════════════════════════════════════════════════════════════
section("6. PERCENT_RANK and CUME_DIST")

run(conn, """
SELECT rep, amount,
       ROUND(PERCENT_RANK() OVER (ORDER BY amount), 3) AS pct_rank,
       ROUND(CUME_DIST()    OVER (ORDER BY amount), 3) AS cume_dist
FROM   sales
ORDER  BY amount
""", label="PERCENT_RANK vs CUME_DIST")

print("""
  PERCENT_RANK  : (rank - 1) / (total_rows - 1)  → range [0, 1]
                  "What fraction of rows rank BELOW me?"
  CUME_DIST     : rank / total_rows               → range (0, 1]
                  "What fraction of rows have a value <= mine?"

  Use case: compute percentile thresholds, identify outliers,
            score ranking in a distribution (p90, p95, p99).
""")

# ══════════════════════════════════════════════════════════════
# 7. NAMED WINDOW CLAUSE
# ══════════════════════════════════════════════════════════════
section("7. Named Windows (WINDOW clause)")

run(conn, """
SELECT rep, region, sale_date, amount,
       ROW_NUMBER()  OVER w               AS rn,
       SUM(amount)   OVER w               AS running_total,
       AVG(amount)   OVER (w ORDER BY sale_date
                           ROWS BETWEEN 1 PRECEDING AND 1 CURRENT ROW) AS ma2
FROM sales
WINDOW w AS (PARTITION BY region ORDER BY sale_date
             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
ORDER BY region, sale_date
""", label="Named WINDOW clause avoids repetition (SQLite 3.28+)")

print("""
  The WINDOW clause defines a window specification once and reuses it by name.
  PostgreSQL / SQLite both support it.  You can extend a named window inline.
  Significantly reduces copy-paste errors in complex analytics queries.
""")
