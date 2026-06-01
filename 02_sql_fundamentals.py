"""
02 — SQL Fundamentals
======================
A fast-paced tour of core SQL — written for engineers who know the basics
but want to be sharp on the tricky corners: NULL semantics, aggregate
filtering, CASE expressions, and the logical order of clause evaluation.

Run: uv run python 02_sql_fundamentals.py
"""

from _db_utils import section, subsection, connect, run, script

conn = connect()
script(conn, """
CREATE TABLE employees (
    id         INTEGER PRIMARY KEY,
    name       TEXT    NOT NULL,
    dept       TEXT,
    salary     REAL,
    manager_id INTEGER REFERENCES employees(id),
    hire_date  TEXT     -- stored as ISO 'YYYY-MM-DD'
);
INSERT INTO employees VALUES
  (1, 'Alice',   'Eng',     120000, NULL, '2018-03-15'),
  (2, 'Bob',     'Eng',     110000, 1,    '2019-07-01'),
  (3, 'Carol',   'Eng',      95000, 1,    '2020-11-20'),
  (4, 'Dave',    'Marketing',80000, NULL, '2017-05-10'),
  (5, 'Eve',     'Marketing',75000, 4,    '2021-02-28'),
  (6, 'Frank',   'HR',       70000, NULL, '2022-01-05'),
  (7, 'Grace',   NULL,       90000, 1,    '2019-09-12'),  -- dept is NULL
  (8, 'Heidi',   'Eng',     NULL,   1,    '2023-06-01');  -- salary is NULL
""")

# ══════════════════════════════════════════════════════════════
# 1. LOGICAL ORDER OF CLAUSE EVALUATION
# ══════════════════════════════════════════════════════════════
section("1. Logical Order of Clause Evaluation")

print("""
  SQL is declarative — the engine may reorder operations, but the LOGICAL
  evaluation order determines what each clause can reference:

    1. FROM / JOIN          — identify and combine source rows
    2. WHERE                — filter rows (before aggregation)
    3. GROUP BY             — collapse rows into groups
    4. HAVING               — filter groups (after aggregation)
    5. SELECT               — compute output expressions
    6. DISTINCT             — remove duplicate output rows
    7. ORDER BY             — sort (can reference SELECT aliases here)
    8. LIMIT / OFFSET       — trim the result set

  Key consequences:
    • WHERE cannot reference SELECT aliases (evaluated before SELECT)
    • HAVING can use aggregate functions; WHERE cannot
    • GROUP BY collapses rows — SELECT can only reference grouped cols
      or aggregate functions
    • ORDER BY IS allowed to reference SELECT aliases (evaluated after)
""")

# ══════════════════════════════════════════════════════════════
# 2. SELECT, WHERE, ORDER BY, LIMIT
# ══════════════════════════════════════════════════════════════
section("2. SELECT, WHERE, ORDER BY, LIMIT")

run(conn, """
SELECT name, dept, salary
FROM   employees
WHERE  dept = 'Eng'
ORDER  BY salary DESC
LIMIT  3
""", label="Top 3 Eng salaries")

run(conn, """
SELECT name, salary,
       salary * 1.10 AS salary_after_raise
FROM   employees
WHERE  salary > 90000
""", label="Computed column (no alias in WHERE)")

# ══════════════════════════════════════════════════════════════
# 3. NULL SEMANTICS — THE MOST DANGEROUS CORNER OF SQL
# ══════════════════════════════════════════════════════════════
section("3. NULL Semantics")

print("""
  NULL means "unknown" — not zero, not empty string.
  SQL uses THREE-VALUED LOGIC: TRUE, FALSE, UNKNOWN.

  Any comparison with NULL yields UNKNOWN:
    NULL = NULL   → UNKNOWN   (use IS NULL, not = NULL)
    NULL != NULL  → UNKNOWN
    NULL + 5      → NULL
    NULL OR TRUE  → TRUE      (exception: unknown OR known-true = true)
    NULL AND FALSE → FALSE    (exception: unknown AND known-false = false)
    NOT NULL      → UNKNOWN

  WHERE keeps only TRUE rows — UNKNOWN rows are filtered out.
  This causes silent data loss when joins or filters involve NULLable columns.
""")

run(conn, "SELECT name, dept FROM employees WHERE dept = NULL",
    label="WHERE dept = NULL  → 0 rows (NULL = NULL is UNKNOWN)")
run(conn, "SELECT name, dept FROM employees WHERE dept IS NULL",
    label="WHERE dept IS NULL → correct")
run(conn, "SELECT name, dept FROM employees WHERE dept IS NOT NULL",
    label="WHERE dept IS NOT NULL")

subsection("COALESCE and NULLIF")
run(conn, """
SELECT name,
       COALESCE(dept, 'Unassigned')       AS dept,
       COALESCE(salary, 0)                AS salary,
       NULLIF(dept, 'HR')                 AS dept_no_hr  -- returns NULL if dept='HR'
FROM   employees
""", label="COALESCE / NULLIF")

print("""
  COALESCE(a, b, c) → first non-NULL value in the list
  NULLIF(a, b)      → NULL if a = b, otherwise a
                      useful to avoid divide-by-zero: x / NULLIF(y, 0)
""")

# ══════════════════════════════════════════════════════════════
# 4. AGGREGATES
# ══════════════════════════════════════════════════════════════
section("4. Aggregate Functions")

run(conn, """
SELECT dept,
       COUNT(*)          AS total_employees,
       COUNT(salary)     AS with_salary,     -- NULLs excluded from COUNT(col)
       AVG(salary)       AS avg_salary,
       MIN(salary)       AS min_salary,
       MAX(salary)       AS max_salary,
       SUM(salary)       AS payroll
FROM   employees
GROUP  BY dept
ORDER  BY payroll DESC NULLS LAST
""", label="GROUP BY dept")

print("""
  COUNT(*) counts ALL rows including NULLs.
  COUNT(col) counts only non-NULL values in that column.
  AVG / SUM / MIN / MAX all ignore NULLs automatically.
  GROUP BY NULL: all NULL values in the grouping column form one group.
""")

subsection("HAVING — filter on aggregated groups")
run(conn, """
SELECT dept,
       COUNT(*)    AS headcount,
       AVG(salary) AS avg_salary
FROM   employees
WHERE  salary IS NOT NULL        -- filter rows before grouping
GROUP  BY dept
HAVING COUNT(*) >= 2             -- filter groups after aggregation
   AND AVG(salary) > 80000
ORDER  BY avg_salary DESC
""", label="HAVING example")

# ══════════════════════════════════════════════════════════════
# 5. CASE EXPRESSIONS
# ══════════════════════════════════════════════════════════════
section("5. CASE Expressions")

run(conn, """
SELECT name,
       salary,
       CASE
           WHEN salary >= 110000 THEN 'Senior'
           WHEN salary >=  80000 THEN 'Mid'
           WHEN salary IS  NULL  THEN 'Unknown'
           ELSE                       'Junior'
       END AS band,
       -- simple CASE (equality only)
       CASE dept
           WHEN 'Eng'       THEN 'Technical'
           WHEN 'Marketing' THEN 'Business'
           ELSE                  'Other'
       END AS dept_type
FROM employees
""", label="Searched CASE + simple CASE")

subsection("CASE inside aggregates (conditional aggregation)")
run(conn, """
SELECT
    SUM(CASE WHEN dept = 'Eng'       THEN salary ELSE 0 END) AS eng_payroll,
    SUM(CASE WHEN dept = 'Marketing' THEN salary ELSE 0 END) AS mkt_payroll,
    COUNT(CASE WHEN salary > 100000 THEN 1 END)              AS high_earners
FROM employees
""", label="Conditional aggregation (manual pivot)")

# ══════════════════════════════════════════════════════════════
# 6. DISTINCT AND DUPLICATE HANDLING
# ══════════════════════════════════════════════════════════════
section("6. DISTINCT and Duplicate Handling")

run(conn, "SELECT DISTINCT dept FROM employees ORDER BY dept",
    label="DISTINCT values (NULL is its own group)")

run(conn, """
SELECT dept, COUNT(DISTINCT salary) AS distinct_salaries
FROM   employees
GROUP  BY dept
""", label="COUNT(DISTINCT col)")

print("""
  DISTINCT vs GROUP BY:
    Logically equivalent for deduplication, but GROUP BY is more flexible
    (can add aggregates) and often better optimized by the planner.

  DISTINCT ON (PostgreSQL extension):
    SELECT DISTINCT ON (dept) dept, name, salary
    FROM employees ORDER BY dept, salary DESC;
    → keeps only the first row per dept (highest salary here)
    SQLite does not support DISTINCT ON — use a window function instead.
""")

# ══════════════════════════════════════════════════════════════
# 7. STRING, DATE, AND NUMERIC FUNCTIONS
# ══════════════════════════════════════════════════════════════
section("7. Built-in Functions")

run(conn, """
SELECT
    name,
    UPPER(name)                             AS upper_name,
    LENGTH(name)                            AS name_len,
    SUBSTR(name, 1, 3)                      AS first3,
    REPLACE(name, 'a', '@')                 AS replaced,
    hire_date,
    SUBSTR(hire_date, 1, 4)                 AS hire_year,  -- SQLite date trick
    ROUND(salary / 12.0, 2)                 AS monthly_salary,
    ABS(salary - 100000)                    AS dist_from_100k
FROM employees
WHERE salary IS NOT NULL
LIMIT 4
""", label="String / numeric / date functions")

print("""
  PostgreSQL equivalents (production):
    Date parts    : EXTRACT(year FROM hire_date), DATE_TRUNC('month', ts)
    String        : CONCAT, STRING_AGG, REGEXP_REPLACE, POSITION
    Type casting  : value::INTEGER,  CAST(value AS TEXT)
    Math          : CEILING, FLOOR, TRUNC, MOD, POWER
    JSON          : jsonb->>'key', jsonb_extract_path_text(...)
""")

# ══════════════════════════════════════════════════════════════
# 8. SUBQUERIES IN WHERE / FROM / SELECT
# ══════════════════════════════════════════════════════════════
section("8. Scalar Subqueries and IN / EXISTS")

run(conn, """
SELECT name, salary
FROM   employees
WHERE  salary > (SELECT AVG(salary) FROM employees WHERE salary IS NOT NULL)
ORDER  BY salary DESC
""", label="Scalar subquery in WHERE")

run(conn, """
SELECT name, dept, salary
FROM   employees
WHERE  dept IN (
    SELECT dept
    FROM   employees
    GROUP  BY dept
    HAVING AVG(salary) > 90000
)
AND salary IS NOT NULL
""", label="IN with subquery")

run(conn, """
SELECT name, salary,
       (SELECT AVG(salary) FROM employees e2
        WHERE e2.dept = e1.dept AND salary IS NOT NULL) AS dept_avg
FROM   employees e1
WHERE  salary IS NOT NULL
""", label="Correlated scalar subquery in SELECT")

print("""
  Scalar subquery   : returns exactly one row, one column → usable as a value
  Row subquery      : returns one row, multiple columns
  Table subquery    : returns a full result set (use in FROM as derived table)
  EXISTS subquery   : returns TRUE if the subquery produces any rows

  Performance:
    EXISTS stops scanning as soon as one match is found → often faster than IN
    IN with a large list can be faster than EXISTS for small outer sets
    Correlated subqueries run once per outer row — use CTEs or JOINs instead
""")
