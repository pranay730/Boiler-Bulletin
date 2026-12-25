# Boiler Bulletin

**AI-powered campus event discovery for Purdue University.**

Boiler Bulletin brings campus events scattered across organization pages, Instagram posts and flyers into one searchable student portal. A protected editorial workspace lets curators verify, correct and publish event information before it reaches students.

## Features

- **Student discovery:** Search and filter published events, submit new events, view shareable event details, and add events to a calendar.
- **Data ingestion:** Discover public organization accounts, incrementally sync supported Instagram posts, and import normalized event records with persistent checkpoints, deduplication and bounded retries.
- **Multimodal AI:** Extract event details from captions and flyers with Cloudflare Workers AI or OpenAI, decode QR registration links locally, and generate unbranded artwork for approved event flyers.
- **Human-in-the-loop review:** Review student submissions and imported drafts, approve or reject with swipe or button controls, verify event details and flyers, then publish.
- **Reliability and cost controls:** Inference caching, per-IP and global rate limits, bounded AI request budgets, WebP upload normalization, and duplicate detection.

## Architecture

```mermaid
flowchart TD
    A["Public Instagram posts / campus directories"] --> B["Discovery and incremental ingestion"]
    C["Student submissions and flyer uploads"] --> D["Flyer normalization and QR decoding"]
    B --> E["Multimodal event extraction"]
    D --> E
    E --> F["Validated drafts in SQLite"]
    F --> G["Curator review and flyer preparation"]
    G --> H["Approved events published"]
    H --> I["Student discovery portal"]
```

| Layer | Technologies |
| --- | --- |
| Web application | Python, Flask, Jinja, JavaScript, CSS |
| Data and ingestion | SQLite, Instaloader, normalized JSON imports |
| AI | Cloudflare Workers AI, OpenAI |
| Media | Pillow, WebP, HEIC, ZXing QR decoding |
| Hosting configuration | Gunicorn, Render staging |

## Quick start

Python 3.13 is recommended to match the staging configuration.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set your own `SECRET_KEY` and `ADMIN_PASSWORD` in the local, git-ignored `.env` using newly generated values. For example, run `python -c 'import secrets; print(secrets.token_urlsafe(32))'` once for each value. Never commit those values. Then run:

```sh
flask --app app run
```

- Student feed: http://127.0.0.1:5000/
- Editorial workspace: http://127.0.0.1:5000/admin

Manual event entry and duplicate checks can be exercised without AI credentials. For optional AI extraction and flyer generation, configure the authorized provider credentials in `.env` or your deployment environment.

## Try a fictional event

```sh
flask --app app import-events examples/mock-social-event.json
```

The fictional draft appears in the review queue, not the public feed. If necessary update the date to a future date, verify the details, approve it, attach a suitable flyer and publish. The student portal then displays the approved event.

## Documentation

- [Setup, data import examples and staging configuration](docs/SETUP.md)
- [Student submissions and editorial workflow](docs/WORKFLOW.md)
- [Instagram discovery and ingestion](docs/INGESTION.md)
- [Multimodal flyer review](docs/FLYER-REVIEW.md)

## Tests

```sh
python -m unittest -v
```

The test suite covers flyer extraction and event workflows. Live provider access depends on credentials, quotas and available public source content; a dry run may consume AI quota. Do not interpret the presence of tests as a claim of a verified production deployment.

## Development status

The integrated application is available on `main`. Ongoing feature development uses separate branches. The existing Render configuration still targets the staging service on `feat/review-queue`; deployment settings and the custom domain are managed separately. Before a public production launch, verify authentication, HTTPS, persistent storage, proxy handling and provider quotas.
