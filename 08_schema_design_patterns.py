"""
08 — Schema Design Patterns
=============================
OLTP schemas optimize for writes and integrity.  OLAP schemas optimize for
reads across large fact sets.  This file covers dimensional modeling,
Slowly Changing Dimensions, partitioning, sharding, and common design
patterns for data engineering pipelines.

Run: uv run python 08_schema_design_patterns.py
"""

from _db_utils import section, subsection, connect, run, script

# ══════════════════════════════════════════════════════════════
# 1. OLTP vs OLAP SCHEMA DESIGN
# ══════════════════════════════════════════════════════════════
section("1. OLTP vs OLAP Schema Design")

print("""
  OLTP (Online Transaction Processing)
    Goal      : fast single-row reads and writes, strong consistency
    Workload  : thousands of small transactions per second
    Normalization: 3NF / BCNF — minimize redundancy, fast writes
    Indexes   : few, targeted, on FK and search columns
    Row size  : narrow (fewer columns per table)
    Examples  : order management, user accounts, inventory

  OLAP (Online Analytical Processing)
    Goal      : fast aggregation and scanning over millions/billions of rows
    Workload  : few but complex, wide queries (full scans, many joins)
    Normalization: intentionally denormalized — fewer joins at query time
    Indexes   : columnar storage or clustered on partition key
    Row size  : wide fact table (pre-joined dimensions)
    Examples  : data warehouse, BI dashboards, ML feature stores

  Hybrid: HTAP (Hybrid Transactional/Analytical Processing)
    Systems like TiDB, CockroachDB, SingleStore aim to serve both workloads.
    Common engineering approach: OLTP source → CDC → OLAP sink (separate DB).
""")

# ══════════════════════════════════════════════════════════════
# 2. STAR SCHEMA
# ══════════════════════════════════════════════════════════════
section("2. Star Schema")

print("""
  Structure:
    Fact table    : large, narrow, contains foreign keys to dimensions and
                    numeric measures (amount, quantity, duration).
                    Grain: one row per business event (one sale, one click).
    Dimension tables : small-to-medium, descriptive attributes.
                    Denormalized internally (all attributes flat in one table).

    fact_sales
      ├── dim_date     (date_key → day, week, month, quarter, year, is_holiday)
      ├── dim_customer (customer_key → name, city, segment, age_band)
      ├── dim_product  (product_key → sku, name, category, brand, cost)
      └── dim_store    (store_key → store_id, city, region, manager)

  Advantages:
    Queries join one fact table to one or more dimensions — simple patterns.
    Dimensions are fully denormalized → no further joins needed.
    Aggregations are fast: columnar storage + partition pruning on dim keys.

  Disadvantages:
    Duplicate data in dimension tables (city repeated for every customer there).
    Schema changes (new dimension attribute) require ALTER + reload.
""")

conn = connect()
script(conn, """
CREATE TABLE dim_date (
    date_key  INTEGER PRIMARY KEY,   -- YYYYMMDD integer surrogate
    date_val  TEXT,
    year      INTEGER,
    quarter   INTEGER,
    month     INTEGER,
    month_name TEXT,
    is_weekend INTEGER
);
CREATE TABLE dim_customer (
    customer_key INTEGER PRIMARY KEY,
    customer_id  INTEGER,
    name         TEXT,
    city         TEXT,
    segment      TEXT
);
CREATE TABLE dim_product (
    product_key INTEGER PRIMARY KEY,
    sku         TEXT,
    name        TEXT,
    category    TEXT,
    unit_cost   REAL
);
CREATE TABLE fact_sales (
    sale_id      INTEGER PRIMARY KEY,
    date_key     INTEGER REFERENCES dim_date(date_key),
    customer_key INTEGER REFERENCES dim_customer(customer_key),
    product_key  INTEGER REFERENCES dim_product(product_key),
    quantity     INTEGER,
    unit_price   REAL,
    total_amount REAL
);

INSERT INTO dim_date VALUES (20240101,'2024-01-01',2024,1,1,'January',0),
                             (20240115,'2024-01-15',2024,1,1,'January',0),
                             (20240201,'2024-02-01',2024,1,2,'February',0);
INSERT INTO dim_customer VALUES (1,101,'Alice','NYC','Premium'),
                                 (2,102,'Bob','LA','Standard'),
                                 (3,103,'Carol','NYC','Premium');
INSERT INTO dim_product VALUES (1,'W-001','Widget','Hardware',5.00),
                                (2,'G-001','Gadget','Electronics',15.00);
INSERT INTO fact_sales VALUES
  (1, 20240101, 1, 1, 3, 10.00, 30.00),
  (2, 20240115, 2, 2, 1, 25.00, 25.00),
  (3, 20240201, 1, 2, 2, 25.00, 50.00),
  (4, 20240201, 3, 1, 5, 10.00, 50.00);
""")

run(conn, """
SELECT d.month_name, c.segment, p.category,
       SUM(f.total_amount) AS revenue,
       SUM(f.quantity)     AS units
FROM   fact_sales   f
JOIN   dim_date     d ON f.date_key     = d.date_key
JOIN   dim_customer c ON f.customer_key = c.customer_key
JOIN   dim_product  p ON f.product_key  = p.product_key
GROUP  BY d.month_name, c.segment, p.category
ORDER  BY revenue DESC
""", label="Star schema query: revenue by month/segment/category")

# ══════════════════════════════════════════════════════════════
# 3. SNOWFLAKE SCHEMA
# ══════════════════════════════════════════════════════════════
section("3. Snowflake Schema")

print("""
  Snowflake schema normalizes dimension tables:
    dim_customer → dim_city → dim_region → dim_country
    dim_product  → dim_category → dim_department

  Advantages:
    Less storage redundancy in dimension tables.
    Easier to update a dimension hierarchy (change one city row).

  Disadvantages:
    More joins at query time → slower on large fact tables.
    Columnar stores (Redshift, BigQuery, Snowflake) negate the storage savings.

  Modern practice:
    Data warehouses on columnar engines → star schema preferred.
    Storage is cheap; join cost is the bottleneck.
    Snowflake is more useful in OLTP or when dimension tables are huge.
""")

# ══════════════════════════════════════════════════════════════
# 4. SLOWLY CHANGING DIMENSIONS (SCD)
# ══════════════════════════════════════════════════════════════
section("4. Slowly Changing Dimensions (SCD)")

print("""
  A dimension attribute changes over time (customer moves city, product
  changes category).  How do you handle historical queries?

  SCD Type 0 — Retain original
    Never update. The original value is preserved forever.
    Use when: original value is what matters (date of birth, join date).

  SCD Type 1 — Overwrite
    Simply update the dimension row. No history kept.
    Historical facts will be associated with the new attribute value.
    Use when: history is not needed, or the change was a data quality fix.

  SCD Type 2 — Add new row (most common in data warehousing)
    Insert a new row for each change. Track validity period.
    Columns: surrogate_key (new PK), natural_key, ...attributes...,
             valid_from DATE, valid_to DATE (NULL = current),
             is_current BOOLEAN
    Fact tables always FK to surrogate_key → point-in-time correct.
    Use when: full history is required.
""")

conn2 = connect()
script(conn2, """
CREATE TABLE dim_customer_scd2 (
    customer_key INTEGER PRIMARY KEY,  -- surrogate
    customer_id  INTEGER,              -- natural key (stable)
    name         TEXT,
    city         TEXT,
    segment      TEXT,
    valid_from   TEXT,
    valid_to     TEXT,                 -- NULL means currently active
    is_current   INTEGER DEFAULT 1
);
INSERT INTO dim_customer_scd2 VALUES
  (1, 101, 'Alice', 'NYC',    'Premium',  '2020-01-01', '2023-05-31', 0),
  (2, 101, 'Alice', 'Boston', 'Premium',  '2023-06-01', NULL,         1),
  (3, 102, 'Bob',   'LA',     'Standard', '2021-03-15', NULL,         1);
""")

run(conn2, "SELECT * FROM dim_customer_scd2 ORDER BY customer_id, valid_from",
    label="SCD Type 2: Alice moved from NYC to Boston")

print("""
  Query point-in-time history with SCD2:
    SELECT c.city, SUM(f.amount)
    FROM   fact_sales f
    JOIN   dim_customer_scd2 c
        ON f.customer_key = c.customer_key   -- surrogate key join
    WHERE  c.customer_id = 101
    GROUP  BY c.city;

  SCD Type 3 — Add a column for previous value
    Columns: name, prev_name, city, prev_city, ...
    Limited: only stores ONE prior value.
    Use when: "what was it before the last change?" is the only question.

  SCD Type 4 — History table
    Keep current dimension separate; maintain a history table for changes.
    dim_customer (current only) + dim_customer_history (all versions).
    Better for high-change dimensions.

  SCD Type 6 (hybrid 1+2+3):
    Add is_current / valid_from / valid_to (Type 2) PLUS
    current_* columns on historical rows (Type 1 overlay for easy current lookup).
""")

# ══════════════════════════════════════════════════════════════
# 5. TABLE PARTITIONING
# ══════════════════════════════════════════════════════════════
section("5. Table Partitioning")

print("""
  Partitioning splits a logical table into physical sub-tables (partitions).
  The query planner routes queries to only relevant partitions (partition pruning).

  Range Partitioning  (most common for time-series)
    CREATE TABLE events (id BIGINT, ts TIMESTAMP, data TEXT)
    PARTITION BY RANGE (ts);
    CREATE TABLE events_2024_q1 PARTITION OF events
        FOR VALUES FROM ('2024-01-01') TO ('2024-04-01');

  List Partitioning  (for low-cardinality enumerations)
    PARTITION BY LIST (region);
    CREATE TABLE orders_us  PARTITION OF orders FOR VALUES IN ('US');
    CREATE TABLE orders_eu  PARTITION OF orders FOR VALUES IN ('EU','UK');

  Hash Partitioning  (for even distribution, no natural range)
    PARTITION BY HASH (customer_id);
    CREATE TABLE orders_p0 PARTITION OF orders FOR VALUES WITH (MODULUS 4, REMAINDER 0);
    ...

  Benefits:
    Partition pruning eliminates irrelevant partitions from scans.
    Faster queries: WHERE ts >= '2024-01-01' scans only 2024 partitions.
    Faster maintenance: DROP TABLE events_2020 vs DELETE millions of rows.
    Parallel vacuum: each partition can be vacuumed independently.
    Partition-wise joins/aggregates (PostgreSQL can parallelize per partition).

  Gotchas:
    PK / UNIQUE constraints must include the partition key.
    FK into a partitioned table requires an index on each partition.
    Partition key updates physically move the row between partitions (costly).
    Cross-partition queries (no partition pruning) can be slower than unpartitioned.

  PostgreSQL declarative partitioning is available from PG10.
  Sub-partitioning: partition by year, sub-partition by region.
""")

# ══════════════════════════════════════════════════════════════
# 6. SHARDING
# ══════════════════════════════════════════════════════════════
section("6. Sharding")

print("""
  Partitioning splits data across multiple files on ONE machine.
  Sharding splits data across MULTIPLE machines (horizontal scaling).

  Shard key selection is critical and mostly irreversible:
    Good: high cardinality, evenly distributed, part of most queries.
    Bad : monotonically increasing (hot shard), user-visible (hard to change).

  Sharding strategies:
    Range sharding     : shard by range of key value
      + Natural for time-series (each shard covers a time window)
      - Hot shards if writes cluster at the current range end

    Hash sharding      : shard = hash(key) % num_shards
      + Even distribution
      - Range queries span all shards (scatter-gather)

    Directory sharding : central lookup table maps key → shard
      + Flexible, re-sharding is updating the directory
      - Directory is a bottleneck and single point of failure

  Cross-shard operations:
    JOINs across shards require scatter-gather → expensive
    Distributed transactions (2PC) are complex and slow
    Design around co-location: put all data for one tenant on one shard

  Trade-offs:
    Sharding adds operational complexity (routing, resharding, cross-shard queries).
    Try vertical scaling and partitioning first.
    Cloud-native databases (AlloyDB, CockroachDB, Spanner) manage sharding
    transparently.
""")

# ══════════════════════════════════════════════════════════════
# 7. COMMON TABLE DESIGN PATTERNS
# ══════════════════════════════════════════════════════════════
section("7. Common Table Design Patterns")

print("""
  Soft Delete
    Instead of DELETE: add deleted_at TIMESTAMP (NULL = active).
    Queries add WHERE deleted_at IS NULL.
    Risk: easy to forget; use a view or row-level security to hide deleted rows.
    Alternative: move deleted rows to an archive table.

  Audit Trail (temporal tables)
    Every mutation is recorded:
      Option A: separate audit_log table with (table_name, row_id, change_type,
                old_data JSONB, new_data JSONB, changed_by, changed_at)
      Option B: SQL:2011 temporal tables (system-time columns, managed by DB)
                PostgreSQL: temporal_tables extension or manual valid_from/valid_to

  EAV (Entity-Attribute-Value) — generally an anti-pattern
    (entity_id, attribute_name, attribute_value) stores dynamic schemas.
    Problems: type safety lost, aggregations require pivoting, terrible performance.
    Better alternatives: JSONB column, or a proper normalized schema.

  Polymorphic associations
    single_table_inheritance: all subtypes in one table, type discriminator column
    class_table_inheritance: shared base table + per-type extension tables
    concrete_table_inheritance: fully separate table per subtype

  Event Sourcing
    Never UPDATE; only INSERT events.  Current state = replay of all events.
    Naturally immutable and auditable.  Requires event log compaction for performance.
    Use with CQRS (Command/Query Responsibility Segregation): write path appends events,
    read path maintains projected materialized views.
""")
