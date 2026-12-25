"""Generate artwork and typeset the saved event details as a flyer."""

import base64
import os
from io import BytesIO
from pathlib import Path
from textwrap import wrap

from PIL import Image, ImageDraw, ImageFont, ImageOps

from instagram_sync import request_json


STYLE_BY_EVENT = {
    "photo": ("a vintage camera beside layered abstract photographic prints", "monochrome film photography",
              "#172539", "#f3f8fb", "#a7ddff", "top"),
    "jazz": ("a polished brass trumpet and a deep blue stage curtain", "dramatic live-music photography",
             "#241628", "#fff6e8", "#ffc976", "middle"),
    "mending": ("colorful spools of thread and folded fabric on a sewing table", "tactile cut-paper collage",
                "#ffe9cf", "#41281e", "#8c3d30", "top"),
    "lunar new year": ("red paper lanterns and golden paper-cut decorations", "layered red and gold paper art",
                       "#631f29", "#fff7e0", "#ffd179", "middle"),
    "wrestling": ("an empty wrestling mat lit from above", "high-contrast sports photography",
                  "#171719", "#fff9ee", "#ecc058", "bottom"),
}
STYLE_BY_CATEGORY = {
    "Arts": ("colorful art supplies on a studio table", "playful cut-paper collage",
             "#ffe8ec", "#401e33", "#9e2854", "middle"),
    "Career": ("a workspace with an unmarked notebook and a pencil", "architectural editorial photography",
               "#15293c", "#f2f8ff", "#89cfeb", "bottom"),
    "Clubs": ("chairs in a sunlit meeting room", "lively editorial illustration",
              "#fff1c8", "#30254a", "#63478d", "top"),
    "Food": ("a shared table setting", "warm overhead food photography",
             "#fff2db", "#41241c", "#a24527", "top"),
    "Sports": ("an empty indoor court with graphic floor markings", "high-contrast sports photography",
               "#161f31", "#f5f8ff", "#ffc669", "middle"),
    "Wellness": ("a rolled exercise mat and green plants", "soft daylight photography",
                 "#e6f1e6", "#163d32", "#286450", "top"),
    "Other": ("sunlight across an inviting campus gathering space", "warm editorial photography",
              "#262038", "#fbf5ff", "#dfb7ff", "bottom"),
}


def poster_font(size, bold=False):
    filename = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    mac_name = "Arial Bold.ttf" if bold else "Arial.ttf"
    for path in (Path("/usr/share/fonts/truetype/dejavu") / filename,
                 Path("/System/Library/Fonts/Supplemental") / mac_name):
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def generate(token, title, category, date, time, location, admission, registration):
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    model = "@cf/black-forest-labs/flux-1-schnell"
    subject, medium, background, foreground, accent, layout = next(
        (style for keyword, style in STYLE_BY_EVENT.items() if keyword in title.lower()),
        STYLE_BY_CATEGORY.get(category, STYLE_BY_CATEGORY["Other"]),
    )
    response = request_json(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}", token, {
            "prompt": (
                f"{medium.capitalize()} depicting {subject}. Clear subject near the center. "
                "An uninterrupted scene with blank, unmarked surfaces, no lettering or logos."
            ),
            "steps": 4,
        },
    )
    if not response.get("success"):
        raise ValueError("Image generation failed.")
    encoded = response["result"]["image"]
    if len(encoded) > 8 * 1024 * 1024:
        raise ValueError("Generated image is too large.")
    with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as artwork:
        if artwork.width * artwork.height > 12_000_000:
            raise ValueError("Generated image is too large.")
        art = artwork.convert("RGB")

    poster = Image.new("RGB", (1080, 2500), background)
    draw = ImageDraw.Draw(poster)
    y = 72

    def place_art(height):
        nonlocal y
        poster.paste(ImageOps.fit(art, (1080, height)), (0, y))
        y += height

    def place_text(value, size, columns, color, bold=False):
        nonlocal y
        if not value:
            return
        text = "\n".join(line for part in value.splitlines() for line in wrap(part, columns))
        font = poster_font(size, bold=bold)
        bounds = draw.multiline_textbbox((0, 0), text, font=font, spacing=7)
        if bounds[2] > 948:
            font = poster_font(int(size * 948 / bounds[2]), bold=bold)
            bounds = draw.multiline_textbbox((0, 0), text, font=font, spacing=7)
        draw.multiline_text((66, y - bounds[1]), text, font=font, fill=color, spacing=7)
        y += bounds[3] - bounds[1] + 24

    if layout == "top":
        y = 0
        place_art(620)
        y += 58
    draw.rectangle((66, y, 248, y + 10), fill=accent)
    y += 40
    place_text(title, 80, 21, foreground, bold=True)
    if layout == "middle":
        y += 16
        place_art(530)
        y += 44
    place_text(f"{date}\n{time}", 43, 36, accent, bold=True)
    place_text(location, 37, 45, foreground)
    place_text("\n".join(part for part in (admission, registration) if part), 29, 57, foreground)
    if layout == "bottom":
        y = max(635, y)
        place_art(max(350, 1350 - y))
    else:
        y += 48
    poster = poster.crop((0, 0, 1080, y))
    output = BytesIO()
    poster.save(output, format="WEBP", quality=90)
    return output.getvalue()
