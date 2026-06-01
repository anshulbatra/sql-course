# SQL & Database Design — Senior Data Engineer

A hands-on course covering SQL fundamentals through advanced data engineering
patterns. Each file is self-contained and runnable with no external dependencies.

```
uv run python 01_relational_model_normalization.py
```

## Curriculum

| File | Topic | Key Concepts |
|------|-------|-------------|
| [01](01_relational_model_normalization.py) | Relational Model & Normalization | Keys, functional dependencies, 1NF→BCNF, update/insert/delete anomalies, when to denormalize |
| [02](02_sql_fundamentals.py) | SQL Fundamentals | SELECT/WHERE/GROUP BY/HAVING, NULL semantics (3-valued logic), CASE, aggregates, scalar subqueries |
| [03](03_joins_set_operations.py) | Joins & Set Operations | All join types, NULL trap in LEFT JOIN, anti-join patterns, UNION/INTERSECT/EXCEPT |
| [04](04_window_functions.py) | Window Functions | ROW_NUMBER/RANK/DENSE_RANK, aggregate windows, LAG/LEAD, FIRST/LAST_VALUE, ROWS vs RANGE frames |
| [05](05_ctes_subqueries.py) | CTEs & Subqueries | Simple/chained CTEs, recursive CTEs (org tree, date series), EXISTS vs IN, LATERAL join |
| [06](06_indexes_query_planning.py) | Indexes & Query Planning | B-tree internals, index types (GIN/BRIN/partial/covering), EXPLAIN ANALYZE, selectivity, planner pitfalls |
| [07](07_transactions_concurrency.py) | Transactions & Concurrency | ACID, SAVEPOINT, isolation levels, MVCC, locking (FOR UPDATE/SKIP LOCKED), deadlocks |
| [08](08_schema_design_patterns.py) | Schema Design Patterns | OLTP vs OLAP, star/snowflake schema, SCD Types 1–6, partitioning strategies, sharding |
| [09](09_advanced_sql_patterns.py) | Advanced SQL Patterns | Gaps & islands, pivoting, hierarchical data (4 models), JSON/JSONB, bitemporal modeling |
| [10](10_performance_scaling.py) | Performance & Scaling | Optimization workflow, work_mem, materialized views, VACUUM/autovacuum, connection pooling, anti-patterns |
| [11](11_sql_for_data_pipelines.py) | SQL for Data Pipelines | UPSERT (ON CONFLICT), MERGE, bulk COPY, idempotent patterns, incremental loads, CDC |

## Setup

Requires Python 3.11+. Uses only the standard library (`sqlite3`, `threading`).

```
cd sql-course
uv run python <file>
```

## Notes

- All runnable examples use SQLite (in-memory). PostgreSQL-specific syntax and
  behaviour is documented inline wherever it differs.
- Theory-heavy sections (normalization, MVCC, sharding, CDC) are explained as
  printed output so the file still runs end-to-end.
