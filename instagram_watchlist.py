"""Grow an Instagram watchlist from Purdue directories and submissions."""

import json
import re
from html import unescape
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

import click

STARTER_ACCOUNTS = ("psubevents", "purduesao", "buildpurdue")
BOILERLINK = "https://boilerlink.purdue.edu"
DIRECTORIES = (
    "https://www.purdue.edu/operations/pmu/psub/",
    "https://www.purdue.edu/fscl/councils/ifc/chapters.php",
    "https://www.purdue.edu/india/students-and-faculty/clubs-associations.php",
    "https://cs.purdue.edu/student-experience/clubs-organizations.html",
    "https://events.purdue.edu/",
)
PROFILE_LINK = re.compile(r'https?://(?:www\.)?instagram\.com/[^\s<>"\']+', re.I)
RESERVED = {"accounts", "about", "api", "challenge", "developer", "direct", "explore", "legal", "p",
            "privacy", "reel", "reels", "stories", "terms", "tv", "web"}


def instagram_handle(value):
    value = value.strip().lower()
    if "://" in value or value.startswith(("instagram.com/", "www.instagram.com/")):
        url = urlsplit(value if "://" in value else f"https://{value}")
        if url.scheme not in ("http", "https") or url.netloc not in ("instagram.com", "www.instagram.com"):
            raise ValueError("Enter an Instagram username or profile link.")
        value = url.path.strip("/")
    else:
        value = value.removeprefix("@")
    if value in RESERVED or not re.fullmatch(r"[a-z0-9_](?:[a-z0-9_.]{0,28}[a-z0-9_])?", value) or ".." in value:
        raise ValueError("Enter an Instagram username or profile link.")
    return value


def linked_handles(text):
    text = unescape(text or "")
    for match in PROFILE_LINK.finditer(text):
        try:
            yield instagram_handle(match.group().rstrip(".,;)]"))
        except ValueError:
            continue
    plain_text = re.sub(r"<[^>]*>", " ", text)
    for match in re.finditer(r"\bInstagram\s*:?\s*@([a-z0-9_.]+)", plain_text, re.I):
        try:
            yield instagram_handle(match.group(1).rstrip("."))
        except ValueError:
            continue


def initialize(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS instagram_watchlist (
            handle TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            last_checked TEXT
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS instagram_event_accounts (
            event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
            handle TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS instagram_discovery (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            next_offset INTEGER NOT NULL
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS instagram_discovery_retry (
            organization_key TEXT PRIMARY KEY,
            last_attempt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)


def add_accounts(connection, accounts):
    return connection.executemany(
        "INSERT INTO instagram_watchlist (handle, source) VALUES (?, ?) ON CONFLICT(handle) DO NOTHING",
        accounts,
    ).rowcount


def discovery_page(url):
    with urlopen(url, timeout=15) as response:
        content = response.read(4 * 1024 * 1024 + 1)
    if len(content) > 4 * 1024 * 1024:
        raise ValueError("Directory response exceeded the size limit.")
    return content.decode("utf-8", errors="replace")


def discover_profile(connection, key, description):
    url = f"{BOILERLINK}/organization/{key}"
    handles = set(linked_handles(description))
    failed = False
    try:
        profile = json.loads(discovery_page(f"{BOILERLINK}/api/discovery/organization/bykey/{key}"))
    except (OSError, ValueError) as error:
        failed = not isinstance(error, HTTPError) or error.code != 404
        if failed:
            click.echo(f"{url}: {error}", err=True)
    else:
        social = profile.get("socialMedia") or {}
        if isinstance(social, list):
            social = social[0] if social else {}
        field = (social.get("InstagramUrl") or social.get("instagramUrl")) if isinstance(social, dict) else None
        if field:
            try:
                handles.add(instagram_handle(field))
            except ValueError:
                pass
        handles.update(linked_handles(profile.get("description")))
    with connection:
        added = add_accounts(connection, ((handle, url) for handle in sorted(handles)))
        if failed:
            connection.execute(
                "INSERT INTO instagram_discovery_retry (organization_key) VALUES (?) "
                "ON CONFLICT(organization_key) DO UPDATE SET last_attempt = CURRENT_TIMESTAMP", (key,),
            )
        else:
            connection.execute("DELETE FROM instagram_discovery_retry WHERE organization_key = ?", (key,))
    return added, failed


def register(app, db):
    @app.cli.command("discover-instagram")
    @click.option("--limit", type=click.IntRange(1, 100), default=25, show_default=True,
                  help="Maximum BoilerLink organizations to inspect in this batch.")
    @click.option("--restart", is_flag=True, help="Start scanning the directory from the beginning.")
    @click.option("--account", multiple=True, help="Add a known Purdue profile or handle directly.")
    def discover_instagram(limit, restart, account):
        """Add public Purdue organization and event accounts to the watchlist."""
        if account and restart:
            raise click.UsageError("Use --account or --restart per run.")
        if account:
            try:
                handles = [instagram_handle(value) for value in account]
            except ValueError as error:
                raise click.ClickException(str(error)) from error
            connection = db()
            with connection:
                added = add_accounts(connection, ((handle, "manual") for handle in handles))
            click.echo(f"Added {added} Instagram accounts.")
            return

        connection = db()
        state = connection.execute("SELECT next_offset FROM instagram_discovery WHERE id = 1").fetchone()
        offset = 0 if restart or state is None else state["next_offset"]
        total_added = 0
        failures = 0
        if offset == 0:
            for url in DIRECTORIES:
                try:
                    handles = set(linked_handles(discovery_page(url)))
                except (OSError, ValueError) as error:
                    click.echo(f"{url}: {error}", err=True)
                    failures += 1
                    continue
                with connection:
                    total_added += add_accounts(connection, ((handle, url) for handle in sorted(handles)))

        query = urlencode({"top": limit, "skip": offset, "orderBy": "Name asc"})
        try:
            result = json.loads(discovery_page(f"{BOILERLINK}/api/discovery/search/organizations?{query}"))
            organizations = result["value"]
            total = result["@odata.count"]
        except (OSError, ValueError, KeyError) as error:
            raise click.ClickException(f"Unable to read the BoilerLink directory: {error}") from error

        pending = connection.execute(
            "SELECT organization_key FROM instagram_discovery_retry ORDER BY last_attempt, rowid LIMIT 5"
        ).fetchall()
        for row in pending:
            added, failed = discover_profile(connection, row["organization_key"], "")
            total_added += added
            failures += failed

        for organization in organizations:
            key = organization.get("WebsiteKey") or ""
            if (re.fullmatch(r"[a-zA-Z0-9_-]+", key) and organization.get("Status") == "Active"
                    and organization.get("Visibility") == "Public"):
                added, failed = discover_profile(connection, key, organization.get("Description"))
                total_added += added
                failures += failed
        next_offset = offset + len(organizations)

        with connection:
            if restart:
                connection.execute("DELETE FROM instagram_discovery WHERE id = 1")
            connection.execute(
                "INSERT INTO instagram_discovery VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET next_offset = MAX(next_offset, excluded.next_offset)",
                (next_offset,),
            )
        click.echo(f"Added {total_added} Instagram accounts. BoilerLink progress: {next_offset}/{total}.")
        if failures:
            raise click.ClickException("Some directory requests failed. Failed organization profiles will be retried in a later batch.")
