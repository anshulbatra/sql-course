"""
03 — Joins & Set Operations
=============================
Every query that touches more than one table lives or dies on join correctness.
This file covers all join types, the NULL trap in outer joins, anti-join
patterns, self-joins, and set operations (UNION / INTERSECT / EXCEPT).

Run: uv run python 03_joins_set_operations.py
"""

from _db_utils import section, subsection, connect, run, script

conn = connect()
script(conn, """
CREATE TABLE departments (
    dept_id   INTEGER PRIMARY KEY,
    dept_name TEXT NOT NULL
);
CREATE TABLE employees (
    emp_id    INTEGER PRIMARY KEY,
    name      TEXT    NOT NULL,
    dept_id   INTEGER,                           -- nullable: some employees unassigned
    salary    REAL,
    manager_id INTEGER REFERENCES employees(emp_id)
);
CREATE TABLE projects (
    proj_id   INTEGER PRIMARY KEY,
    proj_name TEXT NOT NULL,
    dept_id   INTEGER REFERENCES departments(dept_id)
);
CREATE TABLE assignments (
    emp_id  INTEGER REFERENCES employees(emp_id),
    proj_id INTEGER REFERENCES projects(proj_id),
    role    TEXT,
    PRIMARY KEY (emp_id, proj_id)
);

INSERT INTO departments VALUES (1,'Engineering'),(2,'Marketing'),(3,'HR'),(4,'Finance');
INSERT INTO employees  VALUES
  (1,'Alice',  1, 120000, NULL),
  (2,'Bob',    1, 110000, 1),
  (3,'Carol',  1,  95000, 1),
  (4,'Dave',   2,  80000, NULL),
  (5,'Eve',    2,  75000, 4),
  (6,'Frank',  NULL, 70000, NULL),   -- no dept
  (7,'Grace',  3,  68000, NULL);
INSERT INTO projects VALUES
  (10,'Phoenix', 1),
  (11,'Titan',   2),
  (12,'Atlas',   1),
  (13,'Orion',   NULL);   -- no dept assigned
INSERT INTO assignments VALUES
  (1,10,'Lead'),(2,10,'Dev'),(3,10,'Dev'),
  (4,11,'Lead'),(5,11,'Dev'),
  (1,12,'Advisor');
""")

# ══════════════════════════════════════════════════════════════
# 1. INNER JOIN
# ══════════════════════════════════════════════════════════════
section("1. INNER JOIN — only matching rows on both sides")

run(conn, """
SELECT e.name, d.dept_name, e.salary
FROM   employees e
INNER  JOIN departments d ON e.dept_id = d.dept_id
ORDER  BY d.dept_name, e.salary DESC
""", label="INNER JOIN: Frank (no dept) is excluded")

print("""
  INNER JOIN returns rows where the join condition is TRUE on BOTH sides.
  Rows with no match (Frank, dept_id=NULL) are silently dropped.
  JOIN without INNER/LEFT/RIGHT/FULL is an INNER JOIN by default.
""")

# ══════════════════════════════════════════════════════════════
# 2. LEFT (OUTER) JOIN
# ══════════════════════════════════════════════════════════════
section("2. LEFT JOIN — all left rows, NULLs for unmatched right")

run(conn, """
SELECT e.name, COALESCE(d.dept_name, '— unassigned —') AS dept
FROM   employees e
LEFT   JOIN departments d ON e.dept_id = d.dept_id
ORDER  BY dept, e.name
""", label="LEFT JOIN: Frank now appears with NULL dept")

subsection("NULL trap: filtering a LEFT JOIN column turns it into an INNER JOIN")
run(conn, """
SELECT e.name, d.dept_name
FROM   employees e
LEFT   JOIN departments d ON e.dept_id = d.dept_id
WHERE  d.dept_name = 'Engineering'  -- filters out the NULL rows → same as INNER JOIN!
""", label="Accidental INNER JOIN — Frank disappears")

run(conn, """
SELECT e.name, d.dept_name
FROM   employees e
LEFT   JOIN departments d ON e.dept_id = d.dept_id
                          AND d.dept_name = 'Engineering'  -- filter in ON clause
""", label="Filter in ON: Frank preserved with NULL dept_name")

print("""
  Rule: conditions that restrict the RIGHT table belong in the ON clause
  of a LEFT JOIN, not in WHERE.  Moving them to WHERE eliminates NULLs.
""")

# ══════════════════════════════════════════════════════════════
# 3. RIGHT JOIN and FULL OUTER JOIN
# ══════════════════════════════════════════════════════════════
section("3. RIGHT JOIN and FULL OUTER JOIN")

print("""
  RIGHT JOIN: all right rows preserved, NULLs for unmatched left.
    Functionally identical to a LEFT JOIN with tables swapped.
    Many teams ban RIGHT JOIN for readability — just flip the table order.

  FULL OUTER JOIN: all rows from BOTH sides; NULLs on whichever side has
    no match.  SQLite does NOT support FULL OUTER JOIN natively.
    Emulate with: LEFT JOIN UNION ALL RIGHT JOIN WHERE left.id IS NULL

  PostgreSQL example:
    SELECT e.name, d.dept_name
    FROM   employees e
    FULL   OUTER JOIN departments d ON e.dept_id = d.dept_id;
    → shows employees with no dept AND departments with no employees
""")

# SQLite FULL OUTER JOIN emulation
run(conn, """
SELECT e.name, d.dept_name
FROM   employees e
LEFT   JOIN departments d ON e.dept_id = d.dept_id
UNION ALL
SELECT NULL AS name, d.dept_name
FROM   departments d
WHERE  d.dept_id NOT IN (
    SELECT dept_id FROM employees WHERE dept_id IS NOT NULL
)
ORDER  BY dept_name NULLS LAST
""", label="FULL OUTER JOIN emulation (Finance has no employees)")

# ══════════════════════════════════════════════════════════════
# 4. CROSS JOIN
# ══════════════════════════════════════════════════════════════
section("4. CROSS JOIN — cartesian product")

run(conn, """
SELECT d1.dept_name AS dept_a, d2.dept_name AS dept_b
FROM   departments d1
CROSS  JOIN departments d2
WHERE  d1.dept_id < d2.dept_id    -- upper triangle only
ORDER  BY d1.dept_id, d2.dept_id
""", label="CROSS JOIN: all dept pairs (useful for generating combinations)")

print("""
  CROSS JOIN produces every combination of left × right rows.
  Without a WHERE clause: 7 employees × 4 departments = 28 rows.
  Use cases: date/time dimension generation, combinatorial analysis,
             generating test data, fill missing periods in time series.
""")

# ══════════════════════════════════════════════════════════════
# 5. SELF JOIN
# ══════════════════════════════════════════════════════════════
section("5. SELF JOIN — join a table to itself")

run(conn, """
SELECT e.name        AS employee,
       m.name        AS manager
FROM   employees e
LEFT   JOIN employees m ON e.manager_id = m.emp_id
ORDER  BY manager NULLS FIRST
""", label="Self join: employee → manager hierarchy")

# ══════════════════════════════════════════════════════════════
# 6. ANTI-JOIN PATTERNS
# ══════════════════════════════════════════════════════════════
section("6. Anti-Join — rows in A with NO match in B")

subsection("Method 1: LEFT JOIN + IS NULL")
run(conn, """
SELECT e.name
FROM   employees e
LEFT   JOIN assignments a ON e.emp_id = a.emp_id
WHERE  a.emp_id IS NULL
""", label="Employees assigned to NO project")

subsection("Method 2: NOT EXISTS")
run(conn, """
SELECT e.name
FROM   employees e
WHERE  NOT EXISTS (
    SELECT 1 FROM assignments a WHERE a.emp_id = e.emp_id
)
""", label="Same result with NOT EXISTS")

subsection("Method 3: NOT IN  ← DANGEROUS with NULLs")
print("""
  NOT IN is dangerous when the subquery can return NULLs:
    x NOT IN (1, 2, NULL)  is UNKNOWN for any x
    → the entire WHERE clause evaluates to UNKNOWN → no rows returned!
  Always use NOT EXISTS or LEFT JOIN + IS NULL when NULLs are possible.
""")

# ══════════════════════════════════════════════════════════════
# 7. MULTI-TABLE JOINS
# ══════════════════════════════════════════════════════════════
section("7. Multi-table Join (3+ tables)")

run(conn, """
SELECT e.name       AS employee,
       d.dept_name,
       p.proj_name,
       a.role
FROM   employees    e
JOIN   departments  d ON e.dept_id   = d.dept_id
JOIN   assignments  a ON e.emp_id    = a.emp_id
JOIN   projects     p ON a.proj_id   = p.proj_id
ORDER  BY e.name, p.proj_name
""", label="4-table join: employee → dept, assignment, project")

print("""
  Join order matters for performance (not correctness).
  The query planner reorders joins using statistics, but you can hint it.
  Rule of thumb: filter early — apply the most selective JOIN first.
""")

# ══════════════════════════════════════════════════════════════
# 8. SET OPERATIONS: UNION, INTERSECT, EXCEPT
# ══════════════════════════════════════════════════════════════
section("8. Set Operations")

print("""
  Requirements: same number of columns, compatible types in each position.
  Column names come from the FIRST SELECT.

  UNION     : rows from A OR B  (deduplicates — like DISTINCT on the result)
  UNION ALL : rows from A OR B  (keeps duplicates — faster, preferred when
              duplicates are known to not exist or are wanted)
  INTERSECT : rows in BOTH A AND B
  EXCEPT    : rows in A that are NOT in B  (PostgreSQL: EXCEPT, SQL Server: EXCEPT)
""")

# Using dept names to illustrate
conn2 = connect()
script(conn2, """
CREATE TABLE q1_active_depts (dept TEXT);
CREATE TABLE q2_active_depts (dept TEXT);
INSERT INTO q1_active_depts VALUES ('Engineering'),('Marketing'),('HR');
INSERT INTO q2_active_depts VALUES ('Marketing'),('HR'),('Finance');
""")

run(conn2, "SELECT dept FROM q1_active_depts UNION     SELECT dept FROM q2_active_depts ORDER BY 1",
    label="UNION  (OR, deduped)")
run(conn2, "SELECT dept FROM q1_active_depts UNION ALL SELECT dept FROM q2_active_depts ORDER BY 1",
    label="UNION ALL (keeps dups)")
run(conn2, "SELECT dept FROM q1_active_depts INTERSECT SELECT dept FROM q2_active_depts ORDER BY 1",
    label="INTERSECT (AND)")
run(conn2, "SELECT dept FROM q1_active_depts EXCEPT    SELECT dept FROM q2_active_depts ORDER BY 1",
    label="EXCEPT (in Q1 but not Q2)")

print("""
  Real-world use case for EXCEPT:
    -- find customers who placed orders in 2023 but NOT in 2024
    SELECT customer_id FROM orders WHERE YEAR(order_date)=2023
    EXCEPT
    SELECT customer_id FROM orders WHERE YEAR(order_date)=2024;

  UNION ALL is almost always preferred over UNION when:
    • You know the sets are disjoint (no duplicates)
    • You want duplicates in the output
    • Performance matters (UNION requires a sort/hash to deduplicate)
""")
