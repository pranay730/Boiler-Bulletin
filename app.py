import hmac
import json
import os
import secrets
import sqlite3
from datetime import datetime
from io import BytesIO
from itertools import groupby
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import click
from PIL import Image, ImageOps, UnidentifiedImageError
from flask import (
    Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for,
)

import instagram_sync
import instagram_watchlist

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY"),
    ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD"),
    DATABASE=os.environ.get("EVENT_DB", str(Path(app.instance_path) / "events.sqlite3")),
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=6 * 1024 * 1024,
)

CAMPUS_TIME = ZoneInfo("America/Indiana/Indianapolis")
CATEGORIES = ("Arts", "Career", "Clubs", "Food", "Sports", "Wellness", "Other")
FIELDS = ("title", "starts_at", "location", "category", "description", "source_url", "image_url", "image_alt", "rsvp_url")
FLYER_LIMIT = 5 * 1024 * 1024


def db():
    if "db" not in g:
        path = Path(app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(path)
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.row_factory = sqlite3.Row
        g.db.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                starts_at TEXT NOT NULL,
                location TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                source_url TEXT NOT NULL,
                image_url TEXT NOT NULL DEFAULT '',
                image_alt TEXT NOT NULL DEFAULT '',
                source_key TEXT UNIQUE,
                published INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1))
            )
        """)
        event_columns = {
            "image_url": "TEXT NOT NULL DEFAULT ''",
            "image_alt": "TEXT NOT NULL DEFAULT ''",
            "rsvp_url": "TEXT NOT NULL DEFAULT ''",
            "rejected": "INTEGER NOT NULL DEFAULT 0",
        }
        columns = {row["name"] for row in g.db.execute("PRAGMA table_info(events)")}
        if event_columns.keys() - columns:
            with g.db:
                g.db.execute("BEGIN IMMEDIATE")
                columns = {row["name"] for row in g.db.execute("PRAGMA table_info(events)")}
                for column, definition in event_columns.items():
                    if column not in columns:
                        g.db.execute(f"ALTER TABLE events ADD COLUMN {column} {definition}")
        g.db.execute("""
            CREATE TABLE IF NOT EXISTS flyers (
                event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
                image BLOB NOT NULL
            )
        """)
        instagram_watchlist.initialize(g.db)
    return g.db


@app.teardown_appcontext
def close_db(_error):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


@app.template_filter()
def schedule_day(value):
    date = datetime.fromisoformat(value)
    return f"{date:%A, %B} {date.day}"


@app.template_filter()
def campus_date(value):
    return datetime.fromisoformat(value).strftime("%a, %b %d · %I:%M %p")


def event_values(data):
    values = {}
    limits = dict(zip(FIELDS, (120, 32, 160, 30, 3000, 2048, 2048, 250, 2048)))
    for field in FIELDS:
        value = data.get(field, "")
        if not isinstance(value, str) or len(value.strip()) > limits[field]:
            raise ValueError(f"Invalid or too long: {field.replace('_', ' ')}.")
        values[field] = value.strip()
    if not values["title"] or not values["location"]:
        raise ValueError("Enter an event title and location.")
    try:
        starts = datetime.fromisoformat(values["starts_at"])
        if starts.tzinfo is not None or "T" not in values["starts_at"]:
            raise ValueError
    except ValueError:
        raise ValueError("Enter a date and time in Purdue campus time.") from None
    values["starts_at"] = starts.isoformat(timespec="minutes")
    if values["category"] not in CATEGORIES:
        raise ValueError("Choose a category.")
    for field, label in (("source_url", "source"), ("image_url", "image"), ("rsvp_url", "RSVP")):
        if not values[field]:
            continue
        try:
            source = urlsplit(values[field])
            if source.scheme not in ("http", "https") or not source.hostname or source.username is not None:
                raise ValueError
        except ValueError:
            raise ValueError(f"Enter a valid HTTP or HTTPS {label} URL.") from None
    return values


INSERT_EVENT = """
    INSERT INTO events (title, starts_at, location, category, description, source_url, image_url, image_alt, rsvp_url, source_key)
    VALUES (:title, :starts_at, :location, :category, :description, :source_url, :image_url, :image_alt, :rsvp_url, :source_key)
"""


EVENT_SELECT = """
    SELECT events.*, EXISTS(SELECT 1 FROM flyers WHERE event_id = events.id) AS has_flyer
    FROM events
"""


@app.get("/")
def index():
    now = datetime.now(CAMPUS_TIME)
    today = now.date().isoformat()
    query = request.args.get("q", "").strip()[:120]
    category = request.args.get("category", "")
    day = request.args.get("day", "today")
    if day not in ("today", "upcoming", "all"):
        day = "today"
    published = EVENT_SELECT + " WHERE published = 1"
    date_filter = "" if day == "all" else " AND starts_at >= ?"
    events = db().execute(
        published + date_filter + " ORDER BY starts_at, id",
        () if day == "all" else (today,),
    ).fetchall()
    events = [
        event for event in events
        if (not category or event["category"] == category)
        and (day != "today" or event["starts_at"].startswith(today))
        and query.casefold() in " ".join(
            event[field] for field in ("title", "location", "description", "category")
        ).casefold()
    ]
    event_groups = [
        (date, list(group)) for date, group in groupby(events, key=lambda event: event["starts_at"][:10])
    ]
    return render_template(
        "index.html", events=events, event_groups=event_groups, categories=CATEGORIES, query=query,
        category=category, day=day,
    )


@app.context_processor
def template_helpers():
    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    return {"csrf_token": csrf_token}


@app.before_request
def guard_admin():
    if not request.path.startswith("/admin"):
        return
    if not app.secret_key or not app.config["ADMIN_PASSWORD"]:
        return render_template("login.html", unavailable=True), 503
    if request.endpoint != "login" and not session.get("admin"):
        return redirect(url_for("login"), code=303)
    if request.method == "POST":
        check_csrf()


def check_csrf():
    token = session.get("csrf")
    submitted = request.form.get("csrf", "")
    if not token or not hmac.compare_digest(token.encode(), submitted.encode()):
        abort(400)


def read_flyer(upload):
    if not upload:
        return None
    return normalize_flyer(upload.stream)


def normalize_flyer(stream):
    contents = stream.read(FLYER_LIMIT + 1)
    if len(contents) > FLYER_LIMIT:
        raise ValueError("Upload a flyer of 5 MB or less.")
    try:
        with Image.open(BytesIO(contents), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 24_000_000 or getattr(image, "is_animated", False):
                raise ValueError("Upload a still image up to 24 megapixels.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((2400, 2400))
            output = BytesIO()
            image.save(output, format="WEBP", quality=90)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("Upload a valid JPEG, PNG, or WebP flyer.") from None


@app.route("/submit", methods=["GET", "POST"])
def submit_event():
    if not app.secret_key:
        abort(503)
    values = {}
    if request.method == "POST":
        check_csrf()
        values = request.form
        try:
            event = event_values(values)
            instagram = values.get("instagram", "").strip()
            handle = instagram_watchlist.instagram_handle(instagram) if instagram else None
            flyer = read_flyer(request.files.get("flyer"))
        except ValueError as error:
            return render_template("submit.html", values=values, categories=CATEGORIES, error=error), 400
        connection = db()
        with connection:
            cursor = connection.execute(
                INSERT_EVENT, dict(event, source_key=f"student:{secrets.token_hex(16)}"),
            )
            if flyer is not None:
                connection.execute("INSERT INTO flyers VALUES (?, ?)", (cursor.lastrowid, flyer))
            if handle:
                instagram_watchlist.add_accounts(connection, [(handle, "submission")])
        flash("Event sent to the curator for review.")
        return redirect(url_for("submit_event"), code=303)
    return render_template("submit.html", values=values, categories=CATEGORIES)


@app.get("/flyers/<int:event_id>")
def flyer_image(event_id):
    row = db().execute("""
        SELECT image, published FROM flyers JOIN events ON events.id = flyers.event_id
        WHERE event_id = ?
    """, (event_id,)).fetchone()
    if row is None or (not row["published"] and not session.get("admin")):
        abort(404)
    return Response(row["image"], mimetype="image/webp", headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@app.route("/admin/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        password = request.form.get("password", "")
        if hmac.compare_digest(password.encode(), app.config["ADMIN_PASSWORD"].encode()):
            session.clear()
            session["admin"] = True
            return redirect(url_for("admin"), code=303)
        return render_template("login.html", error="Incorrect password."), 401
    return render_template("login.html")


@app.post("/admin/logout")
def logout():
    session.clear()
    return redirect(url_for("index"), code=303)


@app.get("/admin")
def admin():
    requests_only = request.endpoint == "requests_inbox"
    after = request.args.get("after", 0, type=int)
    pending = EVENT_SELECT + " WHERE published = 0 AND rejected = 0"
    if requests_only:
        pending += " AND source_key LIKE 'student:%'"
    candidates = db().execute(pending + " ORDER BY id").fetchall()
    selected = request.args.get("event", type=int)
    current = next((event for event in candidates if event["id"] == selected), None)
    if current is None:
        current = next((event for event in candidates if event["id"] > after), None)
    return render_template(
        "admin.html", event=current, candidates=candidates, requests_only=requests_only,
    )


@app.get("/admin/requests", endpoint="requests_inbox")
def requests_inbox():
    return admin()


@app.get("/admin/published")
def published_events():
    events = db().execute(EVENT_SELECT + " WHERE published = 1 ORDER BY starts_at, id").fetchall()
    return render_template("published.html", events=events)


def get_event(event_id):
    event = db().execute(EVENT_SELECT + " WHERE id = ?", (event_id,)).fetchone()
    if event is None:
        abort(404)
    return event


@app.route("/admin/events/new", methods=["GET", "POST"])
@app.route("/admin/events/<int:event_id>", methods=["GET", "POST"])
def edit_event(event_id=None):
    event = get_event(event_id) if event_id is not None else None
    if request.method == "POST":
        try:
            values = event_values(request.form)
            flyer = read_flyer(request.files.get("flyer"))
        except ValueError as error:
            return render_template(
                "edit.html", event=event, values=request.form, categories=CATEGORIES, error=error,
            ), 400
        connection = db()
        with connection:
            if event is None:
                cursor = connection.execute(INSERT_EVENT, dict(values, source_key=None))
                event_id = cursor.lastrowid
            else:
                connection.execute("""
                    UPDATE events SET title=:title, starts_at=:starts_at, location=:location,
                        category=:category, description=:description, source_url=:source_url,
                        image_url=:image_url, image_alt=:image_alt, rsvp_url=:rsvp_url
                    WHERE id=:id
                """, dict(values, id=event_id))
            if flyer is not None:
                connection.execute("INSERT OR REPLACE INTO flyers VALUES (?, ?)", (event_id, flyer))
            elif request.form.get("remove_flyer"):
                connection.execute("DELETE FROM flyers WHERE event_id = ?", (event_id,))
        flash("Event saved.")
        return redirect(url_for("edit_event", event_id=event_id), code=303)
    return render_template(
        "edit.html", event=event, values=event or {}, categories=CATEGORIES,
    )


@app.post("/admin/events/<int:event_id>/<action>")
def change_event(event_id, action):
    event = get_event(event_id)
    connection = db()
    with connection:
        if action == "delete":
            connection.execute("DELETE FROM events WHERE id = ?", (event_id,))
            flash("Event deleted.")
            return redirect(url_for("admin"), code=303)
        if action not in ("publish", "unpublish", "reject", "undo"):
            abort(404)
        if action == "publish":
            if event["starts_at"][:10] < datetime.now(CAMPUS_TIME).date().isoformat():
                flash("Update the event date before publishing.")
                return redirect(url_for("edit_event", event_id=event_id), code=303)
        if action == "undo":
            expected = session.pop("review_undo", None)
            if not expected or expected[0] != event_id:
                abort(409)
            old_published, old_rejected = expected[1:]
            published, rejected = 0, 0
        else:
            old_published, old_rejected = (1, 0) if action == "unpublish" else (0, 0)
            published, rejected = int(action == "publish"), int(action == "reject")

        changed = connection.execute("""
            UPDATE events SET published = ?, rejected = ?
            WHERE id = ? AND published = ? AND rejected = ?
        """, (published, rejected, event_id, old_published, old_rejected)).rowcount
    if not changed:
        flash("This event was already updated. Check the current queue.")
    else:
        if action in ("publish", "reject") and request.form.get("queue"):
            session["review_undo"] = [event_id, published, rejected]
        flash({
            "publish": "Event published.",
            "unpublish": "Event moved back to the queue.",
            "reject": "Event rejected.",
            "undo": "Decision reversed. Event moved back to the queue.",
        }[action])
    queue = request.form.get("queue")
    if queue:
        return redirect(url_for("requests_inbox" if queue == "requests" else "admin"), code=303)
    return redirect(url_for("edit_event", event_id=event_id), code=303)


@app.cli.command("import-events")
@click.argument("file", type=click.File("r", encoding="utf-8"))
def import_events(file):
    """Import a JSON list of normalized events into the review queue."""
    try:
        items = json.load(file)
        if not isinstance(items, list):
            raise ValueError("Expected a JSON list of events.")
        entries = []
        for index, item in enumerate(items, start=1):
            try:
                if not isinstance(item, dict):
                    raise ValueError("Expected an event object.")
                key = item.get("source_key")
                if not isinstance(key, str) or not key.strip() or len(key) > 300:
                    raise ValueError("Provide a stable source_key of at most 300 characters.")
                entries.append(dict(event_values(item), source_key=key.strip()))
            except ValueError as error:
                raise ValueError(f"Event {index}: {error}") from error
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    connection = db()
    with connection:
        result = connection.executemany(
            INSERT_EVENT + " ON CONFLICT(source_key) DO NOTHING", entries,
        )
    click.echo(f"Imported {result.rowcount} drafts. Skipped {len(entries) - result.rowcount} duplicates.")


instagram_sync.register(app, db, event_values, INSERT_EVENT, CAMPUS_TIME, CATEGORIES, normalize_flyer)

instagram_watchlist.register(app, db)
