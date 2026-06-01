"""
10 — Performance & Scaling
============================
Query performance is the difference between a 50ms dashboard and a 50-second
one.  This file covers the optimization workflow, materialized views, VACUUM,
connection pooling, and the anti-patterns that silently kill performance in
production.

Run: uv run python 10_performance_scaling.py
"""

from _db_utils import section, subsection, connect, run, script

# ══════════════════════════════════════════════════════════════
# 1. QUERY OPTIMIZATION WORKFLOW
# ══════════════════════════════════════════════════════════════
section("1. Query Optimization Workflow")

print("""
  Step 1 — Measure first, optimize second.
    EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) SELECT ...;
    Identify the most expensive node: highest actual time= or most loops=.
    Never guess — the bottleneck is rarely where you expect.

  Step 2 — Check row estimate accuracy.
    Compare rows= (planner estimate) with actual rows= (ANALYZE output).
    Large discrepancy → stale statistics → run ANALYZE table;
    Persistent discrepancy → increase statistics target for that column.
      ALTER TABLE orders ALTER COLUMN status SET STATISTICS 500;

  Step 3 — Identify the scan type on the hot node.
    Seq Scan on a large table with a high-selectivity predicate
      → missing index → CREATE INDEX
    Index Scan with high loop count (nested loop inner side)
      → hash join may be better → check work_mem (PG) / join hints
    Bitmap Heap Scan with many blocks fetched
      → covering index may eliminate heap fetches

  Step 4 — Check join order and join method.
    enable_nestloop / enable_hashjoin / enable_mergejoin (PG session flags)
    can temporarily disable a join method to test alternatives.
    SET enable_nestloop = OFF;  EXPLAIN ...;  RESET enable_nestloop;

  Step 5 — Reduce data early.
    Push filters as close to the source as possible.
    Pre-aggregate before joining large tables.
    Avoid SELECT * — fetch only the columns you need.

  Step 6 — Rewrite the query.
    Replace correlated subqueries with window functions or CTEs.
    Replace NOT IN with NOT EXISTS.
    Replace OR with UNION ALL (sometimes).
    Replace a function on an indexed column with an algebraically equivalent
    form that does not wrap the column.

  Step 7 — Index / schema changes (last resort for OLTP).
    New index, composite index, covering index, partial index.
    Materialized view for expensive read-only aggregations.
    Partitioning if the table exceeds ~100M rows on time-series data.
""")

# ══════════════════════════════════════════════════════════════
# 2. WORK_MEM AND SORT / HASH OPERATIONS
# ══════════════════════════════════════════════════════════════
section("2. work_mem — Sort & Hash Memory (PostgreSQL)")

print("""
  work_mem controls how much RAM a single sort or hash operation can use
  before spilling to disk.  Default: 4MB.

  When a sort or hash exceeds work_mem → "external sort" / "disk hash"
  → you see  Sort Method: external merge  in EXPLAIN ANALYZE output
  → orders-of-magnitude slower.

  Fix: increase work_mem for the session before heavy queries.
    SET work_mem = '256MB';
    EXPLAIN ANALYZE SELECT ...;  -- now check if sort stays in memory

  Caution: work_mem is PER OPERATION, not per query.
    A query with 3 sorts + 2 hash joins can use 5 × work_mem simultaneously.
    With 100 concurrent connections: total RAM = 100 × 5 × 256MB = 128GB.
    Always increase at the session level, not globally, for ad-hoc queries.

  PostgreSQL 17+ introduces query_mem_limit for total per-query cap.

  Other memory settings:
    shared_buffers    : the DB's own buffer pool (typically 25% of RAM)
    effective_cache_size : hint to planner about OS cache (typically 75% RAM)
    maintenance_work_mem : for VACUUM, CREATE INDEX, ALTER TABLE (set higher)
""")

# ══════════════════════════════════════════════════════════════
# 3. MATERIALIZED VIEWS
# ══════════════════════════════════════════════════════════════
section("3. Materialized Views")

print("""
  A materialized view stores the result of a query on disk.
  Reads hit the stored copy (like a table), not the base query.
  Must be explicitly refreshed when source data changes.

  CREATE MATERIALIZED VIEW monthly_summary AS
  SELECT date_trunc('month', order_date) AS month,
         customer_id,
         SUM(amount)  AS total_spent,
         COUNT(*)     AS order_count
  FROM   orders
  GROUP  BY 1, 2;

  CREATE UNIQUE INDEX ON monthly_summary (month, customer_id);

  Refresh:
    REFRESH MATERIALIZED VIEW monthly_summary;
    -- blocks reads for the duration of the refresh

    REFRESH MATERIALIZED VIEW CONCURRENTLY monthly_summary;
    -- non-blocking: builds new version in the background, swaps atomically
    -- requires a UNIQUE index on the materialized view

  When to use:
    • Aggregations that take seconds and are queried thousands of times/day
    • Pre-computed joins for reporting that change infrequently
    • Expensive full-text or geospatial computations

  Refresh strategies:
    On demand      : REFRESH on a schedule (cron / pg_cron)
    Trigger-based  : REFRESH after each DML (expensive; keep views small)
    Incremental    : update only changed rows (not native in PG; use dbt
                     incremental models or manual delta logic)

  Alternatives:
    Regular VIEW            : no storage, computed at query time
    TEMP TABLE              : session-scoped, useful for multi-step ETL
    dbt incremental models  : application-managed incremental materialization
    Apache Iceberg / Delta  : table formats with built-in incremental support
""")

# ══════════════════════════════════════════════════════════════
# 4. VACUUM AND AUTOVACUUM
# ══════════════════════════════════════════════════════════════
section("4. VACUUM & Autovacuum (PostgreSQL)")

print("""
  Why VACUUM is needed (MVCC consequence):
    UPDATE and DELETE leave dead tuple versions in the heap.
    Dead tuples bloat the table, slow down scans, and waste I/O.
    VACUUM reclaims dead tuple space and updates the visibility map.
    Without VACUUM, transaction ID wraparound (after ~2 billion TXIDs)
    corrupts the database — PostgreSQL will shut down to prevent it.

  VACUUM flavors:
    VACUUM tablename           : reclaim dead tuples; non-blocking; concurrent
    VACUUM ANALYZE tablename   : reclaim + update statistics
    VACUUM FULL tablename      : rewrite entire table; compacts; LOCKS TABLE
                                 Use only for severe bloat; plan downtime.
    VACUUM FREEZE              : advance freeze horizon; prevents wraparound

  Autovacuum:
    Runs automatically in the background based on thresholds:
      autovacuum_vacuum_threshold = 50       (min dead tuples before trigger)
      autovacuum_vacuum_scale_factor = 0.2   (20% of table size)
      Trigger: dead_tuples > threshold + scale_factor * reltuples

    High-write tables often need tuned autovacuum:
      ALTER TABLE orders SET (
          autovacuum_vacuum_scale_factor = 0.01,  -- 1% instead of 20%
          autovacuum_analyze_scale_factor = 0.005
      );

  Monitoring bloat:
    SELECT relname, n_dead_tup, n_live_tup,
           round(100.0*n_dead_tup/(n_live_tup+n_dead_tup+1),1) AS dead_pct
    FROM   pg_stat_user_tables
    ORDER  BY n_dead_tup DESC;

    dead_pct > 20% on a large table → manual VACUUM or tune autovacuum.

  Index bloat:
    Vacuuming the heap doesn't shrink indexes.
    REINDEX CONCURRENTLY index_name;  -- non-blocking index rebuild
    Or: CREATE INDEX CONCURRENTLY new_idx ...; DROP INDEX old_idx;
""")

# ══════════════════════════════════════════════════════════════
# 5. CONNECTION POOLING
# ══════════════════════════════════════════════════════════════
section("5. Connection Pooling")

print("""
  PostgreSQL forks a new OS process per connection.
  Each process uses ~5-10MB RAM.  With 500 connections = 2.5-5GB just for
  connection overhead, before any query work.

  Connection pool: sits between app and DB, maintains a smaller pool of
  real DB connections shared among many application threads/processes.

  PgBouncer (most common):
    Session pooling   : one DB connection per client session.
                        Same as no pooling for persistent app connections.
    Transaction pooling: DB connection returned to pool after each COMMIT.
                         Allows 1000 app connections → 50 DB connections.
                         Restriction: cannot use SET, LISTEN/NOTIFY,
                         prepared statements, advisory locks across
                         transactions (the connection may change).
    Statement pooling : returned after each statement (very restrictive).

  PgBouncer config example:
    [databases]
    mydb = host=localhost port=5432 dbname=mydb
    [pgbouncer]
    pool_mode = transaction
    max_client_conn = 1000
    default_pool_size = 25

  Alternatives:
    pgpool-II    : pooling + load balancing + query caching
    RDS Proxy    : AWS managed proxy; handles failover transparently
    Odyssey      : Yandex's high-performance alternative to PgBouncer

  Connection pool sizing rule of thumb:
    pool_size ≈ num_cpu_cores * 2  (for CPU-bound queries)
    Benchmark with pgbench to find the sweet spot for your workload.
    More connections ≠ more throughput beyond the CPU saturation point.
""")

# ══════════════════════════════════════════════════════════════
# 6. COMMON PERFORMANCE ANTI-PATTERNS
# ══════════════════════════════════════════════════════════════
section("6. Performance Anti-Patterns")

conn = connect()
script(conn, """
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER,
                     status TEXT, amount REAL, created_at TEXT);
WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r WHERE i<500)
INSERT INTO orders SELECT i,(i%50)+1,CASE WHEN i%4=0 THEN 'PENDING' ELSE 'DONE' END,
                          (i*7)%500+10, '2024-'||printf('%02d',(i%12)+1)||'-01' FROM r;
CREATE INDEX idx_orders_cust ON orders(customer_id);
""")

subsection("Anti-pattern 1: SELECT * in production queries")
print("""
  SELECT * fetches all columns across the network and into memory.
  On a 200-column wide table: 196 useless columns per row.
  Prevents index-only scans (the heap must always be visited).
  Fix: enumerate only the columns the query actually needs.
""")

subsection("Anti-pattern 2: N+1 queries")
print("""
  Fetching a list of N orders, then running 1 query per order to get
  customer details = N+1 round trips.

  BAD (application loop):
    orders = db.query("SELECT id, customer_id FROM orders LIMIT 100")
    for order in orders:
        customer = db.query("SELECT name FROM customers WHERE id = ?",
                             order.customer_id)  # ← 100 extra queries!

  FIX: JOIN or IN clause to fetch all in one query:
    SELECT o.id, c.name
    FROM   orders o
    JOIN   customers c ON o.customer_id = c.id
    LIMIT  100;
""")

subsection("Anti-pattern 3: OFFSET pagination on large tables")
run(conn, "EXPLAIN QUERY PLAN SELECT id FROM orders ORDER BY id LIMIT 10 OFFSET 490",
    label="OFFSET 490: must scan 500 rows to return 10")

print("""
  OFFSET n requires the DB to read and discard n rows before returning results.
  At page 1000 with page size 20: read and discard 20,000 rows every time.

  FIX: Keyset (cursor) pagination:
    -- Page 1:
    SELECT id, created_at FROM orders ORDER BY id LIMIT 20;
    -- last row had id = 345

    -- Page 2 (pass the last seen id as cursor):
    SELECT id, created_at FROM orders
    WHERE  id > 345          -- uses the index; no rows discarded
    ORDER  BY id LIMIT 20;

  Keyset pagination is O(log n) instead of O(n); consistent performance
  at any page depth.  Drawback: cannot jump to arbitrary page numbers.
""")

subsection("Anti-pattern 4: Function on indexed column in WHERE")
run(conn, "EXPLAIN QUERY PLAN SELECT * FROM orders WHERE CAST(created_at AS TEXT) LIKE '2024%'",
    label="Function wraps indexed column → full scan")
run(conn, "EXPLAIN QUERY PLAN SELECT * FROM orders WHERE created_at >= '2024-01-01'",
    label="Rewritten without function → index-eligible")

subsection("Anti-pattern 5: Implicit type coercion")
print("""
  WHERE customer_id = '42'   -- customer_id is INTEGER, '42' is TEXT
  The DB must cast every customer_id value before comparing → no index.
  Fix: match the literal type to the column type: WHERE customer_id = 42
""")

subsection("Anti-pattern 6: Unbounded queries in prod")
print("""
  SELECT * FROM events WHERE user_id = 123;  -- user has 10M events
  Always add LIMIT in ad-hoc queries.
  Enforce with statement_timeout (PostgreSQL):
    SET statement_timeout = '30s';
  Or at the role level:
    ALTER ROLE analyst SET statement_timeout = '60s';
""")

subsection("Anti-pattern 7: Storing comma-separated values in a column")
print("""
  tags TEXT DEFAULT 'sql,python,data'
  Querying: WHERE tags LIKE '%python%'  → full table scan, false positives.
  Fix: normalize into a child table or use JSONB / array column with GIN index.
    tags TEXT[]                         -- PostgreSQL array
    CREATE INDEX ON posts USING GIN (tags);
    WHERE tags @> ARRAY['python']       -- uses GIN index
""")

print("\n  Summary: Measure with EXPLAIN ANALYZE → fix the worst node →")
print("  confirm improvement → repeat.  Never optimize what you haven't measured.")
