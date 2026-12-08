"""Local development adapter, not DynamoDB or AWS parity evidence."""
import sqlite3
from contextlib import closing
from pathlib import Path
from order_core import DuplicateOrder,StorageUnavailable

class SQLiteStore:
    def __init__(self,path):
        self.path=Path(path)
    def initialize(self):
        # Deliberate one-time setup. Do not silently adopt an existing DB.
        with self.path.open("xb"):pass
        with closing(sqlite3.connect(self.path,timeout=2)) as con:
            with con:
                con.execute("CREATE TABLE orders (id TEXT PRIMARY KEY NOT NULL, quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 10), total INTEGER NOT NULL CHECK(total = quantity * 425))")
    def create(self,order):
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=rw",uri=True,timeout=2)) as con:
                with con:
                    cur=con.execute("INSERT INTO orders(id,quantity,total) VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",
                        (order["id"],order["quantity"],order["total_cents"]))
                    if cur.rowcount!=1:raise DuplicateOrder()
        except sqlite3.Error as exc:
            raise StorageUnavailable() from exc
    def snapshot(self):
        with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True,timeout=2)) as con:
            con.execute("PRAGMA query_only=ON")
            return [list(x) for x in con.execute("SELECT id,quantity,total FROM orders ORDER BY id")]
