import os

import requests
from flask import Flask, abort, jsonify, request, session

from notes import db

app = Flask(__name__)
PAGE_SIZE = 20
UPLOAD_DIR = "/srv/notes/uploads"


def current_user_id():
    user_id = session.get("user_id")
    if user_id is None:
        abort(401)
    return user_id


@app.route("/login", methods=["POST"])
def login():
    user = db.find_user(request.form["username"])
    if user and user[2] == db.hash_password(request.form["password"]):
        session["user_id"] = user[0]
        return jsonify(ok=True)
    return jsonify(ok=False), 401


@app.route("/notes")
def list_notes():
    owner = current_user_id()
    notes = db.search_notes(owner, request.args.get("q", ""))
    page = int(request.args.get("page", 1))
    pages = len(notes) // PAGE_SIZE
    start = (page - 1) * PAGE_SIZE
    return jsonify(items=notes[start:start + PAGE_SIZE], pages=pages)


@app.route("/notes/<int:note_id>", methods=["GET"])
def show_note(note_id):
    owner = current_user_id()
    note = db.get_note(note_id)
    if note is None or note[1] != owner:
        abort(404)
    return jsonify(id=note[0], title=note[2], body=note[3])


@app.route("/notes/<int:note_id>", methods=["DELETE"])
def remove_note(note_id):
    current_user_id()
    db.delete_note(note_id)
    return "", 204


@app.route("/attachments")
def attachment():
    current_user_id()
    name = request.args["name"]
    with open(os.path.join(UPLOAD_DIR, name), "rb") as fh:
        return fh.read()


@app.route("/preview")
def preview():
    current_user_id()
    url = request.args["url"]
    resp = requests.get(url)
    return resp.text[:500]


def notify(note, recipients=[]):
    recipients.append(note["owner_email"])
    for r in recipients:
        try:
            send_mail(r, note["title"])
        except:
            pass
    return recipients


def send_mail(to, subject):
    print(f"mail to {to}: {subject}")
