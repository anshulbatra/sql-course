"""
11 — SQL for Data Pipelines
=============================
Data engineers spend more time moving and transforming data than writing
ad-hoc queries.  This file covers the SQL patterns at the heart of ETL/ELT
pipelines: UPSERT / MERGE, bulk loading, idempotent writes, incremental
processing, and CDC (Change Data Capture).

Run: uv run python 11_sql_for_data_pipelines.py
"""

from _db_utils import section, subsection, connect, run, script

# ══════════════════════════════════════════════════════════════
# 1. INSERT ON CONFLICT (UPSERT) — PostgreSQL & SQLite
# ══════════════════════════════════════════════════════════════
section("1. INSERT ON CONFLICT — UPSERT")

print("""
  A classic pipeline problem: you receive a batch of rows that may already
  exist in the target table.  You want to insert new rows and update
  existing ones atomically, without a separate SELECT-then-INSERT-or-UPDATE.

  PostgreSQL / SQLite syntax:
    INSERT INTO table (cols...)
    VALUES (...)
    ON CONFLICT (conflict_target)
    DO UPDATE SET col = EXCLUDED.col, ...
    -- or --
    DO NOTHING;

  EXCLUDED is a pseudo-table referencing the row that would have been inserted.
  conflict_target must be a UNIQUE constraint or PRIMARY KEY.
""")

conn = connect()
script(conn, """
CREATE TABLE dim_customer (
    customer_id  INTEGER PRIMARY KEY,
    name         TEXT    NOT NULL,
    email        TEXT    UNIQUE,
    tier         TEXT    DEFAULT 'standard',
    updated_at   TEXT
);
INSERT INTO dim_customer VALUES
  (1, 'Alice', 'alice@co.com', 'premium', '2024-01-01'),
  (2, 'Bob',   'bob@co.com',   'standard','2024-01-01');
""")

run(conn, "SELECT * FROM dim_customer", label="initial state")

script(conn, """
INSERT INTO dim_customer (customer_id, name, email, tier, updated_at)
VALUES
  (1, 'Alice Smith', 'alice@co.com', 'vip',      '2024-06-01'),  -- update
  (3, 'Carol',       'carol@co.com', 'standard', '2024-06-01')   -- insert
ON CONFLICT (customer_id)
DO UPDATE SET
    name       = EXCLUDED.name,
    tier       = EXCLUDED.tier,
    updated_at = EXCLUDED.updated_at
-- only update if something actually changed (avoid pointless writes)
WHERE  dim_customer.tier       IS NOT EXCLUDED.tier
    OR dim_customer.name       IS NOT EXCLUDED.name;
""")

run(conn, "SELECT * FROM dim_customer ORDER BY customer_id",
    label="after upsert: Alice promoted to vip, Carol inserted, Bob unchanged")

subsection("DO NOTHING — idempotent insert (skip duplicates silently)")
script(conn, """
INSERT INTO dim_customer (customer_id, name, email, tier, updated_at)
VALUES (1,'Alice','alice@co.com','vip','2024-06-01')
ON CONFLICT (customer_id) DO NOTHING;
""")
run(conn, "SELECT * FROM dim_customer WHERE customer_id=1", label="DO NOTHING: no change, no error")

print("""
  ON CONFLICT DO NOTHING is the idempotent insert pattern:
    Safe to re-run the same data without failure.
    Useful for loading reference/lookup tables where duplicates are expected.

  Multiple conflict targets: not directly supported — model with
  ON CONFLICT ON CONSTRAINT constraint_name DO UPDATE ...
""")

# ══════════════════════════════════════════════════════════════
# 2. MERGE STATEMENT (SQL:2003)
# ══════════════════════════════════════════════════════════════
section("2. MERGE — Match, Insert, Update, Delete in One Statement")

print("""
  MERGE is the standard SQL way to synchronize a target table with a source.
  Supported by: PostgreSQL 15+, SQL Server, Oracle, BigQuery, Snowflake.
  SQLite does NOT support MERGE — use INSERT ON CONFLICT instead.

  Syntax:
    MERGE INTO target AS t
    USING source AS s
    ON    t.id = s.id

    WHEN MATCHED AND s.deleted = TRUE THEN
        DELETE

    WHEN MATCHED THEN
        UPDATE SET t.name = s.name, t.updated_at = NOW()

    WHEN NOT MATCHED BY TARGET THEN
        INSERT (id, name, updated_at) VALUES (s.id, s.name, NOW())

    WHEN NOT MATCHED BY SOURCE THEN  -- PostgreSQL 17+, SQL Server
        DELETE;  -- rows in target that are no longer in source

  MERGE is the natural expression of SCD Type 1 and Type 2 loads in SQL.

  SCD Type 1 with MERGE (overwrite):
    WHEN MATCHED AND (t.tier != s.tier OR t.email != s.email) THEN
        UPDATE SET t.tier = s.tier, t.email = s.email, t.updated_at = NOW()
    WHEN NOT MATCHED THEN
        INSERT (customer_id, name, email, tier, updated_at)
        VALUES (s.customer_id, s.name, s.email, s.tier, NOW());

  SCD Type 2 with MERGE (add new version):
    Step 1: MERGE to expire old rows (set valid_to = NOW(), is_current = FALSE)
            WHEN MATCHED AND (old values differ) THEN UPDATE valid_to = NOW()
    Step 2: INSERT new versions for all changed rows
    Note: PostgreSQL MERGE does not support "insert + update the same key in
    one statement" — use CTEs or two separate statements for Type 2.

  Warning — MERGE gotchas:
    Non-determinism: if the source has duplicate keys matching the same target
    row, the result is undefined (SQL standard leaves it implementation-specific).
    Always deduplicate the source before MERGE.
    SQL Server's MERGE has known correctness bugs — prefer explicit
    UPDATE + INSERT in SQL Server.
""")

# ══════════════════════════════════════════════════════════════
# 3. BULK LOADING — COPY
# ══════════════════════════════════════════════════════════════
section("3. Bulk Loading with COPY")

print("""
  For loading large files, COPY is orders of magnitude faster than INSERT.

  PostgreSQL COPY:
    -- Load from a CSV file (server-side path):
    COPY orders (id, customer_id, amount, order_date)
    FROM '/data/orders_2024.csv'
    WITH (FORMAT CSV, HEADER TRUE, DELIMITER ',', NULL '\\N');

    -- Client-side copy (psql \\copy or libpq):
    \\copy orders FROM 'local_file.csv' WITH CSV HEADER

    -- Unload to CSV:
    COPY (SELECT * FROM orders WHERE order_date >= '2024-01-01')
    TO '/tmp/orders_export.csv'
    WITH (FORMAT CSV, HEADER TRUE);

  Performance tips for bulk loads:
    1. DROP indexes before load, recreate after.
       CREATE INDEX is faster on fully loaded data than incremental inserts.
    2. Disable triggers and FK checks during load if safe:
         SET session_replication_role = 'replica';  -- disables triggers & FK
    3. Use UNLOGGED TABLE for staging (no WAL writes → 2-10x faster):
         CREATE UNLOGGED TABLE staging_orders (LIKE orders);
         COPY staging_orders FROM '/data/...';
         INSERT INTO orders SELECT * FROM staging_orders ON CONFLICT DO NOTHING;
         DROP TABLE staging_orders;
    4. Increase checkpoint_completion_target and max_wal_size for the session.
    5. COPY in binary format is faster than CSV for large numeric data.

  SQLite equivalent: .import command in the CLI, or use Python sqlite3:
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?)", rows)
    conn.commit()
  Python's executemany with a list batches the inserts efficiently.
""")

# ══════════════════════════════════════════════════════════════
# 4. IDEMPOTENT PIPELINE PATTERNS
# ══════════════════════════════════════════════════════════════
section("4. Idempotent Pipeline Patterns")

print("""
  An idempotent pipeline can be run multiple times with the same result.
  Critical for fault-tolerant systems where retries are common.

  Pattern 1 — Truncate and reload (full refresh)
    Safe when: source is small enough to reload completely.
    BEGIN;
    TRUNCATE staging_orders;
    COPY staging_orders FROM '/data/today.csv' WITH CSV HEADER;
    TRUNCATE orders;                           -- or DELETE WHERE date = today
    INSERT INTO orders SELECT * FROM staging_orders;
    COMMIT;
    Advantage: simple, always consistent.
    Disadvantage: not suitable for tables > a few GB.

  Pattern 2 — Incremental merge (partition replacement)
    Delete the target partition, then reload it:
    BEGIN;
    DELETE FROM orders WHERE order_date >= '2024-06-01'
                         AND order_date <  '2024-07-01';
    INSERT INTO orders SELECT * FROM staging WHERE ...;
    COMMIT;
    Idempotent: running twice deletes and reloads the same partition.

  Pattern 3 — INSERT ON CONFLICT DO UPDATE (row-level idempotence)
    Any row can be re-processed any number of times.
    Requires a natural key or surrogate key that is stable across runs.
    Best for: dimension tables, slowly changing data.

  Pattern 4 — Watermark / high-water-mark
    Track the last successfully processed record:
    CREATE TABLE pipeline_state (pipeline_id TEXT PRIMARY KEY, last_processed_at TIMESTAMPTZ);
    SELECT last_processed_at FROM pipeline_state WHERE pipeline_id = 'orders_etl';
    -- load records WHERE created_at > last_processed_at
    UPDATE pipeline_state SET last_processed_at = NOW() WHERE pipeline_id = 'orders_etl';
    Risk: if the job crashes after loading but before updating the watermark
    → duplicate processing.  Use exactly-once semantics by wrapping both
    in one transaction.
""")

# ══════════════════════════════════════════════════════════════
# 5. INCREMENTAL PATTERNS IN SQL
# ══════════════════════════════════════════════════════════════
section("5. Incremental Processing Patterns")

conn2 = connect()
script(conn2, """
CREATE TABLE events (
    event_id   INTEGER PRIMARY KEY,
    user_id    INTEGER,
    event_type TEXT,
    created_at TEXT
);
CREATE TABLE user_event_counts (
    user_id     INTEGER PRIMARY KEY,
    total_count INTEGER DEFAULT 0,
    last_updated TEXT
);
INSERT INTO events VALUES
  (1,10,'click','2024-01-01 10:00'),
  (2,10,'view', '2024-01-01 10:05'),
  (3,11,'click','2024-01-01 11:00'),
  (4,10,'click','2024-01-02 09:00');
""")

subsection("Incremental aggregation with UPSERT")
script(conn2, """
-- Simulate loading events up to Jan 1
INSERT INTO user_event_counts (user_id, total_count, last_updated)
SELECT user_id, COUNT(*), MAX(created_at)
FROM   events
WHERE  created_at < '2024-01-02'
GROUP  BY user_id
ON CONFLICT (user_id)
DO UPDATE SET
    total_count  = user_event_counts.total_count + EXCLUDED.total_count,
    last_updated = EXCLUDED.last_updated;
""")
run(conn2, "SELECT * FROM user_event_counts", label="after day 1 load")

script(conn2, """
-- Now load only new events (Jan 2 onwards)
INSERT INTO user_event_counts (user_id, total_count, last_updated)
SELECT user_id, COUNT(*), MAX(created_at)
FROM   events
WHERE  created_at >= '2024-01-02'
GROUP  BY user_id
ON CONFLICT (user_id)
DO UPDATE SET
    total_count  = user_event_counts.total_count + EXCLUDED.total_count,
    last_updated = EXCLUDED.last_updated;
""")
run(conn2, "SELECT * FROM user_event_counts", label="after day 2 incremental load")

# ══════════════════════════════════════════════════════════════
# 6. CHANGE DATA CAPTURE (CDC) CONCEPTS
# ══════════════════════════════════════════════════════════════
section("6. Change Data Capture (CDC)")

print("""
  CDC captures every INSERT / UPDATE / DELETE on a source table and streams
  the changes downstream — enabling real-time data pipelines.

  CDC approaches:
  ───────────────
  1. Timestamp-based (polling)
     Query: WHERE updated_at > last_watermark
     + Simple, no extra DB features needed
     - Misses hard DELETEs (deleted rows have no updated_at)
     - Latency = polling interval
     - updated_at must exist and be reliably set

  2. Trigger-based
     Write triggers log every DML into an audit / change table:
       CREATE TABLE changes (op CHAR(1), ts TIMESTAMPTZ, row_data JSONB);
       CREATE TRIGGER capture_orders AFTER INSERT OR UPDATE OR DELETE ON orders
       FOR EACH ROW EXECUTE FUNCTION log_change();
     + Captures deletes; works on any column
     - Adds write overhead on the source table (~10-30% throughput hit)
     - Complex to maintain across schema changes

  3. WAL (Write-Ahead Log) streaming — PostgreSQL logical replication
     Read changes directly from the WAL without touching the source table.
     Zero overhead on the source (the WAL is written anyway for durability).
     Tools: Debezium (Kafka Connector), pgoutput, wal2json, logical_repl

     Setup:
       wal_level = logical  (postgresql.conf)
       CREATE PUBLICATION mypub FOR TABLE orders, customers;
       -- on the consumer side:
       CREATE SUBSCRIPTION mysub CONNECTION '...' PUBLICATION mypub;

     Debezium emits events like:
       { "op": "u", "before": {old row}, "after": {new row}, "ts_ms": ... }
     op: "c"=create, "u"=update, "d"=delete, "r"=read (snapshot)

  CDC pipeline architecture (common):
    PostgreSQL → Debezium → Kafka → Flink/Spark/dbt → Data Warehouse
    Source DB  → WAL      → queue → stream processor → OLAP sink

  Downstream patterns for CDC events:
    Apply-log  : replay each event onto the target table (MERGE or UPSERT + DELETE)
    Append-only: write every event as a new row; query latest with window functions
    Compaction : periodically compact append-only log into current-state snapshot
""")

# ══════════════════════════════════════════════════════════════
# 7. STAGING → PRODUCTION LOAD PATTERN
# ══════════════════════════════════════════════════════════════
section("7. Staging → Production Load Pattern")

conn3 = connect()
script(conn3, """
CREATE TABLE products (
    sku         TEXT PRIMARY KEY,
    name        TEXT,
    price       REAL,
    category    TEXT,
    updated_at  TEXT
);
CREATE TABLE products_staging (
    sku         TEXT,
    name        TEXT,
    price       REAL,
    category    TEXT,
    updated_at  TEXT,
    _is_delete  INTEGER DEFAULT 0   -- CDC delete flag
);
INSERT INTO products VALUES
  ('W-001','Widget',9.99,'Hardware','2024-01-01'),
  ('G-001','Gadget',24.99,'Electronics','2024-01-01'),
  ('D-001','Doohick',4.99,'Hardware','2024-01-01');
-- Staging: price update, new product, one delete
INSERT INTO products_staging VALUES
  ('W-001','Widget',11.99,'Hardware','2024-06-01', 0),   -- price up
  ('X-001','Xtra',  19.99,'Electronics','2024-06-01', 0), -- new
  ('D-001','Doohick',4.99,'Hardware','2024-06-01', 1);    -- deleted
""")

run(conn3, "SELECT * FROM products ORDER BY sku", label="production before load")

# Apply deletes first, then upsert
script(conn3, """
-- Step 1: apply deletes from staging
DELETE FROM products
WHERE sku IN (SELECT sku FROM products_staging WHERE _is_delete = 1);

-- Step 2: upsert updates and inserts
INSERT INTO products (sku, name, price, category, updated_at)
SELECT sku, name, price, category, updated_at
FROM   products_staging
WHERE  _is_delete = 0
ON CONFLICT (sku)
DO UPDATE SET
    name       = EXCLUDED.name,
    price      = EXCLUDED.price,
    category   = EXCLUDED.category,
    updated_at = EXCLUDED.updated_at;
""")

run(conn3, "SELECT * FROM products ORDER BY sku",
    label="production after: Widget repriced, Xtra added, Doohick deleted")

print("""
  Best practices for staging-to-prod loads:
    1. Load raw data into a staging table first (no constraints).
    2. Validate / deduplicate in staging before touching production.
    3. Wrap the apply step in a transaction for atomicity.
    4. Log row counts at each step for observability.
    5. Keep staging data for a window (e.g., 7 days) for debugging.
    6. Use UNLOGGED tables for staging to skip WAL overhead.
""")
