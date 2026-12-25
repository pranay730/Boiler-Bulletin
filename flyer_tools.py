"""Local checks for campus flyers. Decoded links are never fetched."""
import calendar
import hashlib
import re
from datetime import date, datetime
from io import BytesIO
from urllib.parse import urlsplit

import zxingcpp
from PIL import Image

EXTRAS = {
    "organizer": "Organizer", "admission": "Admission", "food": "Food",
    "registration": "Registration and deadline", "eligibility": "Who can attend",
    "dress_code": "Dress code", "event_format": "Event format", "schedule": "Additional dates or recurrence",
}
BUILDINGS = {
    "WALC": "Wilmeth Active Learning Center", "PMU": "Purdue Memorial Union",
    "KRCH": "Krach Leadership Center", "COREC": "France A. Córdova Recreational Sports Center",
    "POTR": "Potter Engineering Center",
}


def venue(text):
    match = re.match(r"^(\w+)\b[, ]*(.*)$", text)
    if not match or match[1].upper() not in BUILDINGS:
        return text
    name = BUILDINGS[match[1].upper()]
    room = match[2].strip()
    if re.fullmatch(r"[A-Za-z]?\d+[A-Za-z]?", room):
        room = "Room " + room
    return (name + (", " + room if room else ""))[:160]


def printed_date(text, today):
    text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text, flags=re.I)
    text = text.strip().lower()
    text = re.sub(r"^every\s+(\w+)\s+(?:starting|beginning)\s+", r"\1 ", text)
    text = re.sub(r"^(?:starting|beginning)\s+", "", text)
    span = re.fullmatch(r"([a-z]+\.?)\s+(\d{1,2})\s*[-–—]\s*(\d{1,2})(?:,?\s+(\d{4}))?", text)
    if span:
        month, first, last, year = span.groups()
        start, note = printed_date(f"{month} {first} {year or ''}", today)
        if not start or int(last) < int(first):
            return "", note or "Check the printed date range."
        try:
            date.fromisoformat(start).replace(day=int(last))
        except ValueError:
            return "", "Check the printed date range."
        return start, " ".join(filter(None, (note, "First day of the multi-day event.")))
    text = re.sub(r"[,./-]", " ", text.strip().lower()).replace("sept ", "sep ")
    weekday = None
    for i, day in enumerate(calendar.day_name):
        if re.match(rf"^(?:{day.lower()}|{day[:3].lower()})\b", text):
            weekday = i
            text = text.split(" ", 1)[-1].strip()
            break
    explicit = bool(re.search(r"\b\d{4}\b", text))
    for fmt in ("%B %d", "%b %d", "%m %d", "%d %B", "%d %b", "%Y %m %d"):
        try:
            if fmt.startswith("%Y"):
                candidate = datetime.strptime(text, fmt).date()
            elif explicit:
                candidate = datetime.strptime(text, fmt + " %Y").date()
            else:
                candidate = datetime.strptime(f"{text} {today.year}", fmt + " %Y").date()
                if candidate < today:
                    candidate = candidate.replace(year=today.year + 1)
                if (candidate - today).days > 183:
                    return "", "Confirm the year for " + text + "."
        except ValueError:
            continue
        if weekday is not None and weekday != candidate.weekday():
            return "", "The weekday and date disagree. Check the flyer."
        return candidate.isoformat(), "" if explicit else f"Year inferred as {candidate.year}."
    return "", "Check the printed date."


def fingerprints(image):
    with Image.open(BytesIO(image)) as source:
        gray = source.convert("L")
        hashes = []
        for inset in (0, .06, .12):
            x, y = int(gray.width * inset), int(gray.height * inset)
            small = gray.crop((x, y, gray.width-x, gray.height-y)).resize((9, 8))
            bits = "".join("1" if small.getpixel((i,j)) > small.getpixel((i+1,j)) else "0"
                           for j in range(8) for i in range(8))
            if 6 < bits.count("1") < 58:
                hashes.append(f"{int(bits, 2):016x}")
    return hashlib.sha256(image).hexdigest(), ",".join(hashes)


def similar(left, right):
    return any(bin(int(a, 16) ^ int(b, 16)).count("1") <= 5
               for a in left.split(",") if a for b in right.split(",") if b)


def qr_info(image):
    with Image.open(BytesIO(image)) as source:
        codes = {code.text.strip() for code in zxingcpp.read_barcodes(source.convert("L"),
                 formats=zxingcpp.BarcodeFormat.QRCode)}
    if not codes:
        return "", ""
    if len(codes) != 1:
        return "", "Multiple QR codes. Choose the registration link manually."
    link = codes.pop()
    try:
        url = urlsplit(link)
        if (url.scheme == "https" and url.hostname and url.username is None and not url.port
                and not re.search(r"[\s\\]", link) and len(link) <= 2048 and url.hostname in {
                    "forms.gle", "docs.google.com", "forms.office.com", "forms.microsoft.com",
                    "boilerlink.purdue.edu", "www.eventbrite.com", "purdue.ca1.qualtrics.com",
                } and (url.hostname != "docs.google.com" or url.path.startswith("/forms/"))):
            return link, f"QR link detected. Verify {url.hostname} before submitting."
    except ValueError:
        pass
    return "", "Unrecognized QR destination. Verify the registration link manually."
