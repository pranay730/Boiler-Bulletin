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

## Project status

The latest implementation is on [`feat/review-queue`](https://github.com/pranay730/Boiler-Bulletin/tree/feat/review-queue), where the current development work and documentation live. [Pull request #2](https://github.com/pranay730/Boiler-Bulletin/pull/2) targets `develop`. The default `main` branch is a portfolio overview until the application release is reviewed and merged.

**[Browse the application source and quick start](https://github.com/pranay730/Boiler-Bulletin/tree/feat/review-queue)**

## Documentation

- [Local setup, examples and staging configuration](https://github.com/pranay730/Boiler-Bulletin/blob/feat/review-queue/docs/SETUP.md)
- [Student submissions and editorial review](https://github.com/pranay730/Boiler-Bulletin/blob/feat/review-queue/docs/WORKFLOW.md)
- [Instagram discovery and ingestion](https://github.com/pranay730/Boiler-Bulletin/blob/feat/review-queue/docs/INGESTION.md)
- [Flyer extraction, QR decoding and duplicate detection](https://github.com/pranay730/Boiler-Bulletin/blob/feat/review-queue/docs/FLYER-REVIEW.md)

The repository includes a staging configuration and isolated tests. This overview does not claim a production launch, measured adoption, or verified live ingestion at scale.
