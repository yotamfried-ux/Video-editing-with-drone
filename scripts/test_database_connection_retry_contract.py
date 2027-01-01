#!/usr/bin/env python3
"""One refused or dropped database connection must not end a run (live run c53824a2), and nothing may be sent twice."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import psycopg

from integrations import pg_client

DROPPED = "connection failed: server closed the connection unexpectedly"
waits: list[float] = []
pg_client.time.sleep = waits.append


def connecting(*results):
    left = list(results)
    calls = []

    def connect(dsn, **options):
        calls.append(options)
        result = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(result, Exception):
            raise result
        return result
    psycopg.connect = connect
    waits.clear()
    return calls


def refused(text: str) -> int:
    calls = connecting(psycopg.OperationalError(text))
    try:
        pg_client._connect("x")
    except psycopg.OperationalError:
        return len(calls)
    raise AssertionError("the error was hidden")


class Connection:
    def __init__(self, error=None):
        self.error, self.sent = error, 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return self

    def execute(self, *_):
        self.sent += 1
        if self.error:
            raise self.error

    def fetchall(self):
        return [{"id": 1}]


good = Connection()
calls = connecting(psycopg.OperationalError(DROPPED), psycopg.OperationalError(DROPPED), good)
client = pg_client.PgClient(dsn="x")
assert client.table("pipeline_runs").select("id").execute().data == [{"id": 1}]
assert len(calls) == 3 and waits == [1, 2] and good.sent == 1
print("PASS a dropped connection is opened again and the statement is sent once")

assert refused(DROPPED) == len(pg_client._CONNECT_WAITS_SEC) + 1 and 30 <= sum(waits) <= 120
print("PASS a database that stays away is reported after about a minute")

assert refused('password authentication failed for user "x"') == 1 and not waits
print("PASS wrong settings are reported at once")

broken = Connection(psycopg.OperationalError(DROPPED))
calls = connecting(broken)
try:
    client.rpc("f", {}).execute()
except psycopg.OperationalError:
    pass
else:
    raise AssertionError("the error was hidden")
assert broken.sent == 1 and len(calls) == 1
print("PASS a statement that was already sent is not repeated")
