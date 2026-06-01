"""
07 — Transactions, Isolation & Concurrency
============================================
Transactions are the unit of correctness in a database.  Understanding
isolation levels, MVCC, and locking is essential for building systems that
are both correct and concurrent.

Run: uv run python 07_transactions_concurrency.py
"""

import sqlite3
import threading
import time
from _db_utils import section, subsection, connect, run, script

# ══════════════════════════════════════════════════════════════
# 1. ACID PROPERTIES
# ══════════════════════════════════════════════════════════════
section("1. ACID Properties")

print("""
  Atomicity
    A transaction is all-or-nothing.  If any statement fails, every change
    made in the transaction is rolled back.  No partial updates reach the DB.
    Implementation: UNDO log (InnoDB) or ROLLBACK journal (SQLite).

  Consistency
    A transaction brings the DB from one valid state to another.
    "Valid" is defined by constraints (PK, FK, CHECK, UNIQUE, NOT NULL)
    and application-level invariants.
    If a constraint would be violated, the transaction aborts.

  Isolation
    Concurrent transactions appear to execute serially — one at a time.
    In practice, full isolation is expensive; databases offer configurable
    isolation levels (see section 3).

  Durability
    Once a transaction commits, its changes survive crashes.
    Implementation: Write-Ahead Log (WAL / redo log).
    The WAL record is flushed to disk before the COMMIT returns.
    Even if the process crashes immediately after, recovery replays the WAL.
""")

# ══════════════════════════════════════════════════════════════
# 2. BEGIN / COMMIT / ROLLBACK / SAVEPOINT
# ══════════════════════════════════════════════════════════════
section("2. Transaction Control Statements")

conn = connect()
script(conn, """
CREATE TABLE accounts (id INTEGER PRIMARY KEY, owner TEXT, balance REAL);
INSERT INTO accounts VALUES (1,'Alice',1000),(2,'Bob',500),(3,'Carol',750);
""")

print("  Initial state:")
run(conn, "SELECT * FROM accounts", label="before transfer")

# Transfer $200 from Alice to Bob atomically
with conn:
    conn.execute("UPDATE accounts SET balance = balance - 200 WHERE id = 1")
    conn.execute("UPDATE accounts SET balance = balance + 200 WHERE id = 2")
run(conn, "SELECT * FROM accounts", label="after $200 Alice→Bob (committed)")

# Demonstrate rollback
conn2 = connect()
script(conn2, """
CREATE TABLE accounts (id INTEGER PRIMARY KEY, owner TEXT, balance REAL);
INSERT INTO accounts VALUES (1,'Alice',1000),(2,'Bob',500);
""")
try:
    with conn2:
        conn2.execute("UPDATE accounts SET balance = balance - 300 WHERE id = 1")
        conn2.execute("UPDATE accounts SET balance = balance + 300 WHERE id = 2")
        raise RuntimeError("Something went wrong mid-transaction!")
except RuntimeError:
    pass
run(conn2, "SELECT * FROM accounts", label="after failed transfer (rolled back)")

print("""
  Autocommit: by default each statement is its own transaction.
  Explicit transaction: BEGIN; ... COMMIT; (or ROLLBACK;)

  SAVEPOINT name;           — create a checkpoint within a transaction
  ROLLBACK TO SAVEPOINT name; — roll back to that point (outer TX continues)
  RELEASE SAVEPOINT name;   — discard the savepoint (does not commit)

  Use SAVEPOINT when:
    • You want to retry one step in a multi-step process without aborting all
    • Nested logical operations in stored procedures
""")

conn3 = connect()
script(conn3, "CREATE TABLE log (msg TEXT); INSERT INTO log VALUES ('start');")
with conn3:
    conn3.execute("INSERT INTO log VALUES ('step 1')")
    conn3.execute("SAVEPOINT sp1")
    conn3.execute("INSERT INTO log VALUES ('step 2 - may fail')")
    conn3.execute("ROLLBACK TO SAVEPOINT sp1")   # undo step 2 only
    conn3.execute("INSERT INTO log VALUES ('step 2 - retry ok')")
run(conn3, "SELECT * FROM log", label="SAVEPOINT: step 2 retry, outer transaction committed")

# ══════════════════════════════════════════════════════════════
# 3. ISOLATION LEVELS
# ══════════════════════════════════════════════════════════════
section("3. Isolation Levels & Read Anomalies")

print("""
  SQL standard defines 4 isolation levels (weakest → strongest):

  ┌──────────────────────┬───────────┬──────────────────┬──────────────┐
  │ Isolation Level      │ Dirty Read│ Non-repeatable   │ Phantom Read │
  │                      │           │       Read       │              │
  ├──────────────────────┼───────────┼──────────────────┼──────────────┤
  │ READ UNCOMMITTED     │  possible │    possible      │   possible   │
  │ READ COMMITTED       │  prevented│    possible      │   possible   │
  │ REPEATABLE READ      │  prevented│    prevented     │   possible*  │
  │ SERIALIZABLE         │  prevented│    prevented     │   prevented  │
  └──────────────────────┴───────────┴──────────────────┴──────────────┘
  * PostgreSQL REPEATABLE READ also prevents phantoms (MVCC benefit)

  Dirty Read:
    T1 reads uncommitted changes from T2.  If T2 rolls back, T1 has garbage.
    Only possible at READ UNCOMMITTED (not supported by PostgreSQL).

  Non-repeatable Read:
    T1 reads row X.  T2 updates row X and commits.
    T1 reads row X again — different value.  The same read is not repeatable.

  Phantom Read:
    T1 runs a range query (WHERE salary > 100000 → 5 rows).
    T2 inserts a row matching that range.
    T1 reruns the same range query → 6 rows.  A "phantom" appeared.

  Serialization Anomaly (added in SQL:1999):
    The result of a set of concurrent transactions is not achievable by
    any serial ordering.  Example: write skew.

  Write Skew (Serialization Anomaly):
    T1 reads: two doctors on call.  T2 reads: two doctors on call.
    T1 decides to go off-call (still one left).
    T2 decides to go off-call (still one left — it read the old count).
    Both commit → zero doctors on call.  Neither violated a row-level constraint.
    Fix: SERIALIZABLE isolation or explicit SELECT FOR UPDATE.

  PostgreSQL defaults to READ COMMITTED.
  SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;  -- per-transaction
  ALTER DATABASE mydb SET default_transaction_isolation = 'serializable';
""")

# ══════════════════════════════════════════════════════════════
# 4. MVCC — MULTI-VERSION CONCURRENCY CONTROL
# ══════════════════════════════════════════════════════════════
section("4. MVCC — Multi-Version Concurrency Control")

print("""
  PostgreSQL (and many others) implement isolation WITHOUT locking reads
  using MVCC.

  How it works:
    Each row stores xmin (transaction ID that inserted it) and
                      xmax (transaction ID that deleted/updated it, or 0).
    UPDATE = insert new version with new xmin + mark old version with xmax.
    DELETE = mark the row with xmax.

    A reader sees a snapshot: it only sees rows where
      xmin committed BEFORE its snapshot AND xmax is 0 or committed AFTER.
    Readers never block writers.  Writers never block readers.

  Snapshot acquisition:
    READ COMMITTED  : new snapshot per STATEMENT
    REPEATABLE READ : single snapshot for the entire TRANSACTION
    SERIALIZABLE    : snapshot + conflict tracking (SSI algorithm)

  MVCC consequences:
    • Old row versions (dead tuples) accumulate → VACUUM reclaims them
    • Very long transactions prevent VACUUM from cleaning old versions
      → table bloat ("transaction ID wraparound" is catastrophic)
    • Monitor: SELECT * FROM pg_stat_user_tables WHERE n_dead_tup > 10000;
    • autovacuum runs automatically but may need tuning on write-heavy tables

  Oracle uses UNDO segments for MVCC; MySQL InnoDB uses a similar system.
""")

# ══════════════════════════════════════════════════════════════
# 5. LOCKING
# ══════════════════════════════════════════════════════════════
section("5. Locking Modes")

print("""
  Even with MVCC, locks are still needed for writes.

  Row-level locks (PostgreSQL):
    FOR UPDATE      : lock the rows; other FOR UPDATE/FOR SHARE must wait
    FOR NO KEY UPDATE: like FOR UPDATE but allows FK lookups to proceed
    FOR SHARE       : shared lock; blocks FOR UPDATE, allows FOR SHARE
    FOR KEY SHARE   : weakest; allows FK validation to proceed

    Use case: "select then update" patterns to prevent lost updates:
      BEGIN;
      SELECT balance FROM accounts WHERE id = 1 FOR UPDATE;
      -- application logic: check, compute new balance
      UPDATE accounts SET balance = new_val WHERE id = 1;
      COMMIT;

  Table-level locks (PostgreSQL ACCESS EXCLUSIVE is the strongest):
    AccessShareLock           : SELECT
    RowShareLock              : SELECT FOR UPDATE
    RowExclusiveLock          : INSERT / UPDATE / DELETE
    ShareUpdateExclusiveLock  : VACUUM, ANALYZE, CREATE INDEX CONCURRENTLY
    ShareLock                 : CREATE INDEX (non-concurrent) — blocks DML!
    ExclusiveLock             : rare
    AccessExclusiveLock       : ALTER TABLE, DROP TABLE, TRUNCATE — blocks ALL

  Advisory locks (application-level):
    SELECT pg_advisory_lock(key);
    SELECT pg_advisory_unlock(key);
    For coordinating application processes (e.g., cron job mutual exclusion).
    They are NOT tied to rows/tables — purely application-managed.

  Deadlock:
    T1 holds lock A, waits for B.
    T2 holds lock B, waits for A.
    Database detects the cycle and aborts one transaction.
    Prevention:
      Always acquire locks in the same order across transactions.
      Keep transactions short.
      Use NOWAIT or SKIP LOCKED to avoid blocking entirely.

  SELECT ... FOR UPDATE NOWAIT   : immediately error if locked
  SELECT ... FOR UPDATE SKIP LOCKED : skip locked rows (job queue pattern)
""")

subsection("SKIP LOCKED — job queue pattern")
print("""
  -- Worker pulls the next unclaimed job without blocking other workers:
  BEGIN;
  SELECT id, payload
  FROM   job_queue
  WHERE  status = 'PENDING'
  ORDER  BY created_at
  LIMIT  1
  FOR    UPDATE SKIP LOCKED;  -- skip rows another worker already locked

  UPDATE job_queue SET status = 'PROCESSING' WHERE id = <id>;
  COMMIT;
  -- Process job, then:
  UPDATE job_queue SET status = 'DONE' WHERE id = <id>;
""")

# ══════════════════════════════════════════════════════════════
# 6. DEMONSTRATING CONCURRENT TRANSACTIONS IN SQLite
# ══════════════════════════════════════════════════════════════
section("6. Observing Isolation (SQLite Demo)")

db_path = "/tmp/isolation_demo.db"
import os
if os.path.exists(db_path): os.remove(db_path)

setup = sqlite3.connect(db_path)
setup.execute("CREATE TABLE counter (val INTEGER)")
setup.execute("INSERT INTO counter VALUES (100)")
setup.commit()
setup.close()

results = {}

def reader_thread():
    c = sqlite3.connect(db_path, isolation_level="DEFERRED")
    c.execute("BEGIN")
    val_before = c.execute("SELECT val FROM counter").fetchone()[0]
    time.sleep(0.15)   # wait for writer to commit
    val_after = c.execute("SELECT val FROM counter").fetchone()[0]
    c.commit()
    c.close()
    results["reader"] = (val_before, val_after)

def writer_thread():
    time.sleep(0.05)  # let reader start first
    c = sqlite3.connect(db_path)
    c.execute("UPDATE counter SET val = 999")
    c.commit()
    c.close()

t1 = threading.Thread(target=reader_thread)
t2 = threading.Thread(target=writer_thread)
t1.start(); t2.start()
t1.join();  t2.join()

rb, ra = results["reader"]
print(f"\n  Reader saw val BEFORE writer committed : {rb}")
print(f"  Reader saw val AFTER  writer committed : {ra}")
print(f"  Non-repeatable read occurred?          : {rb != ra}")
print("""
  SQLite in DEFERRED mode is READ COMMITTED by default.
  For REPEATABLE READ semantics, use: BEGIN IMMEDIATE or BEGIN EXCLUSIVE.
  PostgreSQL: SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
""")

os.remove(db_path)
