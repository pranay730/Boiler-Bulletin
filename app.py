import hmac
import hashlib
import time
from urllib.error import HTTPError
from pillow_heif import register_heif_opener
from flyer_tools import EXTRAS, fingerprints, qr_info
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from io import BytesIO
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

import click
from PIL import Image, ImageOps, UnidentifiedImageError
from flask import (
    Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for,
)

import flyer_generation
import flyer_review
import instagram_sync
import instagram_watchlist

register_heif_opener()
app = Flask(__name__)
app.jinja_env.globals["extras"] = EXTRAS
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
FLYER_DETAILS = ("title", "starts_at", "end_time", "location", "admission", "registration")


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
            **{key: "TEXT NOT NULL DEFAULT ''" for key in EXTRAS},
            "image_url": "TEXT NOT NULL DEFAULT ''",
            "image_alt": "TEXT NOT NULL DEFAULT ''",
            "rsvp_url": "TEXT NOT NULL DEFAULT ''",
            "end_time": "TEXT NOT NULL DEFAULT ''",
            "rejected": "INTEGER NOT NULL DEFAULT 0",
            "approved": "INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1))",
            "flyer_generated": "INTEGER NOT NULL DEFAULT 0",
            "flyer_needs_review": "INTEGER NOT NULL DEFAULT 0",
            "public_id": "TEXT NOT NULL DEFAULT ''",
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
        g.db.execute("CREATE TABLE IF NOT EXISTS scan_cache (key TEXT PRIMARY KEY, result TEXT, created REAL)")
        g.db.execute("""CREATE TABLE IF NOT EXISTS flyer_index (
            event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
            digest TEXT, hashes TEXT)""")
        g.db.execute("""CREATE TRIGGER IF NOT EXISTS forget_flyer AFTER DELETE ON flyers
                       BEGIN DELETE FROM flyer_index WHERE event_id=OLD.event_id; END""")
        g.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS events_public_id ON events(public_id) WHERE public_id != ''")
        g.db.execute("""CREATE TRIGGER IF NOT EXISTS assign_event_public_id AFTER INSERT ON events
                       WHEN NEW.public_id = '' BEGIN UPDATE events SET public_id=lower(hex(randomblob(16)))
                       WHERE id=NEW.id; END""")
        if g.db.execute("SELECT 1 FROM events WHERE public_id = '' LIMIT 1").fetchone():
            with g.db:
                g.db.execute("UPDATE events SET public_id=lower(hex(randomblob(16))) WHERE public_id = ''")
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


@app.template_filter()
def display_time(value):
    return datetime.strptime(value, "%H:%M").strftime("%I:%M %p").lstrip("0")


@app.template_filter()
def full_event_date(value):
    date = datetime.fromisoformat(value)
    return f"{date:%A, %B} {date.day}, {date.year}"


def event_values(data):
    values = {}
    limits = dict(zip(FIELDS, (120, 32, 160, 30, 3000, 2048, 2048, 250, 2048)))
    for field in FIELDS:
        value = data.get(field, "")
        if not isinstance(value, str) or len(value.strip()) > limits[field]:
            raise ValueError(f"Invalid or too long: {field.replace('_', ' ')}.")
        values[field] = value.strip()
    if "starts_at" not in data and "date" in data:
        values["starts_at"] = f"{data['date']}T{data.get('time', '')}"
    for key in EXTRAS:
        detail = data.get(key, "")
        if not isinstance(detail, str) or len(detail.strip()) > 200:
            raise ValueError(f"Check {EXTRAS[key].lower()}.")
        values[key] = detail.strip()
    end = data.get("end_time", "")
    if end:
        try:
            if datetime.strptime(end, "%H:%M").strftime("%H:%M") != end:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("Enter a valid end time.") from None
    values["end_time"] = end or ""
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


INSERT_EVENT = f"""
    INSERT INTO events (title, starts_at, end_time, location, category, description, source_url, image_url, image_alt, rsvp_url, source_key, {", ".join(EXTRAS)})
    VALUES (:title, :starts_at, :end_time, :location, :category, :description, :source_url, :image_url, :image_alt, :rsvp_url, :source_key, {", ".join(":" + k for k in EXTRAS)})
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
    day = request.args.get("day", "upcoming")
    if day not in ("today", "upcoming", "all"):
        day = "upcoming"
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
            event[field] for field in ("title", "location", "description", "category", "organizer")
        ).casefold()
    ]
    event_groups = [
        (date, list(group)) for date, group in groupby(events, key=lambda event: event["starts_at"][:10])
    ]
    return render_template(
        "index.html", events=events, event_groups=event_groups, categories=CATEGORIES, query=query,
        category=category, day=day,
    )


def published_event(public_id):
    event = db().execute(EVENT_SELECT + " WHERE public_id=? AND published=1 AND rejected=0", (public_id,)).fetchone()
    if event is None:
        abort(404)
    return event


@app.get("/events/<public_id>")
def event_detail(public_id):
    event = published_event(public_id)
    return render_template("event-detail.html", event=event, calendars=calendar_links(event))


def calendar_data(event):
    start = datetime.fromisoformat(event["starts_at"]).replace(tzinfo=CAMPUS_TIME)
    end = None
    if event["end_time"]:
        hour, minute = map(int, event["end_time"].split(":"))
        candidate = start.replace(hour=hour, minute=minute)
        if candidate < start:
            candidate += timedelta(days=1)
        if candidate > start:
            end = candidate
    details = [event["description"]] if event["description"] else []
    details.extend(f"{label}: {event[key]}" for key, label in EXTRAS.items() if event[key])
    if event["rsvp_url"]:
        details.append(f"RSVP: {event['rsvp_url']}")
    return start, end, "\n".join(details)


def utc_stamp(value):
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def calendar_links(event):
    start, end, description = calendar_data(event)
    page_url = url_for("event_detail", public_id=event["public_id"], _external=True)
    # Web calendar forms expect an end time. Describe the editable default explicitly.
    missing_end = end is None
    start_utc = start.astimezone(timezone.utc)
    end_utc = end.astimezone(timezone.utc) if end else start_utc + timedelta(hours=1)
    body = description[:800] + ("…" if len(description) > 800 else "")
    body = "\n\n".join(part for part in (body, "End time was not provided. Adjust the suggested one-hour duration as needed." if missing_end else "",
                                             f"Event details: {page_url}") if part)
    google = urlencode({"action": "TEMPLATE", "text": event["title"],
                        "dates": f"{utc_stamp(start_utc)}/{utc_stamp(end_utc)}",
                        "details": body, "location": event["location"], "ctz": str(CAMPUS_TIME)})
    outlook = urlencode({"path": "/calendar/action/compose", "rru": "addevent", "allday": "false",
                         "subject": event["title"], "body": body, "location": event["location"],
                         "startdt": start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "enddt": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")})
    return {"google": "https://calendar.google.com/calendar/render?" + google,
            "outlook": "https://outlook.office.com/calendar/deeplink/compose?" + outlook,
            "outlook_personal": "https://outlook.live.com/calendar/0/deeplink/compose?" + outlook,
            "missing_end": missing_end}


def calendar_text(value):
    return value.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,")


def calendar_line(line):
    """Fold iCalendar lines at 75 octets without splitting a UTF-8 character."""
    parts = []
    current = ""
    size = 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            parts.append(current)
            current, size = " ", 1
        current += char
        size += width
    parts.append(current)
    return "\r\n".join(parts)


@app.get("/events/<public_id>/calendar.ics")
def event_calendar(public_id):
    event = published_event(public_id)
    start, end, description = calendar_data(event)
    url = url_for("event_detail", public_id=public_id, _external=True)

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Boiler Bulletin//Campus Events//EN",
             "CALSCALE:GREGORIAN", "BEGIN:VEVENT", f"UID:{public_id}@boilerbulletin",
             f"DTSTAMP:{utc_stamp(datetime.now(timezone.utc))}", f"DTSTART:{utc_stamp(start)}"]
    if end:
        lines.append(f"DTEND:{utc_stamp(end)}")
    lines.extend([f"SUMMARY:{calendar_text(event['title'])}", f"LOCATION:{calendar_text(event['location'])}",
                  f"DESCRIPTION:{calendar_text(description)}", f"URL:{url}",
                  "END:VEVENT", "END:VCALENDAR"])
    return Response("\r\n".join(calendar_line(line) for line in lines) + "\r\n",
                    content_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="boiler-bulletin-{public_id}.ics"'})


@app.context_processor
def template_helpers():
    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    return {"csrf_token": csrf_token, "flyer_service": {
        "cloudflare": "Cloudflare Workers AI", "openai": "OpenAI"
    }.get(flyer_review.provider()) if flyer_review.credentials() else None}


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
        with Image.open(BytesIO(contents), formats=("JPEG", "PNG", "WEBP", "HEIF")) as image:
            if image.width * image.height > 24_000_000 or getattr(image, "is_animated", False):
                raise ValueError("Upload a still image up to 24 megapixels.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((2400, 2400))
            output = BytesIO()
            image.save(output, format="WEBP", quality=90)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("Upload a valid JPEG, PNG, WebP, or HEIC flyer.") from None


def reserve_public_scan(scope="scan", per_address=5, daily=100):
    # Serialize reservations across workers sharing the same SQLite file.
    hour = int(datetime.now(CAMPUS_TIME).timestamp()) // 3600
    address = hmac.digest(app.secret_key.encode(), (scope + (request.remote_addr or "")).encode(), "sha256")
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("CREATE TABLE IF NOT EXISTS flyer_scans (hour INTEGER, address BLOB)")
        if "scope" not in {row["name"] for row in connection.execute("PRAGMA table_info(flyer_scans)")}:
            connection.execute("ALTER TABLE flyer_scans ADD COLUMN scope TEXT DEFAULT 'scan'")
        connection.execute("DELETE FROM flyer_scans WHERE hour < ?", (hour - 23,))
        total, local = connection.execute(
            "SELECT count(*), count(*) FILTER (WHERE hour=? AND address=?) FROM flyer_scans WHERE scope=?",
            (hour, address, scope),
        ).fetchone()
        if total >= daily or local >= per_address:
            return False
        connection.execute("INSERT INTO flyer_scans VALUES (?, ?, ?)", (hour, address, scope))
    return True


@app.post("/submit/scan")
def student_scan():
    if not app.secret_key:
        abort(503)
    check_csrf()
    return scan_flyer(public=True)


@app.post("/admin/flyer-summary")
def flyer_summary():
    return scan_flyer(public=False)


def scan_flyer(*, public):
    try:
        image = read_flyer(request.files.get("flyer"))
    except ValueError as error:
        return {"error": str(error)}, 400
    if image is None and public:
        return {"error": "Choose a flyer to upload."}, 400
    if image is None:
        row = db().execute("SELECT image FROM flyers WHERE event_id = ?",
                           (request.form.get("event_id", type=int),)).fetchone()
        if not row:
            return {"error": "Upload a flyer first."}, 400
        image = row["image"]
    token = flyer_review.credentials()
    if not token:
        return {"error": "Autofill is unavailable. Enter the details manually."}, 503
    today = datetime.now(CAMPUS_TIME).date()
    digest, hashes = fingerprints(image)
    cache_key = f"v2:{flyer_review.provider()}:{os.getenv('FLYER_MODEL', '')}:{today}:{digest}"
    connection = db()
    with connection:
        connection.execute("DELETE FROM scan_cache WHERE created < ?", (time.time()-86400,))
        cached = connection.execute("SELECT result FROM scan_cache WHERE key=?", (cache_key,)).fetchone()
    regenerate = not public and request.form.get("regenerate") == "1"
    if cached and not regenerate:
        values = json.loads(cached["result"])
    else:
        for attempt in range(2):
            allowed = reserve_public_scan() if public else reserve_public_scan("admin", 50, 100)
            if not allowed:
                return {"error": "Autofill limit reached. You can still enter details manually."}, 429
            try:
                values = flyer_review.extract(image, token, CATEGORIES, today, regenerate)
                break
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                transient = isinstance(exc, OSError) and (not isinstance(exc, HTTPError) or exc.code >= 500)
                if attempt or not transient:
                    return {"error": "Couldn’t read the flyer. Retry or enter details manually."}, 502
                time.sleep(.35)
        if not any(values.get(k) for k in flyer_review.FIELDS):
            return {"error": "No single event identified. Check the flyer and enter details manually."}, 422
        if regenerate:
            if not values.get("description"):
                return {"error": "No new description available. Keep or edit the current one."}, 422
            return {"description": values["description"]}
        link, note = qr_info(image)
        if link:
            values["rsvp_url"] = link
        if note:
            values["qr_note"] = note
        with connection:
            connection.execute("INSERT OR REPLACE INTO scan_cache VALUES (?, ?, ?)",
                               (cache_key, json.dumps(values), time.time()))
    exclude = None if public else request.form.get("event_id", type=int)
    images = flyer_review.image_matches(connection, digest, hashes, exclude, public)
    return {"values": values, "today": today.isoformat(), "image_matches": images}


@app.post("/submit/possible-duplicates")
def public_duplicates():
    check_csrf()
    return possible_duplicates(public=True)


@app.post("/admin/possible-duplicates")
def possible_duplicates(public=False):
    data = request.form
    return {"matches": flyer_review.matches(
        db(), data.get("title", ""), data.get("date", ""), data.get("time", ""),
        data.get("location", ""), None if public else data.get("event_id", type=int),
        public, data.get("rsvp_url", ""), data.get("organizer", ""),
    )}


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
        if not reserve_public_scan("submit", 12, 500):
            return render_template("submit.html", values=values, categories=CATEGORIES,
                                   error="Submission limit reached. Please try again later."), 429
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            recent = hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()
            key = f"student:{recent}"
            if connection.execute("SELECT 1 FROM events WHERE source_key=? AND rejected=0", (key,)).fetchone():
                flash("This event has already been submitted.")
                return redirect(url_for("submit_event"), code=303)
            if connection.execute("SELECT 1 FROM events WHERE source_key=?", (key,)).fetchone():
                key += ":" + secrets.token_hex(8)
            cursor = connection.execute(
                INSERT_EVENT, dict(event, source_key=key),
            )
            if flyer is not None:
                connection.execute("INSERT INTO flyers VALUES (?, ?)", (cursor.lastrowid, flyer))
                flyer_review.index_image(connection, cursor.lastrowid, flyer)
            if handle:
                instagram_watchlist.add_accounts(connection, [(handle, "submission")])
        flash("Event sent to the curator for review.")
        return redirect(url_for("submit_event"), code=303)
    return render_template("submit.html", values=values, categories=CATEGORIES)


@app.post("/submit/preview")
def card_preview():
    check_csrf()
    try:
        values = event_values(request.form)
        image = read_flyer(request.files.get("flyer"))
    except ValueError as error:
        return {"error": str(error)}, 400
    if image:
        import base64
        values["image_url"] = "data:image/webp;base64," + base64.b64encode(image).decode()
    else:
        values["image_url"] = ""
    return render_template("event-card.html", event=dict(values, id="preview"), compact=True)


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
    related = []
    if current:
        found = flyer_review.matches(db(), current["title"], current["starts_at"][:10],
                                     current["starts_at"][11:16], current["location"], current["id"],
                                     rsvp=current["rsvp_url"], organizer=current["organizer"])
        if current["has_flyer"]:
            image = db().execute("SELECT image FROM flyers WHERE event_id=?", (current["id"],)).fetchone()
            found.extend(flyer_review.image_matches(db(), *fingerprints(image["image"]), current["id"], False))
        for match_id in dict.fromkeys(item["id"] for item in found):
            related.append(get_event(match_id))
    return render_template(
        "admin.html", event=current, candidates=candidates, requests_only=requests_only, related=related,
        can_generate_flyer=bool(flyer_review.credentials("cloudflare")),
        flyer_version=flyer_details_version(current) if current else None,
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


def review_flyer_redirect(event_id):
    endpoint = "requests_inbox" if request.form.get("queue") == "requests" else "admin"
    return redirect(url_for(endpoint, event=event_id), code=303)


def save_review_flyer(connection, event_id, flyer, *, generated=False):
    connection.execute("INSERT OR REPLACE INTO flyers VALUES (?, ?)", (event_id, flyer))
    flyer_review.index_image(connection, event_id, flyer)
    connection.execute(
        "UPDATE events SET flyer_generated = ?, flyer_needs_review = 0 WHERE id = ?", (int(generated), event_id),
    )


def can_prepare_flyer(event):
    return event["approved"] and not event["published"] and not event["rejected"]


def needs_generated_flyer(event):
    return not event["has_flyer"] or (event["flyer_generated"] and event["flyer_needs_review"])


@app.post("/admin/events/<int:event_id>/generate-flyer")
def generate_event_flyer(event_id):
    event = get_event(event_id)
    if not can_prepare_flyer(event) or not needs_generated_flyer(event):
        flash("Flyer generation is for approved, private events that still need a flyer.")
        return review_flyer_redirect(event_id)
    token = flyer_review.credentials("cloudflare")
    if not token:
        flash("Flyer generation is unavailable. You can upload a flyer in Edit details.")
        return review_flyer_redirect(event_id)

    fields = ("title", "category", "starts_at", "end_time", "location", "admission", "registration", "description")
    title, category, starts_at, end_time, location, admission, registration, description = (event[key] for key in fields)
    time_range = display_time(starts_at[11:16])
    if end_time:
        time_range += f" to {display_time(end_time)}"
    try:
        flyer = flyer_generation.generate(token, title, category, full_event_date(starts_at),
                                          f"{time_range} ET", location, admission, registration, description=description)
    except (OSError, ValueError, KeyError, TypeError, Image.DecompressionBombError):
        flash("Flyer generation failed. Try again or upload a flyer in Edit details.")
        return review_flyer_redirect(event_id)

    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = get_event(event_id)
        if (not can_prepare_flyer(current) or not needs_generated_flyer(current)
                or any(event[key] != current[key] for key in fields)):
            flash("The event changed during generation. Review its current details before trying again.")
            return review_flyer_redirect(event_id)
        save_review_flyer(connection, event_id, flyer, generated=True)
    flash("Flyer generated. Preview it before publishing.")
    return review_flyer_redirect(event_id)


@app.post("/admin/events/<int:event_id>/review-flyer")
def review_event_flyer(event_id):
    try:
        flyer = read_flyer(request.files.get("flyer"))
    except ValueError as error:
        flash(str(error))
        return review_flyer_redirect(event_id)
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        event = get_event(event_id)
        if not can_prepare_flyer(event) or (event["has_flyer"] and not event["flyer_needs_review"]):
            flash("The event changed. Check the current flyer.")
        elif flyer is not None:
            save_review_flyer(connection, event_id, flyer)
            flash("Flyer saved. Preview it before publishing.")
        elif (request.form.get("confirm") and event["has_flyer"] and not event["flyer_generated"]
                and request.form.get("details") == flyer_details_version(event)):
            connection.execute("UPDATE events SET flyer_needs_review = 0 WHERE id = ?", (event_id,))
            flash("Flyer confirmed.")
        else:
            flash("Check the current event details and flyer before continuing.")
    return review_flyer_redirect(event_id)


def flyer_details_version(event):
    details = [event[key] for key in FLYER_DETAILS]
    return hashlib.sha256(json.dumps(details).encode()).hexdigest()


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
            connection.execute("BEGIN IMMEDIATE")
            if event is None:
                cursor = connection.execute(INSERT_EVENT, dict(values, source_key=None))
                event_id = cursor.lastrowid
            else:
                current = get_event(event_id)
                details_changed = current["has_flyer"] and any(current[key] != values[key] for key in FLYER_DETAILS)
                removes_flyer = bool(request.form.get("remove_flyer"))
                if flyer is None and current["published"] and current["has_flyer"] and (details_changed or removes_flyer):
                    return render_template(
                        "edit.html", event=current, values=request.form, categories=CATEGORIES,
                        error="Unpublish the event or upload an updated flyer before changing flyer details.",
                    ), 409
                connection.execute(f"""
                    UPDATE events SET title=:title, starts_at=:starts_at, end_time=:end_time, location=:location,
                        category=:category, description=:description, source_url=:source_url,
                        image_url=:image_url, image_alt=:image_alt, rsvp_url=:rsvp_url,
                        {", ".join(k + "=:" + k for k in EXTRAS)}
                    WHERE id=:id
                """, dict(values, id=event_id))
                if details_changed:
                    connection.execute("UPDATE events SET flyer_needs_review = 1 WHERE id = ?", (event_id,))
            if flyer is not None:
                save_review_flyer(connection, event_id, flyer)
            elif request.form.get("remove_flyer"):
                connection.execute("DELETE FROM flyers WHERE event_id = ?", (event_id,))
                connection.execute(
                    "UPDATE events SET flyer_generated = 0, flyer_needs_review = 0 WHERE id = ?", (event_id,),
                )
        flash("Event saved.")
        return redirect(url_for("edit_event", event_id=event_id), code=303)
    return render_template(
        "edit.html", event=event, values=event or {}, categories=CATEGORIES,
    )


@app.post("/admin/events/<int:event_id>/<action>")
def change_event(event_id, action):
    connection = db()
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        event = get_event(event_id)
        if action == "delete":
            connection.execute("DELETE FROM events WHERE id = ?", (event_id,))
            flash("Event deleted.")
            return redirect(url_for("admin"), code=303)
        if action not in ("approve", "publish", "unpublish", "reject", "undo"):
            abort(404)
        queue = request.form.get("queue")
        destination = (url_for("requests_inbox" if queue == "requests" else "admin",
                               event=event_id if action == "approve" else None)
                       if queue else url_for("edit_event", event_id=event_id))
        previous = [event["approved"], event["published"], event["rejected"]]
        approved, published, rejected = previous
        if action == "undo":
            decision = session.pop("review_undo", None)
            if not decision or len(decision) != 3 or decision[0] != event_id or decision[1] != previous:
                abort(409)
            state = decision[2]
        elif action == "approve" and not any(previous):
            state = [1, 0, 0]
        elif action == "reject" and not published and not rejected:
            state = [0, 0, 1]
        elif action == "unpublish" and published:
            state = [approved, 0, 0]
        elif action == "publish" and not published and not rejected:
            if not approved or not event["has_flyer"]:
                flash("Approve this event and attach a flyer before publishing.")
                return redirect(destination, code=303)
            if event["flyer_needs_review"]:
                flash("Resolve the flyer update before publishing.")
                return redirect(destination, code=303)
            if event["starts_at"][:10] < datetime.now(CAMPUS_TIME).date().isoformat():
                flash("Update the event date before publishing.")
                return redirect(url_for("edit_event", event_id=event_id), code=303)
            state = [1, 1, 0]
        else:
            flash("This event was already updated. Check the current queue.")
            return redirect(destination, code=303)

        connection.execute(
            "UPDATE events SET approved = ?, published = ?, rejected = ? WHERE id = ?", (*state, event_id),
        )
        if state[0] and not approved:
            account = connection.execute(
                "SELECT handle FROM instagram_event_accounts WHERE event_id = ?", (event_id,),
            ).fetchone()
            if account:
                instagram_watchlist.add_accounts(connection, [(account["handle"], "instagram-flyer")])
    if action in ("approve", "publish", "reject") and queue:
        session["review_undo"] = [event_id, state, previous]
    elif action != "undo":
        session.pop("review_undo", None)
    flash({
        "approve": "Event approved. Review the flyer before publishing.",
        "publish": "Event published.",
        "unpublish": "Event moved back to the queue.",
        "reject": "Event rejected.",
        "undo": "Decision reversed.",
    }[action])
    return redirect(destination, code=303)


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
