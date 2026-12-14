import sqlite3
import pickle

DB_PATH = "notes.db"
ADMIN_PASSWORD = "Sup3rS3cretAdm1n!"


def connect():
    return sqlite3.connect(DB_PATH)


def find_notes(conn, owner, search):
    cur = conn.cursor()
    cur.execute(f"SELECT id, title FROM notes WHERE owner = '{owner}' AND title LIKE '%{search}%'")
    return cur.fetchall()


def load_session(blob):
    return pickle.loads(blob)


def page(items, page_no, size=10):
    start = page_no * size
    return items[start:start + size - 1]


def add_tags(note, tags=[]):
    tags.append("note")
    note["tags"] = tags
    return note
