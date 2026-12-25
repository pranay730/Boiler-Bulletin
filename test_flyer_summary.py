import base64
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from html import unescape
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from app import app, db, INSERT_EVENT, event_values


class FlyerSummaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = patch.dict(app.config, TESTING=True, SECRET_KEY="test", ADMIN_PASSWORD="test",
                            DATABASE=str(Path(directory.name) / "test.db"))
        config.start()
        self.addCleanup(config.stop)
        self.client = app.test_client()
        self.url = "/admin/flyer-summary"
        self.image = Path("examples/study-break-flyer.webp").read_bytes()
        with self.client.session_transaction() as session:
            session.update(admin=True, csrf="test")

    def upload(self):
        return self.client.post(self.url, data={"csrf": "test", "flyer": (BytesIO(self.image), "a.webp")})

    @patch.dict(os.environ, CLOUDFLARE_ACCOUNT_ID="a" * 32, CLOUDFLARE_API_TOKEN="test",
                OPENAI_API_KEY="", INSTAGRAM_GRAPH_VERSION="v27.0", INSTAGRAM_USER_ID="1",
                INSTAGRAM_ACCESS_TOKEN="test")
    @patch("instagram_sync.request_json")
    @patch("instagram_sync.urlopen")
    @patch("instagram_sync.recent_posts")
    def test_instagram_cloudflare_import(self, posts, download, api):
        now = datetime.now(timezone.utc)
        event_day = now.date() + timedelta(days=2)
        urls = ["https://example.com/cover.webp", "https://example.com/flyer.webp"]
        posts.return_value = [{
            "id": "42", "caption": "Join our Purdue club for chess.",
            "permalink": "https://www.instagram.com/p/chess/", "timestamp": now.isoformat(),
            "children": {"data": [{"media_type": "IMAGE", "media_url": url} for url in urls]},
        }]
        download.side_effect = lambda *args, **kwargs: BytesIO(self.image)
        flyer = {"title": "Chess Night", "location": "Purdue Memorial Union", "category": "Clubs",
                 "event_kind": "single", "time_text": "6 PM–8 PM", "date_text": event_day.strftime("%B %d, %Y")}
        api.side_effect = [{"success": True, "result": {"response": json.dumps(result)}} for result in
                           ({"event_kind": "unrelated"}, flyer) * 2]
        runner = app.test_cli_runner()
        command = ["sync-instagram", "--source", "meta", "--account", "purduechess"]

        limited = runner.invoke(args=[*command, "--scan-limit", "1", "--dry-run"])
        self.assertEqual(limited.exit_code, 0, limited.output)
        self.assertIn("remaining posts deferred", limited.output)
        api.assert_not_called()
        dry = runner.invoke(args=[*command, "--dry-run"])
        self.assertEqual(dry.exit_code, 0, dry.output)
        self.assertIn("Drafts found: 1", dry.output)
        with app.app_context():
            self.assertEqual(db().execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
            self.assertEqual(db().execute("SELECT COUNT(*) FROM instagram_watchlist").fetchone()[0], 0)

        imported = runner.invoke(args=command)
        self.assertEqual(imported.exit_code, 0, imported.output)
        self.assertIn("Drafts imported: 1", imported.output)
        with app.app_context():
            self.assertEqual(tuple(db().execute("SELECT end_time, published FROM events").fetchone()), ("20:00", 0))
            self.assertEqual(db().execute("SELECT COUNT(*) FROM instagram_watchlist").fetchone()[0], 0)
            self.assertEqual(db().execute("SELECT COUNT(*) FROM flyer_index").fetchone()[0], 1)
            event_id = db().execute("SELECT id FROM events").fetchone()[0]
        self.assertIn(b"Original Instagram post", self.client.get("/admin").data)
        self.assertEqual(self.client.post(f"/admin/events/{event_id}/approve", data={"csrf": "test"}).status_code, 303)
        with app.app_context():
            self.assertEqual(tuple(db().execute("SELECT approved, published FROM events").fetchone()), (1, 0))
            self.assertEqual(db().execute("SELECT handle FROM instagram_watchlist").fetchone()[0], "purduechess")
        self.assertEqual(self.client.post(f"/admin/events/{event_id}/publish", data={"csrf": "test"}).status_code, 303)
        with app.app_context():
            self.assertEqual(db().execute("SELECT handle FROM instagram_watchlist").fetchone()[0], "purduechess")
        repeated = runner.invoke(args=command)
        self.assertEqual(repeated.exit_code, 0, repeated.output)
        self.assertIn("AI requests attempted: 0", repeated.output)

    def test_approval_keeps_event_private_until_flyer_is_published(self):
        date = (datetime.now(timezone.utc) + timedelta(days=2)).date()
        details = {"title": "Club Repair Night", "date": date.isoformat(), "time": "18:00",
                   "location": "Purdue Memorial Union", "category": "Clubs", "csrf": "test"}
        saved = self.client.post("/admin/events/new", data=details)
        edit = saved.location
        anonymous = app.test_client()

        def action(name):
            return self.client.post(f"{edit}/{name}", data={"csrf": "test", "queue": "all"})

        action("publish")
        self.assertIn(b"Approve event", self.client.get("/admin").data)
        action("approve")
        self.assertIn(b"Attach a flyer", self.client.get("/admin").data)
        action("undo")
        self.assertIn(b"Approve event", self.client.get("/admin").data)
        action("approve")
        action("publish")
        self.assertNotIn(b"Club Repair Night", anonymous.get("/").data)
        attached = self.client.post(edit, data=dict(details, flyer=(BytesIO(self.image), "flyer.webp")))
        self.assertEqual(attached.status_code, 303)
        self.assertIn(b"Preview and publish", self.client.get(edit).data)
        self.assertNotIn(b"Club Repair Night", anonymous.get("/").data)
        action("publish")
        self.assertIn(b"Club Repair Night", anonymous.get("/").data)
        action("undo")
        self.assertNotIn(b"Club Repair Night", anonymous.get("/").data)
        self.assertIn(b">Publish</button>", self.client.get("/admin").data)

    @patch.dict(os.environ, CLOUDFLARE_ACCOUNT_ID="a" * 32, CLOUDFLARE_API_TOKEN="test")
    @patch("flyer_generation.request_json")
    def test_generate_flyer_requires_approval_and_preserves_existing_flyer(self, api):
        date = (datetime.now(timezone.utc) + timedelta(days=2)).date()
        details = {"title": "Art Club Open Studio", "date": date.isoformat(), "time": "15:00",
                   "end_time": "17:00", "location": "Purdue Memorial Union", "category": "Arts",
                   "registration": "RSVP required", "csrf": "test"}
        edit = self.client.post("/admin/events/new", data=details).location
        action = edit + "/generate-flyer"
        anonymous = app.test_client()
        self.assertEqual(anonymous.post(action).status_code, 303)
        self.assertEqual(self.client.post(action).status_code, 400)
        self.client.post(action, data={"csrf": "test"})
        api.assert_not_called()
        self.client.post(edit + "/approve", data={"csrf": "test"})
        self.assertIn(b"Generate flyer", self.client.get("/admin").data)
        api.side_effect = [TimeoutError(), {
            "success": True, "result": {"image": base64.b64encode(self.image).decode()},
        }]
        failed = self.client.post(action, data={"csrf": "test"}, follow_redirects=True)
        self.assertIn(b"Flyer generation failed", failed.data)
        self.assertIn(b"Generate flyer", failed.data)
        result = self.client.post(action, data={"csrf": "test"}, follow_redirects=True)
        self.assertIn(b"Flyer generated", result.data)
        self.assertIn(b">Publish</button>", result.data)
        event_id = edit.rsplit("/", 1)[-1]
        url = f"/flyers/{event_id}"
        self.assertEqual(self.client.get(url).mimetype, "image/webp")
        self.assertEqual(anonymous.get(url).status_code, 404)
        self.client.post(action, data={"csrf": "test"})
        self.assertEqual(api.call_count, 2)
        self.client.post(edit + "/publish", data={"csrf": "test"})
        self.assertEqual(anonymous.get(url).status_code, 200)

    @patch.dict(os.environ, CLOUDFLARE_ACCOUNT_ID="a" * 32, CLOUDFLARE_API_TOKEN="test")
    def test_flyer_changes_require_refresh_or_confirmation(self):
        date = (datetime.now(timezone.utc) + timedelta(days=2)).date()
        details = {"title": "Craft Night", "date": date.isoformat(), "time": "18:00",
                   "location": "Purdue Memorial Union", "category": "Arts", "csrf": "test"}
        edit = self.client.post("/admin/events/new", data=details).location
        self.client.post(edit + "/approve", data={"csrf": "test"})
        with patch("flyer_generation.generate", return_value=self.image) as generate:
            self.client.post(edit + "/generate-flyer", data={"csrf": "test"})
            self.client.post(edit, data=dict(details, time="19:00"))
            page = self.client.get("/admin").data
            self.assertIn(b"Regenerate flyer", page)
            self.assertNotIn(b">Publish</button>", page)
            self.assertIn(b"Admission unverified", page)
            self.client.post(edit + "/publish", data={"csrf": "test"})
            self.assertNotIn(b"Craft Night", app.test_client().get("/").data)
            self.client.post(edit + "/generate-flyer", data={"csrf": "test"})
            self.assertEqual(generate.call_count, 2)
            self.assertIn(b"Ready to publish", self.client.get("/admin").data)

        self.client.post(edit, data=dict(details, time="19:00", flyer=(BytesIO(self.image), "flyer.webp")))
        self.client.post(edit, data=dict(details, time="20:00"))
        page = self.client.get("/admin").data
        self.assertIn(b"Confirm flyer matches", page)
        version = re.search(rb'name="details" value="([^"]+)"', page).group(1).decode()
        self.client.post(edit, data=dict(details, time="21:00"))
        self.client.post(edit + "/review-flyer", data={"csrf": "test", "confirm": "1", "details": version})
        page = self.client.get("/admin").data
        self.assertIn(b"Confirm flyer matches", page)
        version = re.search(rb'name="details" value="([^"]+)"', page).group(1).decode()
        self.client.post(edit + "/review-flyer", data={"csrf": "test", "confirm": "1", "details": version})
        self.client.post(edit + "/publish", data={"csrf": "test"})
        self.assertIn(b"Craft Night", app.test_client().get("/").data)
        self.assertEqual(self.client.post(edit, data=dict(details, time="22:00")).status_code, 409)

    def test_queue_upload_attaches_a_flyer_after_approval(self):
        date = (datetime.now(timezone.utc) + timedelta(days=2)).date()
        details = {"title": "Club Callout", "date": date.isoformat(), "time": "17:00",
                   "location": "Purdue Memorial Union", "category": "Clubs", "csrf": "test"}
        edit = self.client.post("/admin/events/new", data=details).location
        upload = edit + "/review-flyer"
        self.client.post(upload, data={"csrf": "test", "flyer": (BytesIO(self.image), "flyer.webp")})
        self.assertNotIn(b"Ready to publish", self.client.get("/admin").data)
        self.client.post(edit + "/approve", data={"csrf": "test"})
        self.client.post(upload, data={"csrf": "test", "flyer": (BytesIO(self.image), "flyer.webp")})
        self.assertIn(b"Ready to publish", self.client.get("/admin").data)

    def clear_cache(self):
        with app.app_context(), db() as connection:
            connection.execute("DELETE FROM scan_cache")

    def test_guards(self):
        self.assertEqual(app.test_client().post(self.url).status_code, 303)
        self.assertEqual(self.client.post(self.url).status_code, 400)
        with patch.dict(os.environ, FLYER_PROVIDER="openai", OPENAI_API_KEY=""):
            self.assertEqual(self.upload().status_code, 503)

    @patch.dict(os.environ, FLYER_PROVIDER="openai", OPENAI_API_KEY="test")
    @patch("instagram_sync.request_json")
    def test_preview(self, api):
        values = dict(title="Game Night", date="2027-01-13", time="18:00", category="Clubs",
                      description="Join a board game table.", location="Union")
        part = {"type": "output_text", "text": json.dumps(values)}
        api.return_value = {"status": "completed", "output": [{"content": [part]}]}
        self.assertEqual(self.upload().json["values"], values)
        with app.app_context():
            self.assertEqual(db().execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
        self.clear_cache()
        part["text"] = json.dumps(dict(values, date="2027-02-30", time="24:90",
                                       location=None, category="Invalid"))
        partial = self.upload().json["values"]
        for field in ("date", "time", "location", "category"):
            self.assertEqual(partial[field], "")
        self.assertEqual(partial["title"], values["title"])
        self.clear_cache()
        part["text"] = json.dumps(dict.fromkeys(values))
        self.assertEqual(self.upload().status_code, 422)
        api.side_effect = TimeoutError()
        self.assertEqual(self.upload().status_code, 502)

    def test_matches(self):
        with app.app_context(), db() as connection:
            event = event_values(dict(title="Board Game Night", location="Union",
                                      category="Clubs", starts_at="2027-01-13T18:00"))
            connection.execute(INSERT_EVENT, dict(event, source_key=None))
            connection.execute(INSERT_EVENT, dict(event, source_key=None))
            connection.execute("UPDATE events SET rejected=1 WHERE id=2")
        url = "/admin/possible-duplicates"
        self.assertEqual(self.client.post(url).status_code, 400)
        self.assertEqual(app.test_client().post(url).status_code, 303)

        def check(**changes):
            data = dict(title="Board Games Night", date="2027-01-13", csrf="test")
            data.update(changes)
            return [row["id"] for row in self.client.post(url, data=data).json["matches"]]

        self.assertEqual(check(), [1])
        self.assertEqual(check(event_id=1), [])
        self.assertEqual(check(date="2027-01-14"), [])
        self.assertEqual(check(title="Chess", location="Union", time="18:00"), [1])
        self.assertEqual(check(title="BOARD Game Night!", date=""), [1])
        self.assertIn(b"Read event from flyer", self.client.get("/admin/events/new").data)

    @patch.dict(os.environ, FLYER_PROVIDER="openai", OPENAI_API_KEY="test")
    @patch("flyer_review.extract")
    def test_public_autofill(self, extract):
        extract.return_value = {"title": "Game Night"}
        client = app.test_client()
        self.assertIn(b'data-summary-url="/submit/scan"', client.get("/submit").data)
        with client.session_transaction() as session:
            token = session["csrf"]
        url = "/submit/scan"
        self.assertEqual(client.post(url).status_code, 400)
        self.assertEqual(client.post(url, data={"csrf": token, "event_id": 1}).status_code, 400)
        for i in range(6):
            self.clear_cache()
            response = client.post(url, data={"csrf": token, "flyer": (BytesIO(self.image), "x.webp")})
            self.assertEqual(response.status_code, 200 if i < 5 else 429)
        self.assertEqual(extract.call_count, 5)
        with app.app_context():
            self.assertEqual(db().execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    @patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "a"*32, "CLOUDFLARE_API_TOKEN": "test",
                             "OPENAI_API_KEY": "unused"}, clear=True)
    @patch("instagram_sync.request_json")
    def test_cloudflare_default(self, api):
        values = dict(title="Game Night", date="2023-12-03", date_text="December 3",
                      time="18:00", category="Clubs",
                      description="Play games. The event is free.", location="Union")
        api.return_value = {"success": True, "result": {"response": json.dumps(values)}}
        self.assertIn(b"Cloudflare Workers AI", self.client.get("/admin/events/new").data)
        self.assertNotIn(b"Cloudflare Workers AI", self.client.get("/submit").data)
        for path in ["/admin/flyer-summary", "/submit/scan"]:
            self.url = path
            parsed = self.upload().json["values"]
            self.assertEqual(parsed["title"], "Game Night")
            self.assertNotEqual(parsed["date"], "2023-12-03")
            self.assertEqual(parsed["date_text"], "December 3")
            self.assertEqual(parsed["description"], "Play games.")
            url, token, body = api.call_args.args
            self.assertTrue(url.startswith("https://api.cloudflare.com/"))
            self.assertEqual(token, "test")
            self.assertIn("data:image/webp;base64,", str(body))
        self.assertEqual(api.call_count, 1)
        self.clear_cache()
        api.return_value = {"success": False}
        self.assertEqual(self.upload().status_code, 502)
        self.assertEqual(api.call_count, 2)
        del os.environ["CLOUDFLARE_API_TOKEN"]
        self.assertEqual(self.upload().status_code, 503)
        self.assertIn(b"Autofill is offline", self.client.get("/submit").data)
        self.assertEqual(api.call_count, 2)

    def test_flyer_ranges(self):
        from flyer_review import flyer_range
        for text, expected in [
            ("10-2", ("10:00", "14:00")),
            ("10:30 – 2:15", ("10:30", "14:15")),
            ("10 to 2 p.m.", ("10:00", "14:00")),
            ("10 PM - 2 AM", ("22:00", "02:00")),
            ("18:00 to 20:00", ("18:00", "20:00")),
            ("22:00–02:00", ("22:00", "02:00")),
            ("1–4", ("13:00", "16:00")),
            ("12–2", ("12:00", "14:00")),
            ("8-10", None), ("10", None),
        ]:
            with self.subTest(text=text):
                self.assertEqual(flyer_range(text, ""), expected)

    def test_student_range_on_card(self):
        data = dict(csrf="test", title="Club fair", category="Clubs", location="Union",
                    date="2027-01-11", time="10:00", end_time="14:00")
        self.assertEqual(self.client.post("/submit", data=data).status_code, 303)
        with app.app_context(), db() as connection:
            connection.execute("UPDATE events SET published=1")
        self.assertIn("10:00 AM – 2:00 PM ET", self.client.get("/?day=all").text)
        self.assertIn('value="14:00"', self.client.get("/admin/events/1").text)

    def test_public_event_page_and_calendar(self):
        title = "Night Games, Friends & Fun"
        data = dict(csrf="test", title=title, category="Clubs", location="WALC 1055",
                    date="2027-01-15", time="22:00", end_time="02:00",
                    description="First line; bring a friend.\n" + "Boilermakers café " * 15)
        self.assertEqual(self.client.post("/submit", data=data).status_code, 303)
        with app.app_context(), db() as connection:
            event = connection.execute("SELECT id, public_id FROM events").fetchone()
            key = event["public_id"]
        guest = app.test_client()
        path = f"/events/{key}"
        self.assertEqual(guest.get(path).status_code, 404)
        self.assertEqual(guest.get(path + "/calendar.ics").status_code, 404)
        with app.app_context(), db() as connection:
            connection.execute("UPDATE events SET published=1")
        page = guest.get(path)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Night Games, Friends &amp; Fun", page.data)
        self.assertIn(b"Add to calendar", page.data)
        from app import calendar_links, published_event
        with app.test_request_context():
            links = calendar_links(published_event(key))
        google = parse_qs(urlsplit(links["google"]).query)
        self.assertEqual(google["dates"], ["20270116T030000Z/20270116T070000Z"])
        self.assertEqual(google["text"], [title])
        self.assertIn(unescape(links["google"]).replace("&", "&amp;").encode(), page.data)
        for provider, host in [("outlook", "outlook.office.com"), ("outlook_personal", "outlook.live.com")]:
            link = urlsplit(links[provider])
            self.assertEqual(link.hostname, host)
            params = parse_qs(link.query)
            self.assertEqual(params["startdt"], ["2027-01-16T03:00:00Z"])
            self.assertEqual(params["enddt"], ["2027-01-16T07:00:00Z"])
            self.assertEqual(params["subject"], [title])
        self.assertIn(path.encode(), guest.get("/?day=all").data)
        calendar = guest.get(path + "/calendar.ics")
        self.assertEqual(calendar.status_code, 200)
        self.assertTrue(calendar.content_type.startswith("text/calendar"))
        self.assertIn(b"DTSTART:20270116T030000Z\r\n", calendar.data)
        self.assertIn(b"DTEND:20270116T070000Z\r\n", calendar.data)
        self.assertIn(b"SUMMARY:Night Games\\, Friends & Fun", calendar.data)
        self.assertTrue(all(len(line) <= 75 for line in calendar.data.split(b"\r\n")))
        with app.app_context(), db() as connection:
            connection.execute("DELETE FROM events WHERE id=?", (event["id"],))
        self.assertEqual(self.client.post("/submit", data=dict(data, title="Different event", date="2027-07-15",
                                                               time="12:00", end_time="")).status_code, 303)
        with app.app_context(), db() as connection:
            replacement = connection.execute("SELECT public_id FROM events").fetchone()["public_id"]
            self.assertNotEqual(key, replacement)
            connection.execute("UPDATE events SET published=1")
        self.assertEqual(guest.get(path).status_code, 404)
        summer = guest.get(f"/events/{replacement}/calendar.ics")
        self.assertIn(b"DTSTART:20270715T160000Z\r\n", summer.data)
        self.assertNotIn(b"DTEND:", summer.data)
        with app.test_request_context():
            summer_links = calendar_links(published_event(replacement))
        summer_google = parse_qs(urlsplit(summer_links["google"]).query)
        self.assertEqual(summer_google["dates"], ["20270715T160000Z/20270715T170000Z"])
        self.assertIn("End time was not provided", summer_google["details"][0])

    def test_inferences(self):
        from datetime import date
        from flyer_tools import printed_date, venue
        from flyer_review import validate
        today = date(2026, 12, 21)
        self.assertEqual(printed_date("Fri, Jan 15", today)[0], "2027-01-15")
        self.assertFalse(printed_date("Tuesday, Jan 15", today)[0])
        self.assertFalse(printed_date("December 3", today)[0])
        self.assertEqual(printed_date("Every Wednesday starting Jan 13, 2027", today)[0], "2027-01-13")
        self.assertEqual(printed_date("Feb 12–14, 2027", today)[0], "2027-02-12")
        self.assertFalse(printed_date("Feb 12–30, 2027", today)[0])
        for kind in ("canceled", "postponed", "multiple", "unrelated"):
            self.assertFalse(validate({"event_kind": kind, "title": "Old event"}, [])["title"])
        undated = dict(event_kind="postponed", date_text="Date to be announced", title="Seed Swap", time_text="3–5 PM")
        self.assertEqual(validate(undated.copy(), [])["time"], "15:00")
        self.assertFalse(validate(dict(undated, status_text="POSTPONED"), [])["title"])
        self.assertEqual(venue("WALC 1132"), "Wilmeth Active Learning Center, Room 1132")
        for title, text, expected in [("Breakfast", "7–9", "07:00"), ("Dinner", "6–8", "18:00"),
                                      ("Concert", "noon", "12:00"), ("Fair","5 pm onwards","17:00"),
                                      ("Workshop","8-10","")]:
            self.assertEqual(validate(dict(title=title,time_text=text), [])["time"], expected)
        self.assertEqual(validate({"title": "Game Night", "description": "Play board games and enjoy free pizza."},
                                  [])["description"], "Play board games.")
        self.assertEqual(validate({"title": "Breakfast & Breathwork", "description": "Enjoy free breakfast and breathwork."},
                                  [])["description"], "Join us for Breakfast & Breathwork.")

    def test_qr(self):
        from PIL import Image
        import zxingcpp
        from flyer_tools import qr_info
        for url in ["https://forms.gle/test", "https://forms.gle.example.org/test", "javascript:alert(1)"]:
            code = zxingcpp.write_barcode(zxingcpp.BarcodeFormat.QRCode, url, 300, 300)
            height, width = memoryview(code).shape
            output = BytesIO()
            Image.frombytes("L", (width,height), bytes(code)).save(output, "PNG")
            link, note = qr_info(output.getvalue())
            self.assertEqual(link, url if url == "https://forms.gle/test" else "")
            self.assertTrue(note)

    def test_public_visibility_and_preview(self):
        data = dict(csrf="test", title="Club fair", category="Clubs", location="Union",
                    date="2027-01-11", time="10:00", organizer="Purdue Club", food="Pizza")
        preview = self.client.post("/submit/preview", data=data)
        self.assertIn("Purdue Club", preview.text)
        self.assertIn("Pizza", preview.text)
        self.assertNotIn("Pizza", self.client.get("/?day=all").text)
        for _ in range(2):
            self.assertEqual(self.client.post("/submit", data=data).status_code, 303)
        self.assertEqual(self.client.post("/submit/possible-duplicates", data=data).json["matches"], [])
        with app.app_context(), db() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
            connection.execute("UPDATE events SET published=1")
        self.assertEqual(len(self.client.post("/submit/possible-duplicates", data=data).json["matches"]), 1)

    def test_heic_and_similarity(self):
        from PIL import Image
        from app import normalize_flyer
        from flyer_tools import fingerprints, similar
        with Image.open(BytesIO(self.image)) as source:
            small = BytesIO()
            source.thumbnail((450,600))
            source.save(small, "HEIF")
        small.seek(0)
        converted = normalize_flyer(small)
        self.assertTrue(similar(fingerprints(self.image)[1], fingerprints(converted)[1]))

    def test_cloudflare_scan_image(self):
        from PIL import Image
        from flyer_review import cloudflare_scan_image

        large = BytesIO()
        Image.effect_noise((1200, 1600), 80).convert("RGB").save(large, "WEBP", quality=90)
        original = large.getvalue()
        compressed = cloudflare_scan_image(original)
        self.assertLess(len(compressed), len(original))
        with Image.open(BytesIO(compressed)) as resized:
            self.assertEqual(resized.size, (576, 768))
        with Image.open(BytesIO(original)) as source:
            self.assertEqual(source.size, (1200, 1600))
        self.assertEqual(cloudflare_scan_image(compressed), compressed)

    def test_similar_flyers_in_admin_only(self):
        from flyer_review import image_matches
        from flyer_tools import fingerprints
        data = dict(csrf="test", category="Clubs", location="Union", date="2027-01-11", time="10:00")
        for title in ("Club Fair", "Open House"):
            response = self.client.post("/submit", data=dict(data, title=title, flyer=(BytesIO(self.image), "flyer.webp")))
            self.assertEqual(response.status_code, 303)
        page = self.client.get("/admin")
        self.assertIn("Compare 1 possible duplicate", page.text)
        with app.app_context(), db() as connection:
            self.assertEqual(image_matches(connection, *fingerprints(self.image), None, True), [])

    @patch.dict(os.environ, FLYER_PROVIDER="openai", OPENAI_API_KEY="test")
    @patch("flyer_review.extract")
    def test_retry_and_description(self, extract):
        extract.side_effect = [TimeoutError(), {"title": "Chess"}, {"description": "Play chess."}]
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(extract.call_count, 2)
        result = self.client.post(self.url, data={"csrf": "test", "regenerate": "1",
                                                  "flyer": (BytesIO(self.image), "a.webp")})
        self.assertEqual(result.json, {"description": "Play chess."})
        self.assertEqual(self.upload().json["values"]["title"], "Chess")
