"""
06 — Indexes & Query Planning
================================
Indexes are the primary lever for query performance.  Understanding their
internals tells you when they help, when they hurt, and why the planner
sometimes ignores them.

Run: uv run python 06_indexes_query_planning.py
"""

from _db_utils import section, subsection, connect, run, script

# ══════════════════════════════════════════════════════════════
# 1. B-TREE INDEX INTERNALS
# ══════════════════════════════════════════════════════════════
section("1. B-Tree Index Internals")

print("""
  B-tree (Balanced Tree) is the default index type in every major RDBMS.

  Structure:
    Root node → branch nodes → leaf nodes (doubly-linked list)
    Each leaf holds (key value, row pointer / heap TID).
    Height ≈ log_b(n): a table with 1 million rows has a tree ~3-4 levels deep.
    Lookup cost: O(log n) comparisons, then sequential follow of leaf pages.

  What B-trees support efficiently:
    = (equality)                SELECT * WHERE id = 5
    < > <= >= (range)           SELECT * WHERE price BETWEEN 10 AND 20
    ORDER BY (if on index col)  avoids a sort step
    IS NULL / IS NOT NULL       (most databases store NULLs in the tree)
    Prefix LIKE                 WHERE name LIKE 'Smi%'  ← uses index
    NOT LIKE / suffix LIKE      WHERE name LIKE '%ith'  ← cannot use index

  Composite B-tree index (a, b, c):
    The index IS usable for queries filtering on (a), (a,b), (a,b,c).
    NOT usable for queries filtering only on (b) or (c) — leftmost prefix rule.
    Exception: index skip scan (some databases, not SQLite).

  Index pages are cached in the buffer pool (shared_buffers in PG).
  A "hot" index that fits in RAM costs nothing beyond the CPU lookup.
""")

# ══════════════════════════════════════════════════════════════
# 2. INDEX TYPES
# ══════════════════════════════════════════════════════════════
section("2. Index Types")

print("""
  B-tree (default)
    All equality, range, ORDER BY, prefix LIKE.
    Best general-purpose index.

  Hash index  (PostgreSQL)
    CREATE INDEX ON orders USING HASH (customer_id);
    Only equality (=).  Faster than B-tree for pure equality on huge tables.
    Cannot be used for ranges or ORDER BY.  Crash-unsafe before PG10.

  GIN — Generalized Inverted Index  (PostgreSQL)
    For composite values: JSONB, arrays, tsvector (full-text search).
    Maps each element → list of row pointers.
    CREATE INDEX ON docs USING GIN (tags);   -- for @> array containment
    CREATE INDEX ON docs USING GIN (content_tsv);  -- full-text

  GiST — Generalized Search Tree  (PostgreSQL)
    Extensible balanced tree for geometric types, ranges, full-text.
    CREATE INDEX ON locations USING GIST (geom);  -- PostGIS

  BRIN — Block Range Index  (PostgreSQL)
    Stores min/max per block range.  Tiny size, effective when column value
    correlates with physical order (e.g., an ever-increasing event_time).
    CREATE INDEX ON events USING BRIN (event_time);

  Partial index:
    CREATE INDEX ON orders (customer_id) WHERE status = 'PENDING';
    Index covers only rows matching the WHERE predicate.
    Smaller, faster, and queries MUST have the same predicate to use it.

  Functional / expression index:
    CREATE INDEX ON employees (LOWER(email));
    Query must use the same expression: WHERE LOWER(email) = 'alice@co.com'

  Covering index (INCLUDE clause — PostgreSQL 11+):
    CREATE INDEX ON orders (customer_id) INCLUDE (amount, order_date);
    Extra columns stored in leaf nodes; query can be satisfied without
    touching the heap (index-only scan).
""")

# ══════════════════════════════════════════════════════════════
# 3. EXPLAIN — READING THE QUERY PLAN
# ══════════════════════════════════════════════════════════════
section("3. EXPLAIN — Reading the Query Plan")

conn = connect()
script(conn, """
CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER,
    status      TEXT,
    amount      REAL,
    order_date  TEXT
);
-- Insert 1000 rows
WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r WHERE i<1000)
INSERT INTO orders SELECT i, (i % 50)+1, CASE WHEN i%5=0 THEN 'PENDING' ELSE 'DONE' END,
                          (i*7)%500 + 10, '2024-' || printf('%02d',((i-1)/30)%12+1) || '-01'
FROM r;
CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_orders_status   ON orders(status);
""")

# SQLite's EXPLAIN QUERY PLAN
print("\n  SQLite EXPLAIN QUERY PLAN output:")
for row in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM orders WHERE customer_id = 5"):
    print(f"    {dict(row)}")

print()
for row in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM orders WHERE amount > 400"):
    print(f"    {dict(row)}")

print("""
  PostgreSQL EXPLAIN output (know these node types):
    Seq Scan        — full table scan; fine for small tables or no useful index
    Index Scan      — index lookup + heap fetch per row (random I/O)
    Index Only Scan — index lookup only, no heap fetch (covering index)
    Bitmap Heap Scan — collect row pointers from index, sort by block, fetch heap
                       used when many rows match; avoids random I/O
    Nested Loop     — for each outer row, scan/probe inner (good: small outer)
    Hash Join       — hash the inner, probe with outer (good: medium tables)
    Merge Join      — both sides sorted; very fast when both pre-sorted
    Sort            — explicit sort (avoids if an index provides order)
    Hash Aggregate  — GROUP BY using a hash table
    Gather          — parallel query coordination

  EXPLAIN ANALYZE actually RUNS the query and shows actual vs estimated rows.
  Discrepancy between estimated and actual rows → stale statistics.
  Fix: ANALYZE table_name;  (or let autovacuum do it)

  Key numbers to watch:
    rows=  — the planner's estimate (should match actual for good plans)
    cost=  — arbitrary units: startup..total; lower is better
    actual time= — milliseconds; ANALYZE only
    buffers: — cache hits vs disk reads; EXPLAIN (ANALYZE, BUFFERS) only
    loops=  — how many times this node was executed (Nested Loop multiplier)
""")

# ══════════════════════════════════════════════════════════════
# 4. SELECTIVITY & CARDINALITY
# ══════════════════════════════════════════════════════════════
section("4. Selectivity & Cardinality")

print("""
  Selectivity: fraction of rows a predicate returns.
    High selectivity (0.001) → few rows → index scan wins
    Low selectivity  (0.5)   → many rows → seq scan often cheaper

  Cardinality: number of distinct values in a column.
    High cardinality: id, email — great index candidates
    Low cardinality:  status (3 values), boolean — index often skipped
    Exception: partial index on a low-cardinality value filters heavily

  The planner uses pg_statistics (collected by ANALYZE) to estimate:
    n_distinct   : number of distinct values
    correlation  : physical vs logical order (1.0 = perfectly correlated)
    most_common_values + most_common_freqs
    histogram_bounds

  If statistics are stale:  ANALYZE tablename;
  Increase statistics target for skewed columns:
    ALTER TABLE orders ALTER COLUMN status SET STATISTICS 500;
  Default target is 100; range is 1-10000.
""")

# ══════════════════════════════════════════════════════════════
# 5. COMMON INDEX PITFALLS
# ══════════════════════════════════════════════════════════════
section("5. Common Index Pitfalls (Planner Blockers)")

print("""
  These patterns prevent the planner from using an index:

  1. Function on indexed column:
       WHERE UPPER(email) = 'ALICE@CO.COM'     ← index on email not used
       Fix: functional index on UPPER(email), or store already-lowercased

  2. Implicit type cast:
       WHERE employee_id = '123'               ← int column, string literal
       The cast invalidates the index (database-specific).
       Fix: always match the literal type to the column type.

  3. Leading wildcard:
       WHERE name LIKE '%smith'                ← index cannot be used
       Fix: pg_trgm GIN index, or full-text search.

  4. OR across different columns:
       WHERE status = 'PENDING' OR amount > 500
       → often becomes a Seq Scan or two index scans + Bitmap OR
       Fix: consider partial indexes or restructure as UNION ALL.

  5. NOT, !=, <>:
       WHERE status != 'DONE'
       Planners CAN use an index for != in some cases (Bitmap scan), but
       often won't if selectivity is low (most rows match).

  6. Arithmetic on indexed column:
       WHERE created_at + INTERVAL '1 day' > NOW()   ← transformed
       Fix: move the constant to the other side:
       WHERE created_at > NOW() - INTERVAL '1 day'

  7. Unused columns at start of composite index:
       Index: (dept, salary).  Query: WHERE salary > 100000
       → index not used (dept is the leftmost prefix, not salary).
       Fix: flip the index to (salary) or (salary, dept) if dept also filtered.

  8. Very low selectivity:
       WHERE is_active = TRUE  (90% of rows are active)
       The planner correctly chooses Seq Scan.
       Partial index on inactive rows: WHERE is_active = FALSE
""")

# ══════════════════════════════════════════════════════════════
# 6. INDEX MAINTENANCE COSTS
# ══════════════════════════════════════════════════════════════
section("6. Index Maintenance — The Cost of Over-Indexing")

print("""
  Every index must be updated on INSERT, UPDATE, DELETE.
  An index write is random I/O into the B-tree + WAL (write-ahead log).

  Rule of thumb:
    OLTP write-heavy tables  → minimize indexes; keep only what queries need
    OLAP / reporting tables  → more indexes acceptable; low write rate

  Index bloat:
    Deleted rows leave "dead" entries in the index until VACUUM runs.
    Frequent UPDATE on indexed columns → bloated indexes.
    Check bloat: pgstattuple extension, or pg_stat_user_indexes.
    Fix: REINDEX CONCURRENTLY indexname;

  CREATE INDEX CONCURRENTLY (PostgreSQL):
    Builds index without locking the table for reads/writes.
    Takes longer, uses more resources, but production-safe.
    CREATE INDEX CONCURRENTLY idx_orders_cid ON orders(customer_id);

  DROP INDEX CONCURRENTLY:
    Similarly non-blocking.

  Unused indexes:
    SELECT * FROM pg_stat_user_indexes WHERE idx_scan = 0;
    An index with 0 scans since the last stats reset is a write overhead
    with no read benefit.  Drop it.
""")
