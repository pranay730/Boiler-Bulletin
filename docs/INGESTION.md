# Instagram discovery and event ingestion

[Back to project README](../README.md)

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

The project's optional local macOS pilot (not a scheduled job bundled in this branch) runs at 9 a.m. local time. It checks another 25 directory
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
