"""
09 — Advanced SQL Patterns
============================
Practical patterns that appear repeatedly in data engineering:
gaps and islands, pivoting, hierarchical data, temporal queries,
and JSON/array operations.

Run: uv run python 09_advanced_sql_patterns.py
"""

from _db_utils import section, subsection, connect, run, script

# ══════════════════════════════════════════════════════════════
# 1. GAPS AND ISLANDS
# ══════════════════════════════════════════════════════════════
section("1. Gaps and Islands")

print("""
  Islands: consecutive sequences of rows that "belong together".
  Gaps:    the missing values between islands.

  Classic technique: row_number trick
    For each row: island_id = value - ROW_NUMBER() OVER (ORDER BY value)
    Within a consecutive run, (value - rownumber) is constant.
    Rows with the same (value - rownumber) belong to the same island.
""")

conn = connect()
script(conn, """
CREATE TABLE user_sessions (
    user_id    INTEGER,
    login_date TEXT
);
INSERT INTO user_sessions VALUES
  (1,'2024-01-01'),(1,'2024-01-02'),(1,'2024-01-03'),
  (1,'2024-01-07'),(1,'2024-01-08'),
  (1,'2024-01-15'),
  (2,'2024-01-05'),(2,'2024-01-06');
""")

run(conn, """
WITH numbered AS (
    SELECT user_id, login_date,
           ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY login_date) AS rn
    FROM   user_sessions
),
islands AS (
    SELECT user_id, login_date,
           -- julianday converts date to a number for subtraction
           CAST(julianday(login_date) AS INTEGER) - rn AS island_id
    FROM   numbered
)
SELECT user_id,
       MIN(login_date) AS streak_start,
       MAX(login_date) AS streak_end,
       COUNT(*)        AS streak_length
FROM   islands
GROUP  BY user_id, island_id
ORDER  BY user_id, streak_start
""", label="Consecutive login streaks (islands)")

run(conn, """
WITH all_dates AS (
    -- generate full calendar for user 1
    WITH RECURSIVE d(dt, n) AS (
        SELECT '2024-01-01', 0
        UNION ALL SELECT date(dt, '+1 day'), n+1 FROM d WHERE n < 14
    )
    SELECT dt FROM d
),
presence AS (
    SELECT dt, EXISTS (
        SELECT 1 FROM user_sessions
        WHERE user_id = 1 AND login_date = dt
    ) AS logged_in
    FROM all_dates
)
SELECT dt AS gap_date
FROM   presence
WHERE  NOT logged_in
""", label="Gaps: days user 1 did NOT log in (Jan 1-15)")

# ══════════════════════════════════════════════════════════════
# 2. PIVOTING AND UNPIVOTING
# ══════════════════════════════════════════════════════════════
section("2. Pivoting")

script(conn, """
CREATE TABLE monthly_sales (
    rep   TEXT,
    month TEXT,
    amount REAL
);
INSERT INTO monthly_sales VALUES
  ('Alice','Jan',5000),('Alice','Feb',4500),('Alice','Mar',8200),
  ('Bob',  'Jan',3200),('Bob',  'Feb',6100),('Bob',  'Mar',4800),
  ('Carol','Jan',7800),('Carol','Feb',2900),('Carol','Mar',6600);
""")

subsection("Manual pivot via conditional aggregation")
run(conn, """
SELECT rep,
       SUM(CASE WHEN month='Jan' THEN amount ELSE 0 END) AS jan,
       SUM(CASE WHEN month='Feb' THEN amount ELSE 0 END) AS feb,
       SUM(CASE WHEN month='Mar' THEN amount ELSE 0 END) AS mar,
       SUM(amount) AS total
FROM   monthly_sales
GROUP  BY rep
ORDER  BY total DESC
""", label="Pivot: months as columns")

print("""
  PostgreSQL / Redshift have crosstab() (tablefunc extension) for dynamic pivots.
  Most modern BI tools (dbt, Looker) generate the CASE WHEN approach automatically.

  UNPIVOT (wide → long):
    A UNION ALL of one SELECT per column is the portable approach:
      SELECT rep, 'Jan' AS month, jan AS amount FROM pivoted
      UNION ALL
      SELECT rep, 'Feb', feb FROM pivoted
      ...
    PostgreSQL: unnest(ARRAY[jan,feb,mar]) with generate_subscripts
    SQL Server: UNPIVOT operator (non-standard)
""")

# ══════════════════════════════════════════════════════════════
# 3. RUNNING TOTALS, MOVING AVERAGES, PERIOD-OVER-PERIOD
# ══════════════════════════════════════════════════════════════
section("3. Time-Series Analytics Patterns")

script(conn, """
CREATE TABLE daily_revenue (
    sale_date TEXT PRIMARY KEY,
    revenue   REAL
);
INSERT INTO daily_revenue VALUES
  ('2024-01-01',1200),('2024-01-02',980),('2024-01-03',1540),
  ('2024-01-04',870), ('2024-01-05',2100),('2024-01-06',1650),
  ('2024-01-07',900), ('2024-01-08',1400),('2024-01-09',1800),
  ('2024-01-10',2200);
""")

run(conn, """
SELECT sale_date, revenue,
       SUM(revenue) OVER (ORDER BY sale_date
                          ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
                                        AS running_total,
       AVG(revenue) OVER (ORDER BY sale_date
                          ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
                                        AS moving_avg_3d,
       LAG(revenue, 7) OVER (ORDER BY sale_date) AS revenue_7d_ago,
       ROUND(100.0 * revenue / NULLIF(LAG(revenue,7) OVER (ORDER BY sale_date),0) - 100, 1)
                                        AS wow_pct_change
FROM   daily_revenue
ORDER  BY sale_date
""", label="Running total, 3-day MA, WoW % change")

# ══════════════════════════════════════════════════════════════
# 4. HIERARCHICAL DATA
# ══════════════════════════════════════════════════════════════
section("4. Hierarchical Data Storage Models")

print("""
  Storing trees in relational tables — four main patterns:

  ─────────────────────────────────────────────────────────────
  1. Adjacency List (most common, easy to implement)
     columns: id, parent_id
     + Simple writes (insert/move a node = update parent_id)
     - Querying arbitrary depth requires recursive CTE
     - Depth queries are slow without recursion support

  2. Path Enumeration (Materialized Path)
     columns: id, path TEXT  e.g. '/1/4/9/'
     + Ancestors: WHERE '/1/4/9/' LIKE path || '%'
     + Descendants: WHERE path LIKE '/1/4/%'
     + Fast reads with LIKE prefix index or ltree (PostgreSQL)
     - Insertions/moves must update all descendant paths

  3. Nested Sets (Preorder tree traversal)
     columns: id, lft INTEGER, rgt INTEGER
     Descendants: WHERE lft BETWEEN parent.lft AND parent.rgt
     + Extremely fast subtree reads (one range query)
     - Expensive inserts/moves: must renumber all lft/rgt values

  4. Closure Table (most flexible)
     columns: ancestor_id, descendant_id, depth
     Every ancestor-descendant pair is stored as a row.
     + All depths in one query; depth is explicit
     + Easy inserts/deletes
     - O(depth) extra rows per node; large for deep trees

  PostgreSQL ltree extension (best for production hierarchies):
    column type: ltree  (e.g., 'Engineering.Backend.Platform')
    Operators: @>  <@  ~  ?
    Indexed with GiST for fast subtree / ancestor queries.
""")

subsection("Adjacency list + recursive CTE demo")
script(conn, """
CREATE TABLE categories (
    id        INTEGER PRIMARY KEY,
    name      TEXT,
    parent_id INTEGER REFERENCES categories(id)
);
INSERT INTO categories VALUES
  (1,'Root',NULL),
  (2,'Electronics',1),(3,'Clothing',1),(4,'Books',1),
  (5,'Phones',2),(6,'Laptops',2),(7,'TVs',2),
  (8,'iPhone',5),(9,'Android',5),(10,'MacBook',6);
""")

run(conn, """
WITH RECURSIVE tree(id, name, parent_id, depth, path) AS (
    SELECT id, name, parent_id, 0, name
    FROM   categories WHERE parent_id IS NULL
    UNION ALL
    SELECT c.id, c.name, c.parent_id, t.depth+1, t.path||' > '||c.name
    FROM   categories c JOIN tree t ON c.parent_id = t.id
)
SELECT REPLACE('          ','     ','     ') || SUBSTR('                    ', 1, depth*2) || name AS hierarchy
FROM   tree ORDER BY path
""", label="Category tree traversal")

subsection("Find all ancestors of a node (closure table style with recursive CTE)")
run(conn, """
WITH RECURSIVE ancestors(id, name, parent_id) AS (
    SELECT id, name, parent_id FROM categories WHERE id = 10   -- MacBook
    UNION ALL
    SELECT c.id, c.name, c.parent_id FROM categories c
    JOIN ancestors a ON c.id = a.parent_id
)
SELECT name FROM ancestors ORDER BY id
""", label="All ancestors of MacBook (id=10)")

# ══════════════════════════════════════════════════════════════
# 5. JSON OPERATIONS (PostgreSQL JSONB)
# ══════════════════════════════════════════════════════════════
section("5. JSON / JSONB Operations (PostgreSQL)")

print("""
  PostgreSQL JSONB stores JSON in a binary format — parsed at insert,
  supports indexing and efficient field access.  JSON stores raw text.
  Almost always prefer JSONB.

  Field access:
    data->'key'           → returns JSON type (use for nesting)
    data->>'key'          → returns TEXT (use for final value comparison)
    data#>'{a,b,c}'       → nested path as JSON
    data#>>'{a,b,c}'      → nested path as TEXT

  Operators:
    @>   containment: does left contain right?
         WHERE tags @> '["python","sql"]'::jsonb
    <@   contained in
    ?    does key exist?
         WHERE metadata ? 'priority'
    ?|   any of the keys exist
    ?&   all keys exist
    ||   concatenate two JSONB objects
    -    delete key:  data - 'key'
    #-   delete path: data #- '{a,b}'

  Querying JSON arrays:
    SELECT * FROM events, jsonb_array_elements(data->'tags') AS tag
    WHERE  tag::text = '"python"'

  Indexing JSONB:
    GIN index for containment and key existence:
      CREATE INDEX ON products USING GIN (attributes);
    B-tree on extracted path (functional index):
      CREATE INDEX ON orders ((metadata->>'status'));

  jsonb_build_object / jsonb_agg / json_agg:
    SELECT jsonb_build_object('name', name, 'salary', salary) FROM employees;
    SELECT jsonb_agg(jsonb_build_object('id',id,'name',name)) FROM employees;

  jsonb_each / jsonb_object_keys:
    Expand JSONB keys as rows — useful for dynamic attribute inspection.

  SQLite JSON support (json1 extension, enabled by default):
    json_extract(col, '$.key')     → field value
    json_each(col)                 → table-valued function
    json_array_length(col, '$.arr') → array size
""")

script(conn, """
CREATE TABLE products (
    id         INTEGER PRIMARY KEY,
    name       TEXT,
    attributes TEXT   -- JSON stored as TEXT in SQLite
);
INSERT INTO products VALUES
  (1,'Widget', '{"color":"red","weight":1.2,"tags":["sale","popular"]}'),
  (2,'Gadget', '{"color":"blue","weight":0.8,"tags":["new"]}'),
  (3,'Doohick','{"color":"red","weight":2.5,"tags":["sale","heavy"]}');
""")

run(conn, """
SELECT id, name,
       json_extract(attributes,'$.color')  AS color,
       json_extract(attributes,'$.weight') AS weight,
       json_array_length(attributes,'$.tags') AS num_tags
FROM products
WHERE json_extract(attributes,'$.color') = 'red'
""", label="SQLite JSON: filter by JSON field")

# ══════════════════════════════════════════════════════════════
# 6. TEMPORAL / BITEMPORAL PATTERNS
# ══════════════════════════════════════════════════════════════
section("6. Temporal & Bitemporal Modeling")

print("""
  Valid time  : when the fact was true in the real world
  Transaction time : when the fact was recorded in the database

  Bitemporal table tracks BOTH:
    CREATE TABLE employee_salary (
        emp_id          INTEGER,
        salary          REAL,
        valid_from      DATE,   -- when salary was effective in reality
        valid_to        DATE,   -- NULL = still valid in reality
        recorded_at     TIMESTAMPTZ DEFAULT NOW(),  -- when we wrote this row
        deleted_at      TIMESTAMPTZ                 -- when we "deleted" in DB
    );

  Common queries:
    "What was Alice's salary on March 1, 2023 (real world)?"
      WHERE emp_id = 1 AND valid_from <= '2023-03-01' AND (valid_to IS NULL OR valid_to > '2023-03-01')

    "What did our DB say Alice's salary was, as of April 1, 2023?"
      WHERE emp_id = 1 AND recorded_at <= '2023-04-01' AND deleted_at IS NULL

  PostgreSQL tstzrange type:
    during TSTZRANGE = '[2024-01-01,2024-06-01)'  (closed-open interval)
    EXCLUDE USING GIST (emp_id WITH =, during WITH &&)  -- no overlapping ranges

  SQL:2011 introduced temporal table syntax (supported by Oracle, DB2, MariaDB).
  PostgreSQL partial support via extensions.
""")
