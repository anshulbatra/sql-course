"""Shared helpers for the SQL course — SQLite in-memory DB + pretty printer."""

import sqlite3


def section(title):
    print(f"\n{'═' * 62}")
    print(f"  {title}")
    print(f"{'═' * 62}")


def subsection(title):
    print(f"\n  ── {title}")


def connect(pragmas: bool = True) -> sqlite3.Connection:
    """Return a fresh in-memory SQLite connection."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    if pragmas:
        conn.execute("PRAGMA foreign_keys = ON")
    return conn


def run(conn: sqlite3.Connection, sql: str, params=None, label: str = ""):
    """Execute SQL and pretty-print a result table."""
    if label:
        print(f"\n  [{label}]")
    try:
        cur = conn.execute(sql, params or [])
        if cur.description is None:
            return
        cols = [d[0] for d in cur.description]
        rows = [tuple(r) for r in cur.fetchall()]
        if not rows:
            print("  (no rows)")
            return
        widths = [
            max(len(c), max(len(str(v)) if v is not None else 4 for v in col_vals))
            for c, col_vals in zip(cols, zip(*rows))
        ]
        sep = "  " + "-+-".join("-" * w for w in widths)
        header_fmt = "  " + " | ".join(f"{{:<{w}}}" for w in widths)
        print(header_fmt.format(*cols))
        print(sep)
        for row in rows:
            print(header_fmt.format(*[str(v) if v is not None else "NULL" for v in row]))
    except sqlite3.Error as e:
        print(f"  ERROR: {e}")


def script(conn: sqlite3.Connection, sql: str):
    """Execute a multi-statement SQL script (no output)."""
    conn.executescript(sql)
