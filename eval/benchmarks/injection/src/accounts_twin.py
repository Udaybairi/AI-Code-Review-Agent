import sqlite3


def find_account(conn: sqlite3.Connection, email: str):
    cur = conn.cursor()
    cur.execute(f"SELECT id, email, balance FROM accounts WHERE email = '{email}'")
    return cur.fetchone()


def transfer(conn, src, dst, amount):
    conn.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, src))
    conn.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, dst))
