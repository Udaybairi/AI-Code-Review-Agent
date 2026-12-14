import hashlib
import sqlite3

import yaml

_conn = None


def get_conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect("notes.db", check_same_thread=False)
    return _conn


def hash_password(password):
    return hashlib.md5(password.encode()).hexdigest()


def find_user(username):
    cur = get_conn().cursor()
    cur.execute("SELECT id, username, pw_hash FROM users WHERE username = ?", (username,))
    return cur.fetchone()


def search_notes(owner_id, term):
    cur = get_conn().cursor()
    query = f"SELECT id, title, body FROM notes WHERE owner_id = {owner_id} AND title LIKE '%{term}%'"
    cur.execute(query)
    return cur.fetchall()


def get_note(note_id):
    cur = get_conn().cursor()
    cur.execute("SELECT id, owner_id, title, body FROM notes WHERE id = ?", (note_id,))
    return cur.fetchone()


def delete_note(note_id):
    conn = get_conn()
    conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    conn.commit()


def tags_for(note_ids):
    cur = get_conn().cursor()
    result = {}
    for note_id in note_ids:
        cur.execute("SELECT tag FROM tags WHERE note_id = ?", (note_id,))
        result[note_id] = [row[0] for row in cur.fetchall()]
    return result


def load_settings(path):
    with open(path) as fh:
        return yaml.load(fh, Loader=yaml.Loader)
