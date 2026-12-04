from contextlib import contextmanager

import psycopg2
from psycopg2 import pool

from .config import DB_DSN

_pool = None


def init_pool():
    global _pool
    if _pool is None:
        _pool = pool.SimpleConnectionPool(1, 8, DB_DSN)
    return _pool


@contextmanager
def get_conn():
    p = init_pool()
    conn = p.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        p.putconn(conn)
