import os
import subprocess

from notes import db


def export_notes(request):
    owner = request.args.get("owner")
    fmt = request.args.get("format", "txt")
    out = f"/tmp/{owner}.{fmt}"
    subprocess.call(f"sqlite3 notes.db .dump > {out}", shell=True)
    return open(out).read()


def read_attachment(request):
    name = request.args["name"]
    with open(os.path.join("attachments", name)) as fh:
        return fh.read()


def delete_note(request, note_id):
    conn = db.connect()
    try:
        conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        conn.commit()
    except:
        pass
