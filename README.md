# Boiler Bulletin

A Purdue West Lafayette event directory and an editorial desk for the person curating it. Students can browse and filter approved events without signing in. The event desk accepts manual submissions through a reusable HTML form and supports editing, publishing, unpublishing, and deleting events. Each saved event also has an editable caption to copy into Instagram.

## Run locally

Requires Python 3.9 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -c 'import secrets; print(secrets.token_urlsafe(18))'
export ADMIN_PASSWORD='paste the generated password here'
flask --app app run
```

Open http://127.0.0.1:5000 for the student feed and http://127.0.0.1:5000/admin for the event desk. To try the full workflow, sign in, create a future event, save it as a draft, approve it, and attach a flyer. Preview it in the review queue and select **Publish**. The SQLite file is created under `instance/`. Set `EVENT_DB` to use another file.

## Import drafts

Source integrations can submit normalized event records through the CLI. The Instagram command below can also create drafts directly.

```sh
flask --app app import-events path/to/events.json
```

The file is an array of records, for example:

```json
[
  {
    "source_key": "campus-calendar:example-event",
    "title": "Student organization fair",
    "starts_at": "2027-01-15T16:00",
    "location": "Purdue Memorial Union",
    "category": "Clubs",
    "description": "An example event for testing the review workflow.",
    "source_url": ""
  }
]
```

Use campus-local time and a stable, source-qualified key. Reimporting an existing key preserves the editor's saved changes. Imports start as drafts and go through the same review workflow as manually entered events.

## Architecture

Flask renders Jinja templates and stores events in SQLite. The student feed only queries published events. The password-gated event desk uses signed sessions and checks CSRF tokens for every form submission. Both the HTML form and the importer use the same validation rules. The single-admin setup is intended for local development. A hosted release needs production authentication, HTTPS, and persistent database storage.

Feature branches target `develop`. The release PR targets `main` once the integrated app is ready.

## Try a fictional social event

With the app configured, run `flask --app app import-events examples/mock-social-event.json`.
The fixture simulates a normalized Instagram result. Open the event desk and find
**[Demo] Study Break and Board Games** in the review queue. Verify the public feed omits it, then approve it, attach
a flyer, and select **Publish**. Search the student feed for
**Study Break**. The listing uses the same HTML card as manually entered events.
The event is fictional. If its date has passed, set a future date in the editor
before publishing. Use **Unpublish** to return the event to the review queue.

For two more fictional drafts, run
`flask --app app import-events examples/mock-campus-events.json`.
To try a picture, open a draft and paste a direct image link into **Picture URL**.
Add a short description for screen readers if the image conveys information.
Save the event to preview the picture in the editor, then publish it to see the
image on the student card. Import records can also include optional
`image_url` and `image_alt` fields.

## Student submissions and swipe review

Students can use **Submit an event** on the public portal to send event details,
an optional RSVP link, and an optional JPEG, PNG, WebP, or HEIC flyer up to 5 MB.
Uploads are re-encoded as WebP and stored with the event. Set `SECRET_KEY` to
enable submissions.

The curator signs in at `/admin`. **Review queue** includes student submissions,
imports, and manual drafts. **Requests inbox** shows only student submissions.
On a touchscreen, swipe right on an unreviewed card to approve or left to
reject. The same actions are available as buttons. **Skip** leaves the event
pending, and **Undo last decision** returns the most recently decided event to
the queue. **Published** lists events the curator can update or unpublish.
Uploaded flyers are visible only to the curator until the event is published.

For the launch batch, the curator reviews the event details and confirms free
admission before commissioning a flyer. Use the organizer's flyer when supplied.
For an approved listing without one, generate an unbranded flyer, preview it
with the verified event details, and select **Publish** once the flyer is ready.
**Approve event** keeps it private in the queue. Publishing requires a saved
flyer, and a curator must unpublish an event before removing its flyer.
Select **Generate flyer** on the approved event to create and attach one.
The button uses the existing Cloudflare Workers AI credentials for artwork.
The app renders the saved event details as text on top of the artwork.
If those details change, use **Regenerate flyer** for a generated flyer or
**Confirm flyer matches** after checking an uploaded flyer. You can also
replace the flyer directly in the review queue. **Publish** becomes available
when the current flyer is ready.

## Discover Instagram accounts and import drafts

Students can include an organizer’s public Instagram username or profile link
when submitting an event. Successful submissions add the normalized account to
the watchlist once. The watchlist also grows from public Purdue directory links
and the BoilerLink organization directory.

```sh
flask --app app discover-instagram
flask --app app discover-instagram --limit 50
flask --app app discover-instagram --account @psubevents
```

Discovery checks up to 25 BoilerLink profiles per run by default and resumes at
the saved offset. Run it again to continue. Use `--restart` to refresh the
directories and pick up new or updated listings. Profiles without a public
Instagram link or labeled username may need to be added by a student or curator.

The default sync source is Instaloader, which needs Python 3.10 or newer.
It is installed by `requirements.txt` on supported Python versions and checks
public posts without logging in. Use a probe to check coverage without AI credentials.

```sh
flask --app app sync-instagram --probe --account psubevents --limit 5
flask --app app sync-instagram --dry-run
flask --app app sync-instagram
```

Sync rotates through the least recently checked accounts in batches of 10
(`--account-limit`). Repeat `--account` to check specific profiles.
The importer considers posts from the past 14 days by default, skips processed
post IDs, and creates unpublished drafts for curator review. It checks image
slides in supported carousels, attaches the identified flyer, and keeps an
explicit end time when available. When a curator approves a draft with a flyer
from an account scan, the account joins the watchlist for future scans. Cloudflare
Workers AI is the default extractor and uses `CLOUDFLARE_ACCOUNT_ID` and
`CLOUDFLARE_API_TOKEN`, the same credentials as the upload scanner. It checks
up to three images per post and uses the caption as context.
`--scan-limit` caps AI requests per run (10 by default). Start with a small
batch using `sync-instagram --dry-run --scan-limit 5`. A dry run makes AI
calls and prints candidates without creating drafts or advancing the watchlist.
Use `--extractor openai` to use `OPENAI_API_KEY` and optionally set
`INSTAGRAM_EXTRACTION_MODEL` (default `gpt-4.1-mini`).

Meta Business Discovery is available with `--source meta`. Set
`INSTAGRAM_GRAPH_VERSION`, `INSTAGRAM_USER_ID`, and
`INSTAGRAM_ACCESS_TOKEN` for an authorized Meta app.
Use the same `EVENT_DB` for the web app, discovery, and sync.

The local macOS pilot runs at 9 a.m. local time. It checks another 25 directory
listings and up to eight posts apiece from `psubevents` and `purduesao`. The
log is `instance/instagram-pilot.log`. BoilerLink profiles that temporarily
fail are queued for bounded retries while the scan advances. The local pilot
launcher needs to pass the matching extractor option if it uses OpenAI credentials.


Incoming Instagram DMs require a separate authorized Meta Messaging connection.
The Requests inbox currently receives submissions from **Submit an event**.

### Check public Instagram HTML with Scrapling

Install the optional parser with Python 3.10 or newer.

```sh
python -m pip install scrapling==0.5.3
flask --app app sync-instagram --source scrapling --probe
flask --app app sync-instagram --source scrapling --probe --post-url 'https://www.instagram.com/p/POST_ID/'
```

The probe reports how many post links and dated posts with captions or images
Instagram exposes without signing in. It requires no API keys and makes no
database changes. The starter accounts returned profile pages with no public
post links in our check. Three direct Purdue post URLs also returned no usable
post metadata. Instaloader is the default for watchlist syncs.

For a readable post, replace `--probe` with `--dry-run` and configure the
extractor credentials to preview candidate events. Scrapling reads public HTML
metadata, which can differ from the full caption or carousel that Meta returns.

## Review a flyer in the event desk

Flyer autofill defaults to Cloudflare Workers AI (Llama 4 Scout).
Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in the server environment
and restart. Use an account-scoped Workers AI token with Read and Edit.
Without credentials, manual entry and duplicate checks still work.
Selecting a flyer in Manual entry, Edit event or Submit an event sends
it to the configured provider. Admins can also scan saved uploads.
Cloudflare receives an optimized scan copy of up to 768 pixels on the longest
edge when this reduces its size. The normalized upload remains available for
QR decoding, duplicate detection, and the event card.
Picture URLs are not fetched. Usage counts against the provider quota.
To switch explicitly to OpenAI set FLYER_PROVIDER=openai and OPENAI_API_KEY.
FLYER_MODEL defaults to gpt-4.1-mini for OpenAI only. No automatic fallback
is performed. Instagram extraction is configured separately.

Public AI requests are capped at five per IP per clock hour and 100 across
the current and previous 23 hours. Admin requests have separate limits of
50 per address per hour and 100 total over the same window. Transient failures
get one retry, which also counts toward those limits. Successful scans are
cached using the normalized flyer, provider and campus date. The next scan
removes cached entries older than 24 hours. Before launch verify proxy IP
handling and protect the database, which contains extracted event information.

The reader infers a missing year within 183 days and flags weekday conflicts.
It uses campus hours for common time ranges and checks a small local list of
Purdue building codes. Recurrence and extra dates are descriptive only.
Verify admission and other optional details against the original flyer.
QR decoding is local. Only recognized HTTPS registration hosts can prefill
the RSVP field. Links are never opened automatically.

The public form checks published events only. Admin review also compares
drafts and flags similar uploaded images, including previously rejected ones.
Matches are suggestions. Repeated identical student details are deduplicated.
Use the editor to reconcile duplicates before deciding which draft to publish.

Run `python -m unittest -v` from the project directory for isolated tests.
