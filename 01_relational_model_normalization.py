"""
01 — Relational Model & Normalization
======================================
The relational model (Codd, 1970) is the theoretical backbone of every SQL
database.  Normalization is the discipline of structuring tables to eliminate
redundancy and the anomalies it causes.  Knowing WHEN to normalize — and
WHEN to deliberately denormalize — is a core senior-engineer skill.

Run: uv run python 01_relational_model_normalization.py
"""

from _db_utils import section, subsection, connect, run, script

# ══════════════════════════════════════════════════════════════
# 1. KEY TAXONOMY
# ══════════════════════════════════════════════════════════════
section("1. Key Taxonomy")

print("""
  Superkey      : any set of columns that uniquely identifies a row
  Candidate key : minimal superkey (no column can be removed)
  Primary key   : chosen candidate key; cannot be NULL
  Alternate key : candidate keys not chosen as PK (often get UNIQUE constraints)
  Foreign key   : column(s) referencing a PK/unique in another table
  Surrogate key : system-generated PK (SERIAL/UUID) — no business meaning
  Natural key   : PK derived from real-world data (email, SSN, ISBN)

  Surrogate vs Natural key debate:
    Surrogate  → stable, small, always available, no PII exposure
    Natural    → self-documenting, avoids extra JOIN to look up meaning
    Senior view: default to surrogate; expose natural key as a UNIQUE constraint
""")

# ══════════════════════════════════════════════════════════════
# 2. FUNCTIONAL DEPENDENCIES (theory basis for normal forms)
# ══════════════════════════════════════════════════════════════
section("2. Functional Dependencies")

print("""
  A → B  means: knowing A uniquely determines B
                (for every pair of rows with the same A, B is the same)

  Examples:
    employee_id → name, department, salary
    {order_id, product_id} → quantity, unit_price
    zip_code → city, state           (partial — zip determines city)
    student_id, course_id → grade    (composite dependency)

  Trivial FD    : A → B where B ⊆ A   (always holds, uninteresting)
  Non-trivial   : B ⊄ A               (carries real information)
  Full FD       : A → B, and no proper subset of A determines B
  Partial FD    : some proper subset of A already determines B
  Transitive FD : A → B → C  (C depends on A only through B)

  Armstrong's Axioms (closure of FDs):
    Reflexivity  : if B ⊆ A then A → B
    Augmentation : if A → B then AC → BC
    Transitivity : if A → B and B → C then A → C
""")

# ══════════════════════════════════════════════════════════════
# 3. ANOMALIES — WHY NORMALIZATION MATTERS
# ══════════════════════════════════════════════════════════════
section("3. Anomalies in an Unnormalized Table")

conn = connect()
script(conn, """
CREATE TABLE order_items_bad (
    order_id     INTEGER,
    customer_id  INTEGER,
    customer_name TEXT,
    customer_city TEXT,
    product_id   INTEGER,
    product_name TEXT,
    unit_price   REAL,
    quantity     INTEGER
);
INSERT INTO order_items_bad VALUES
  (1, 10, 'Alice', 'NYC', 100, 'Widget', 9.99, 2),
  (1, 10, 'Alice', 'NYC', 101, 'Gadget', 19.99, 1),
  (2, 11, 'Bob',   'LA',  100, 'Widget', 9.99, 5),
  (3, 10, 'Alice', 'NYC', 102, 'Doohickey', 4.99, 3);
""")

run(conn, "SELECT * FROM order_items_bad", label="Flat (unnormalized) table")

print("""
  UPDATE anomaly : Alice moves to Boston → must update 3 rows (orders 1 and 3)
                   miss one row → inconsistent data
  INSERT anomaly : can't record a new product until it appears on an order
  DELETE anomaly : delete Bob's only order → lose the fact that product 100
                   costs $9.99 (wait, Alice has it too, but it could be the
                   only record of a product)

  Root cause: multiple independent facts crammed into one table.
""")

# ══════════════════════════════════════════════════════════════
# 4. FIRST NORMAL FORM (1NF)
# ══════════════════════════════════════════════════════════════
section("4. First Normal Form (1NF)")

print("""
  Requirements:
    1. Each column holds atomic (indivisible) values
    2. Each column holds values of a single type
    3. Each row is uniquely identifiable (has a key)
    4. No repeating groups or arrays stored in a column

  Violations:
    phone_numbers = "555-1234, 555-5678"   ← multi-valued, non-atomic
    address = "123 Main St, Springfield"  ← should be split if queried by city
    col1, col2, col3 for item1, item2, item3  ← repeating group

  Fix: one fact per column; if multi-valued, create a child table.
""")

conn2 = connect()
script(conn2, """
CREATE TABLE contacts_bad (
    id INTEGER PRIMARY KEY,
    name TEXT,
    phones TEXT  -- "555-1111,555-2222" violates 1NF
);

-- 1NF compliant version
CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE contact_phones (
    contact_id INTEGER REFERENCES contacts(id),
    phone TEXT,
    PRIMARY KEY (contact_id, phone)
);
INSERT INTO contacts VALUES (1,'Alice'),(2,'Bob');
INSERT INTO contact_phones VALUES (1,'555-1111'),(1,'555-2222'),(2,'555-3333');
""")
run(conn2, "SELECT c.name, p.phone FROM contacts c JOIN contact_phones p ON c.id=p.contact_id",
    label="1NF compliant: one phone per row")

# ══════════════════════════════════════════════════════════════
# 5. SECOND NORMAL FORM (2NF)
# ══════════════════════════════════════════════════════════════
section("5. Second Normal Form (2NF)")

print("""
  Requires 1NF PLUS:
    Every non-key attribute is FULLY functionally dependent on the entire PK.
    (No partial dependencies — only relevant when PK is composite)

  Violation example — PK is (order_id, product_id):
    order_id, product_id → quantity          ← full dependency ✓
    product_id           → product_name      ← partial dependency ✗
    order_id             → customer_id       ← partial dependency ✗

  Fix: decompose into tables where each non-key attribute depends on the
       whole key of that table.
""")

conn3 = connect()
script(conn3, """
-- 2NF violation: product_name depends only on product_id, not the full PK
CREATE TABLE order_items_2nf_bad (
    order_id     INTEGER,
    product_id   INTEGER,
    product_name TEXT,    -- partial dep on product_id alone
    quantity     INTEGER,
    PRIMARY KEY (order_id, product_id)
);

-- 2NF compliant: split products into their own table
CREATE TABLE products (
    product_id   INTEGER PRIMARY KEY,
    product_name TEXT
);
CREATE TABLE order_items (
    order_id   INTEGER,
    product_id INTEGER REFERENCES products(product_id),
    quantity   INTEGER,
    PRIMARY KEY (order_id, product_id)
);
INSERT INTO products VALUES (100,'Widget'),(101,'Gadget');
INSERT INTO order_items VALUES (1,100,2),(1,101,1),(2,100,5);
""")
run(conn3, "SELECT oi.order_id, p.product_name, oi.quantity FROM order_items oi JOIN products p USING(product_id)",
    label="2NF compliant join")

# ══════════════════════════════════════════════════════════════
# 6. THIRD NORMAL FORM (3NF)
# ══════════════════════════════════════════════════════════════
section("6. Third Normal Form (3NF)")

print("""
  Requires 2NF PLUS:
    No transitive dependencies — non-key attributes must not depend on
    other non-key attributes.

  Violation:
    employee_id → department_id → department_name
    department_name transitively depends on employee_id through department_id

  Lossless decomposition: split so that department_name lives with
  department_id in a departments table.

  Codd's definition: "Every non-prime attribute is non-transitively dependent
  on every candidate key."

  Practical test: ask for each non-key column,
    "Does this describe the key, the WHOLE key, and NOTHING BUT the key?"
    (Mnemonic: "So help me Codd")
""")

conn4 = connect()
script(conn4, """
CREATE TABLE departments (dept_id INTEGER PRIMARY KEY, dept_name TEXT, location TEXT);
CREATE TABLE employees (
    emp_id   INTEGER PRIMARY KEY,
    name     TEXT,
    dept_id  INTEGER REFERENCES departments(dept_id)
    -- dept_name removed — it lives in departments, not here
);
INSERT INTO departments VALUES (1,'Engineering','NYC'),(2,'Marketing','LA');
INSERT INTO employees VALUES (1,'Alice',1),(2,'Bob',2),(3,'Carol',1);
""")
run(conn4, "SELECT e.name, d.dept_name, d.location FROM employees e JOIN departments d USING(dept_id)",
    label="3NF compliant")

# ══════════════════════════════════════════════════════════════
# 7. BCNF — BOYCE-CODD NORMAL FORM
# ══════════════════════════════════════════════════════════════
section("7. Boyce-Codd Normal Form (BCNF)")

print("""
  Stricter than 3NF.  For every non-trivial FD  X → Y,
  X must be a superkey.

  3NF allows: a non-prime attribute can determine another non-prime attribute
              IF it is part of a candidate key.
  BCNF forbids even that.

  Classic BCNF violation (course enrollment):
    Attributes: student, course, teacher
    FDs: {student, course} → teacher   (a student takes a course from one teacher)
         teacher           → course     (a teacher teaches only one course)
    Candidate keys: {student, course}, {student, teacher}
    "teacher → course" — teacher is not a superkey → BCNF violation

  BCNF fix: decompose into (teacher, course) and (student, teacher).
  Trade-off: BCNF decomposition can lose JDs (join dependencies) — sometimes
  3NF is preferred when a lossless, dependency-preserving decomposition exists.

  Higher normal forms:
    4NF : eliminates multi-valued dependencies
    5NF : eliminates join dependencies
    6NF : temporal databases (each tuple represents one fact over time)
    In practice 3NF/BCNF is the target for OLTP schemas.
""")

# ══════════════════════════════════════════════════════════════
# 8. DENORMALIZATION — WHEN TO BREAK THE RULES
# ══════════════════════════════════════════════════════════════
section("8. When to Denormalize")

print("""
  Normalization optimizes for write integrity.
  Denormalization trades some integrity for read performance.

  Valid reasons to denormalize:
    1. Reporting / OLAP queries that join 8+ tables every time
       → pre-join into a wide fact table
    2. Derived/computed columns that are expensive to recalculate
       → store total_price alongside (unit_price * quantity)
    3. Audit/history columns (created_at, updated_by) on every table
       → mild redundancy, worth the operational simplicity
    4. NoSQL / document stores — embed related data to avoid cross-doc joins
    5. Sharded environments — cross-shard JOINs are expensive or impossible

  Strategies:
    Materialized views   — DB maintains the denormalized copy automatically
    Redundant columns    — copy a frequently-read column to the child table
    JSON/JSONB columns   — schema-on-read for flexible attributes
    Wide tables          — star-schema fact tables in data warehouses

  WARNING: every denormalized copy is a consistency problem waiting to happen.
  Always enforce consistency at the application layer or via triggers/views.
""")

print("\n  Summary — normal form checklist:")
print("  1NF: atomic values, single type per column, no repeating groups")
print("  2NF: 1NF + no partial dependencies on composite PK")
print("  3NF: 2NF + no transitive dependencies between non-key columns")
print("  BCNF: every determinant is a superkey")
print("  Denormalize intentionally, document the reason, and enforce consistency.")
