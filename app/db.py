"""SQLite 存储：题目、作答（含草稿）与演算树节点。"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS problems(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  p_json TEXT NOT NULL,
  q_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  problem_id INTEGER NOT NULL REFERENCES problems(id),
  student TEXT NOT NULL,
  submitted INTEGER NOT NULL DEFAULT 0,
  final_text TEXT,
  created_at TEXT NOT NULL,
  submitted_at TEXT
);
CREATE TABLE IF NOT EXISTS nodes(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  attempt_id INTEGER NOT NULL REFERENCES attempts(id),
  parent_id INTEGER REFERENCES nodes(id),
  p_json TEXT NOT NULL,
  q_json TEXT NOT NULL,
  cond_type TEXT,          -- NULL / 'eq'(x=a) / 'neq'(x≠a)，相对父节点的分支条件
  cond_value TEXT,         -- 有理数，如 "3/2"
  step_status TEXT NOT NULL DEFAULT 'valid',  -- valid / invalid / stale
  step_message TEXT NOT NULL DEFAULT '',
  leaf_answer_json TEXT,   -- {"type": "...", "values": ["a/b", ...]}
  leaf_status TEXT,        -- NULL / correct / incorrect / stale
  leaf_message TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
"""


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class DB:
    def __init__(self, path):
        self.path = path
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # ---------------- 题目 ----------------
    def create_problem(self, title, p_json, q_json):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO problems(title, p_json, q_json, created_at) VALUES(?,?,?,?)",
                (title, p_json, q_json, now()),
            )
            return cur.lastrowid

    def list_problems(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM problems ORDER BY id DESC")]

    def get_problem(self, pid):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM problems WHERE id=?", (pid,)).fetchone()
            return dict(r) if r else None

    # ---------------- 作答 ----------------
    def create_attempt(self, problem_id, student):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO attempts(problem_id, student, created_at) VALUES(?,?,?)",
                (problem_id, student, now()),
            )
            return cur.lastrowid

    def get_attempt(self, aid):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM attempts WHERE id=?", (aid,)).fetchone()
            return dict(r) if r else None

    def list_attempts(self, problem_id=None):
        sql = ("SELECT a.*, p.title AS problem_title FROM attempts a "
               "JOIN problems p ON p.id=a.problem_id")
        args = ()
        if problem_id:
            sql += " WHERE a.problem_id=?"
            args = (problem_id,)
        sql += " ORDER BY a.id DESC"
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql, args)]

    def mark_submitted(self, aid, final_text):
        with self.connect() as conn:
            conn.execute(
                "UPDATE attempts SET submitted=1, final_text=?, submitted_at=? WHERE id=?",
                (final_text, now(), aid),
            )

    # ---------------- 演算树节点 ----------------
    def add_node(self, attempt_id, parent_id, p_json, q_json,
                 cond_type=None, cond_value=None,
                 step_status="valid", step_message=""):
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO nodes(attempt_id, parent_id, p_json, q_json, cond_type,"
                " cond_value, step_status, step_message, created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (attempt_id, parent_id, p_json, q_json, cond_type, cond_value,
                 step_status, step_message, now()),
            )
            return cur.lastrowid

    def get_nodes(self, attempt_id):
        """返回 {id: dict}，键为节点 id。"""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM nodes WHERE attempt_id=? ORDER BY id", (attempt_id,)
            ).fetchall()
        return {r["id"]: dict(r) for r in rows}

    def update_node(self, nid, **fields):
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.connect() as conn:
            conn.execute(f"UPDATE nodes SET {cols} WHERE id=?",
                         (*fields.values(), nid))

    def delete_nodes(self, ids):
        if not ids:
            return
        qs = ",".join("?" for _ in ids)
        with self.connect() as conn:
            conn.execute(f"DELETE FROM nodes WHERE id IN ({qs})", tuple(ids))


def dumps_poly(poly_json_obj):
    return json.dumps(poly_json_obj, ensure_ascii=False)


def loads(s):
    return json.loads(s)
