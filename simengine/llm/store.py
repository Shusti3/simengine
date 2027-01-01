"""The answer store: every model answer is kept under the hash of its request.

A request is one decision event: the model, its settings, the prompt text, and
who met the situation when (household, day, step, sample name). Asking for the
same event again returns the stored answer and costs nothing. That gives three
things: a run can be replayed exactly, a run that stopped can resume without
paying twice, and a fork replays its unchanged past for free. The same prompt
on another day is another event, so it gets its own answer.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading


def request_key(model: str, params: str, system: str, user: str, sample: str) -> str:
    h = hashlib.sha256()
    for part in (model, params, system, user, sample):
        h.update(part.encode())
        h.update(b"\x00")
    return h.hexdigest()


class AnswerStore:
    def __init__(self, path: str = ":memory:", keep_prompts: bool = True):
        self.path = path
        self.keep_prompts = keep_prompts
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._db.executescript("""
            create table if not exists answers(
                key text primary key, model text, kind text, text text, served_by text, stop text,
                tokens_in integer, tokens_out integer, cost_nano integer, user text);
            create table if not exists batches(
                batch_id text primary key, provider text, model text, state text, keys text);
        """)

    def get(self, key: str):
        row = self._db.execute(
            "select text, served_by, stop, tokens_in, tokens_out, cost_nano from answers where key=?",
            (key,)).fetchone()
        return row

    def put(self, key, model, kind, text, served_by, stop, tokens_in, tokens_out, cost_nano, user=""):
        with self._lock:
            self._db.execute(
                "insert or ignore into answers values (?,?,?,?,?,?,?,?,?,?)",
                (key, model, kind, text, served_by, stop, tokens_in, tokens_out, cost_nano,
                 user if self.keep_prompts else ""))
            self._db.commit()

    def count(self) -> int:
        return self._db.execute("select count(*) from answers").fetchone()[0]

    def spent_nano(self, model: str | None = None) -> int:
        q = "select coalesce(sum(cost_nano),0) from answers"
        return self._db.execute(q + (" where model=?" if model else ""), (model,) if model else ()).fetchone()[0]

    def samples(self, kind: str | None = None, limit: int = 5):
        """A few stored prompts with their answers, for the report."""
        q = "select kind, model, user, text from answers where user<>''"
        args = ()
        if kind:
            q += " and kind=?"
            args = (kind,)
        return self._db.execute(q + " order by key limit ?", args + (limit,)).fetchall()

    # ---- batches that were sent and not yet read (so a restart re-attaches and does not pay again)
    def open_batches(self, provider: str, model: str):
        rows = self._db.execute(
            "select batch_id, keys from batches where provider=? and model=? and state='open'",
            (provider, model)).fetchall()
        return [(b, json.loads(k)) for b, k in rows]

    def note_batch(self, batch_id, provider, model, keys):
        with self._lock:
            self._db.execute("insert or replace into batches values (?,?,?,?,?)",
                             (batch_id, provider, model, "open", json.dumps(keys)))
            self._db.commit()

    def close_batch(self, batch_id):
        with self._lock:
            self._db.execute("update batches set state='read' where batch_id=?", (batch_id,))
            self._db.commit()

    def close(self):
        self._db.close()

    def __del__(self):
        try:
            self._db.close()
        except Exception:
            pass
