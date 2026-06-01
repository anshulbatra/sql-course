"""
05 — CTEs, Recursive Queries & Subquery Patterns
==================================================
CTEs (Common Table Expressions) are the clearest way to structure complex
queries.  Recursive CTEs unlock tree traversal and sequence generation
without procedural code.  This file also covers correlated subqueries,
EXISTS vs IN trade-offs, and LATERAL joins.

Run: uv run python 05_ctes_subqueries.py
"""

from _db_utils import section, subsection, connect, run, script

conn = connect()
script(conn, """
CREATE TABLE employees (
    emp_id     INTEGER PRIMARY KEY,
    name       TEXT,
    dept       TEXT,
    salary     REAL,
    manager_id INTEGER REFERENCES employees(emp_id)
);
CREATE TABLE orders (
    order_id    INTEGER PRIMARY KEY,
    customer_id INTEGER,
    order_date  TEXT,
    amount      REAL
);
CREATE TABLE order_items (
    item_id   INTEGER PRIMARY KEY,
    order_id  INTEGER REFERENCES orders(order_id),
    product   TEXT,
    qty       INTEGER,
    unit_price REAL
);

INSERT INTO employees VALUES
  (1,'Alice','Eng',120000,NULL),
  (2,'Bob','Eng',110000,1),
  (3,'Carol','Eng',95000,1),
  (4,'Dave','Marketing',80000,NULL),
  (5,'Eve','Marketing',75000,4),
  (6,'Frank','Eng',88000,2),
  (7,'Grace','Eng',72000,2);

INSERT INTO orders VALUES
  (101, 1, '2024-01-10', 450.00),
  (102, 1, '2024-02-15', 820.00),
  (103, 2, '2024-01-20', 130.00),
  (104, 3, '2024-03-05', 670.00),
  (105, 2, '2024-03-18', 990.00),
  (106, 4, '2024-04-01', 210.00);

INSERT INTO order_items VALUES
  (1, 101, 'Widget',  2, 100.00),
  (2, 101, 'Gadget',  1, 250.00),
  (3, 102, 'Widget',  5, 100.00),
  (4, 102, 'Doohick', 1, 320.00),
  (5, 103, 'Gadget',  1, 130.00),
  (6, 104, 'Widget',  3, 100.00),
  (7, 104, 'Gadget',  2, 250.00),
  (8, 105, 'Doohick', 3, 320.00);
""")

# ══════════════════════════════════════════════════════════════
# 1. SIMPLE CTE
# ══════════════════════════════════════════════════════════════
section("1. Simple CTE (WITH clause)")

print("""
  WITH cte_name AS (
      SELECT ...
  )
  SELECT ... FROM cte_name;

  CTEs are named subqueries at the top of a statement.
  They improve readability by naming intermediate steps.
  In PostgreSQL a CTE is an "optimization fence" by default (pre-PG12):
    the planner cannot push predicates through it.
  PG12+ added AS [NOT] MATERIALIZED to control this.
    WITH cte AS NOT MATERIALIZED (...)  ← allow inlining (default in PG12+)
    WITH cte AS MATERIALIZED (...)      ← force separate execution
""")

run(conn, """
WITH dept_stats AS (
    SELECT dept,
           COUNT(*)       AS headcount,
           AVG(salary)    AS avg_salary,
           SUM(salary)    AS total_payroll
    FROM   employees
    GROUP  BY dept
),
high_value_depts AS (
    SELECT dept FROM dept_stats WHERE avg_salary > 90000
)
SELECT e.name, e.dept, e.salary,
       ds.avg_salary AS dept_avg
FROM   employees e
JOIN   dept_stats       ds  ON e.dept = ds.dept
JOIN   high_value_depts hvd ON e.dept = hvd.dept
ORDER  BY e.dept, e.salary DESC
""", label="Chained CTEs: dept_stats → high_value_depts → final")

# ══════════════════════════════════════════════════════════════
# 2. CTE vs SUBQUERY vs TEMP TABLE
# ══════════════════════════════════════════════════════════════
section("2. CTE vs Subquery vs Temp Table")

print("""
  Derived table (inline subquery in FROM):
    SELECT * FROM (SELECT dept, AVG(salary) FROM employees GROUP BY dept) t
    → anonymous, can only be referenced once, nests poorly

  CTE:
    → named, referenced multiple times in the same query, reads top-down
    → same query plan as an inlined subquery in most modern optimizers
    → can be recursive

  Temp table (CREATE TEMP TABLE):
    → materialized to disk (or temp storage), persists for the session
    → useful when the CTE is large and referenced many times (prevents
       re-execution), or when you need an index on the intermediate result
    → more overhead to set up, but can be much faster for multi-step ETL

  Materialized view (CREATE MATERIALIZED VIEW):
    → persisted result on disk, survives sessions, refreshed on demand
    → best for expensive read-heavy queries that don't need real-time data
    → REFRESH MATERIALIZED VIEW [CONCURRENTLY] view_name;
""")

# ══════════════════════════════════════════════════════════════
# 3. RECURSIVE CTEs
# ══════════════════════════════════════════════════════════════
section("3. Recursive CTE")

print("""
  WITH RECURSIVE cte(cols) AS (
      -- Anchor: the base case (non-recursive part)
      SELECT ...
      UNION ALL
      -- Recursive term: references cte itself
      SELECT ... FROM ... JOIN cte ON ...
  )
  SELECT * FROM cte;

  Execution:
    1. Evaluate anchor → working table W
    2. Evaluate recursive term using W → new rows R
    3. If R is empty → stop; else W = R, append R to result, go to 2
  UNION ALL keeps all rows (allows cycles if not guarded).
  UNION deduplicates but is much slower.
  Guard against infinite loops: add a depth counter or WHERE depth < N.
""")

subsection("Example: Walk the employee management hierarchy")
run(conn, """
WITH RECURSIVE org_tree(emp_id, name, manager_id, depth, path) AS (
    -- anchor: top-level managers (no manager)
    SELECT emp_id, name, manager_id, 0, name
    FROM   employees
    WHERE  manager_id IS NULL

    UNION ALL

    -- recursive: find reports of each node
    SELECT e.emp_id, e.name, e.manager_id,
           ot.depth + 1,
           ot.path || ' → ' || e.name
    FROM   employees e
    JOIN   org_tree ot ON e.manager_id = ot.emp_id
)
SELECT depth, emp_id, name, path
FROM   org_tree
ORDER  BY path
""", label="Org hierarchy traversal")

subsection("Example: Generate a date series (no built-in generate_series in SQLite)")
run(conn, """
WITH RECURSIVE dates(d, n) AS (
    SELECT '2024-01-01', 0
    UNION ALL
    SELECT date(d, '+1 day'), n+1 FROM dates WHERE n < 6
)
SELECT d AS calendar_date FROM dates
""", label="Recursive date series: Jan 1–7 2024")

print("""
  PostgreSQL has generate_series() built-in:
    SELECT generate_series('2024-01-01'::date, '2024-01-07'::date, '1 day')

  Recursive CTEs are powerful for:
    • Org charts / graph traversal
    • Bill of materials (BOM) explosion
    • Generating sequences/date ranges
    • Hierarchical category trees
    • Finding connected components
""")

# ══════════════════════════════════════════════════════════════
# 4. CORRELATED SUBQUERIES
# ══════════════════════════════════════════════════════════════
section("4. Correlated Subqueries")

print("""
  A correlated subquery references a column from the outer query.
  It is re-evaluated once per outer row — O(n) inner executions.
  Fine for small tables; avoid on large tables without an index.
""")

run(conn, """
SELECT e.name, e.dept, e.salary,
       (SELECT AVG(e2.salary)
        FROM   employees e2
        WHERE  e2.dept = e.dept) AS dept_avg_salary,
       e.salary - (SELECT AVG(e2.salary)
                   FROM   employees e2
                   WHERE  e2.dept = e.dept) AS diff_from_avg
FROM   employees e
ORDER  BY e.dept, diff_from_avg DESC
""", label="Correlated subquery: salary vs dept average")

print("""
  This is semantically clean but runs the inner query once per employee.
  Equivalent (and faster for large tables): use a window function.
  Replace with:
    AVG(salary) OVER (PARTITION BY dept)
""")

# ══════════════════════════════════════════════════════════════
# 5. EXISTS vs IN vs JOIN
# ══════════════════════════════════════════════════════════════
section("5. EXISTS vs IN vs JOIN")

subsection("EXISTS: semi-join — stops at first match")
run(conn, """
SELECT name
FROM   employees e
WHERE  EXISTS (
    SELECT 1
    FROM   orders o
    WHERE  o.customer_id = e.emp_id
)
""", label="EXISTS: employees who have placed at least one order")

subsection("IN: equivalent but dangerous with NULLs")
run(conn, """
SELECT name
FROM   employees e
WHERE  emp_id IN (SELECT customer_id FROM orders)
""", label="IN: same result (safe here — customer_id is NOT NULL)")

subsection("JOIN equivalent (may produce duplicates!)")
run(conn, """
SELECT DISTINCT e.name
FROM   employees e
JOIN   orders o ON o.customer_id = e.emp_id
""", label="JOIN version (needs DISTINCT to avoid duplicates)")

print("""
  Semantics summary:
    EXISTS  : semi-join, stops at first match, O(1) inner scan with index
              NULL-safe: a NULL in the subquery does NOT affect the outer
    IN      : equivalent to = ANY (subquery); if subquery returns NULL,
              the entire NOT IN returns no rows (dangerous!)
    JOIN    : inner join — multiplies rows when multiple matches exist,
              requires DISTINCT or GROUP BY to deduplicate

  Performance heuristic:
    EXISTS is usually fastest when: outer set is small, inner set is large
    IN is competitive when: inner set is small (becomes a hash join)
    JOIN is often fastest overall due to the query planner's flexibility

  Senior rule: use NOT EXISTS instead of NOT IN whenever NULLs are possible.
""")

# ══════════════════════════════════════════════════════════════
# 6. LATERAL JOIN
# ══════════════════════════════════════════════════════════════
section("6. LATERAL Join (PostgreSQL)")

print("""
  A LATERAL subquery in FROM can reference columns from tables listed
  to its LEFT in the same FROM clause — like a correlated subquery
  but returning a full result set instead of a scalar.

  PostgreSQL syntax:
    SELECT c.name, top_orders.*
    FROM   customers c,
           LATERAL (
               SELECT order_id, amount
               FROM   orders
               WHERE  customer_id = c.id     ← references c.id
               ORDER  BY amount DESC
               LIMIT  3
           ) AS top_orders;

  SQLite does not support LATERAL.  Emulate with a ROW_NUMBER window:
""")

run(conn, """
WITH ranked AS (
    SELECT o.customer_id, o.order_id, o.amount,
           ROW_NUMBER() OVER (PARTITION BY o.customer_id ORDER BY o.amount DESC) AS rn
    FROM   orders o
)
SELECT e.name, r.order_id, r.amount
FROM   employees e
JOIN   ranked r ON r.customer_id = e.emp_id
WHERE  r.rn <= 2
ORDER  BY e.name, r.amount DESC
""", label="Top 2 orders per customer (LATERAL emulation via ROW_NUMBER)")

print("""
  LATERAL use cases:
    • Top-N rows per group (cleaner than ROW_NUMBER CTE)
    • Calling a set-returning function for each row
    • Unnesting arrays/JSON per row with context from the outer row
    • Applying complex logic per-row without a separate pass
""")
