"""Trusted local CSV snapshots, validated together under the store lock.

Each file is a full replacement. Publish it by atomic rename. A changed value
needs a newer Unix second for its key. No credentials or HTTP write API.
"""
from __future__ import annotations

import csv
from pathlib import Path
import re
import sqlite3

from .db import transaction
from .policy import TTL_SECONDS, local_time


_HEADERS = (("product_id", "node", "qty", "asof"), ("node", "city", "days", "fee_paise", "asof"))
_NODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_CITY = re.compile(r"[a-z]+(?:[ -][a-z]+)*")
_INT = re.compile(r"[0-9]{1,12}")


def _number(text, maximum):
    if not _INT.fullmatch(text) or int(text) > maximum:
        raise ValueError("Invalid snapshot number.")
    return int(text)


def _signature(paths):
    return tuple((s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
                 for s in (path.stat() for path in paths))


def _read(path, stock, products, stamp, history):
    fields = _HEADERS[0 if stock else 1]
    rows = {}
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        header = next(reader, [])
        if sorted(header) != sorted(fields):
            raise ValueError("Expected columns "+", ".join(fields)+".")
        indexes = [header.index(k) for k in fields]
        for line in reader:
            if len(line) != len(fields):
                raise ValueError("Wrong column count.")
            key1,key2,*values,raw_stamp = [line[i].strip() for i in indexes]
            node = key2 if stock else key1
            if not _NODE.fullmatch(node):
                raise ValueError("Invalid node.")
            if stock:
                if key1 not in products:
                    raise ValueError("Unknown product ID.")
                data = (_number(values[0],2_147_483_647),)
            else:
                key2 = " ".join(key2.lower().split())
                key2 = {"bangalore":"bengaluru","new delhi":"delhi"}.get(key2,key2)
                if len(key2)>80 or not _CITY.fullmatch(key2):
                    raise ValueError("Invalid city.")
                data = (_number(values[0],365), _number(values[1],2_147_483_647))
            key = (key1,key2)
            if key in rows:
                raise ValueError("Duplicate snapshot key.")
            asof = _number(raw_stamp,99_999_999_999)
            if not 0 <= stamp-asof <= TTL_SECONDS:
                raise ValueError("Snapshot timestamp is stale or in the future.")
            record = (*data,asof)
            previous = history.get(key)
            if previous and (previous[-1]>asof or (previous[-1]==asof and previous!=record)):
                raise ValueError("Older or conflicting snapshot version.")
            rows[key] = record
    return rows


def _install(conn, stock, routes):
    # Clear omitted inventory, retaining zero-quantity parent keys for any
    # previous holds. No allocation can use one of these orphaned keys.
    with transaction(conn,write=True):
        conn.execute("DELETE FROM routes")
        conn.execute("""DELETE FROM stock WHERE NOT EXISTS (
            SELECT 1 FROM holds h WHERE h.product_id=stock.product_id AND h.node=stock.node)""")
        conn.execute("UPDATE stock SET qty=0")
        conn.executemany("""INSERT INTO stock(product_id,node,qty,asof) VALUES(?,?,?,?)
            ON CONFLICT(product_id,node) DO UPDATE SET qty=excluded.qty,asof=excluded.asof""",
            ((*key,*v) for key,v in stock.items()))
        conn.executemany("INSERT INTO routes(node,city,days,fee_paise,asof) VALUES(?,?,?,?,?)",
                         ((*key,*v) for key,v in routes.items()))


class SnapshotFeed:
    """An unchanged healthy pair costs two file stats. Use one instance per store."""
    def __init__(self,stock_path,routes_path):
        if not stock_path or not routes_path:
            raise ValueError("Provide both stock and routes files.")
        self.paths = (Path(stock_path),Path(routes_path))
        self.available = False
        self.error = ""
        self.revision = 0
        self._signature = None
        self._failed = None
        self._expires = 0
        self._history = ({},{})

    def refresh(self,conn,now,initial=False):
        stamp = int(local_time(now).timestamp())
        signature = None
        try:
            signature = _signature(self.paths)
            # A bad file is retried at most once per second while unchanged.
            # Any new publication is checked on the next store request.
            if not initial and not self.available and self._failed == (signature,stamp):
                return False
            if not initial and self.available and signature==self._signature and stamp<=self._expires:
                return False
            products = {r[0] for r in conn.execute("SELECT product_id FROM products")}
            stock = _read(self.paths[0],True,products,stamp,self._history[0])
            routes = _read(self.paths[1],False,None,stamp,self._history[1])
            if signature!=_signature(self.paths):
                raise ValueError("Snapshot changed during read.")
            _install(conn,stock,routes)
        except (ValueError,OSError,sqlite3.Error,csv.Error) as exc:
            # Never disclose paths or raw spreadsheet values to a browser.
            detail = str(exc) if type(exc) is ValueError else "Cannot read both CSV snapshots."
            if initial:
                self.error = detail
                raise ValueError(detail) from None
            self._failed = (signature,stamp)
            changed = self.available or detail!=self.error
            if self.available or self.revision==0:
                _install(conn,{}, {})
            self.available, self.error = False, detail
            self.revision += int(changed)
            return changed

        # Tombstones prevent the same or an older version from resurrecting
        # keys removed from full snapshots. Once stale they cannot be replayed.
        for old,new in zip(self._history,(stock,routes)):
            for key in old.keys()-new.keys():
                then = old[key][-1]
                if stamp-then>TTL_SECONDS:
                    del old[key]
                else:
                    old[key]=(None,then)
            old.update(new)
        self._expires=min((v[-1] for rows in (stock,routes) for v in rows.values()),
                          default=stamp)+TTL_SECONDS
        self._failed=None
        self._signature=signature
        self.revision+=1
        self.available,self.error=True,""
        return True
