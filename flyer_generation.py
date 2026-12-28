"""Generate editorial artwork and typeset the saved event details."""

import base64
import os
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from textwrap import wrap

from PIL import Image, ImageDraw, ImageFont, ImageOps

from instagram_sync import request_json


@dataclass(frozen=True)
class PosterStyle:
    artwork: str
    paper: str
    ink: str
    accent: str
    layout: str = "bleed"
    serif: bool = False


EVENT_STYLES = [
    (("pottery", "ceramic"), PosterStyle(
        "Messy student-workshop zine: lopsided terracotta pots on a paint-splattered table, thumbprints in "
        "wet clay, torn cobalt paper and scribbly charcoal marks. Handmade cut-paper shapes and rough print grain.",
        "#ffedbc", "#2d2947", "#9d3033", "collage")),
    (("opera",), PosterStyle(
        "A lone figure dwarfed by an empty proscenium, emerging from a black velvet curtain into a narrow "
        "silver beam. Classical drypoint etching on ivory paper, with broad, quiet negative space.",
        "#f2e9d8", "#251e23", "#703944", "program", True)),
    (("living negative",), PosterStyle(
        "Experimental photogram: branching pale mycelium growing across a strip of dark film, uneven exposure, "
        "visible photographic emulsion and subtle dust. Quiet contemporary gallery print.",
        "#dae4d6", "#1c3029", "#376248", "museum", True)),
    (("student photography",), PosterStyle(
        "A handmade contact sheet of three contradictory black-and-white student photographs: street shadows, "
        "a reflection in a puddle, and a close-up of aluminium foil. Crop edges and visible film grain.",
        "#f3f1e7", "#252525", "#465d6b", "museum")),
    (("psnaea",), PosterStyle(
        "A communal studio pinboard of torn painted-paper studies, purple graphite rubbings and paper scraps. "
        "Loose angles, imperfect shapes and energetic art-school zine texture.",
        "#f6dfd5", "#342239", "#872345", "collage")),
    (("egg carton",), PosterStyle(
        "Tiny fox, bear and rabbit masks made from torn egg carton cups, with visible brushstrokes and "
        "uneven fuzzy edges. Green and melon-colored painted paper, shot overhead like a maker's desk.",
        "#dcebb8", "#322b30", "#805026", "collage")),
    (("mending", "textile", "sewing"), PosterStyle(
        "Sensibly messy tabletop collage of bright cotton offcuts, a repaired denim seam with red stitches, "
        "and tangled embroidery thread. Visible linen weave, pinking-shear edges and textured paper.",
        "#f7e3c6", "#3b2931", "#8c3d30", "collage")),
    (("conclave",), PosterStyle(
        "A restrained film-club poster: an empty crimson chair under a shaft of light in a dark stone hall. "
        "High-contrast screenprint with grain, a generous black area, and a little crimson ink bleed.",
        "#ece2ce", "#2a2026", "#88313d", "cinema", True)),
    (("o brother",), PosterStyle(
        "A film-club linocut of a winding road beneath telephone lines in a dusty field. Muted sepia and ink-blue, "
        "uneven impression and hand-carved marks like a folk album jacket.",
        "#f8e8be", "#252e3d", "#75501f", "cinema", True)),
    (("malkovich",), PosterStyle(
        "Surreal photocopy collage of a very low office door, sideways filing cabinets and a single giant eye. "
        "Sour green spot ink, torn photocopy edges and 1990s independent-cinema poster energy.",
        "#e3eb94", "#27202c", "#644379", "cinema")),
    (("laura-simone",), PosterStyle(
        "A double bass reduced to overlapping violet and apricot curves, expressive charcoal string marks and "
        "misregistered screen-print layers, like a small-batch jazz gig poster.",
        "#28213c", "#fff1d5", "#edaf88", "museum")),
    (("community showcase",), PosterStyle(
        "Playful cut-paper trumpets and band instruments layered as if pasted by students on bright blue paper. "
        "Rough halftone dots and lively leaning shapes.",
        "#d5eaf3", "#22274f", "#752a50", "collage")),
    (("guest artists concert",), PosterStyle(
        "An intimate ink rendering of hands on piano keys with scattered brass-colored marks, dark indigo and "
        "muted copper paper. Minimal, asymmetrical independent jazz label sleeve.",
        "#191d32", "#f7ede1", "#ffc387", "cinema")),
    (("jazz",), PosterStyle(
        "Angular trumpet bell and piano-key silhouettes, offset magenta and blue spot inks with visible "
        "screen-print grain. Loose syncopated composition, small-venue gig-poster feel.",
        "#222a48", "#f9eacc", "#fbb978", "bleed")),
    (("wind works: campus",), PosterStyle(
        "An exaggerated saxophone shape in two-color risograph layers, mint and indigo misregistration, "
        "breathy diagonal marks on uncoated paper.",
        "#cfe7db", "#1b3135", "#35635f", "collage")),
    (("wind works: university",), PosterStyle(
        "Coiled tuba tubing rendered as looping golden graphic forms on plum ink. Enlarged copperplate grain, "
        "distinct off-center crop, and the energy of a handmade ensemble poster.",
        "#4a243b", "#fff2e0", "#ffcf91", "bleed")),
    (("wind works: varsity",), PosterStyle(
        "A clarinet and bassoon arranged as diagonal tan and ultramarine linocut shapes, with visible knife marks "
        "and small overlapping ink errors.",
        "#eae0f3", "#37294b", "#6f3983", "museum")),
    (("wind works: concert",), PosterStyle(
        "Flute and percussion silhouettes suspended diagonally against an imperfect teal wash, soft chalk "
        "marks, and a single orange circle. Hand-printed modernist chamber concert graphic.",
        "#163638", "#ecfff9", "#a4edce", "cinema")),
    (("philharmonic",), PosterStyle(
        "Single cello at rest, rendered in spare graphite with a thin shaft of winter sunlight, visible fine "
        "crosshatching and warm ivory paper. Meditative, with no stage spectacle.",
        "#f2ebdc", "#2d252c", "#744552", "program", True)),
    (("orchestr", "symphony", "recital", "classical"), PosterStyle(
        "A few measured curves from violin and cello bodies traced in warm ink on textured cream. Lyrical "
        "copperplate lines, restrained editorial composition, a small red mark offset to one side.",
        "#ebdfcf", "#292637", "#773b36", "program", True)),
    (("lunar new year",), PosterStyle(
        "Hand-cut red paper lanterns and scalloped gold paper, fibrous paper edges, slightly irregular "
        "shadow shapes and printed ink on vermilion stock. A festive handmade paper collage.",
        "#631f29", "#fff7e0", "#ffd179", "museum")),
    (("soil × fashion", "soil x fashion"), PosterStyle(
        "An editorial material study of woven fibres, a bent flax stem, and damp soil. Arrange overlapping "
        "samples like a designer's physical swatchbook. Fibres, frayed edges and earthy texture.",
        "#e5dfc5", "#30332a", "#765036", "museum")),
    (("game jam", "game design"), PosterStyle(
        "Hand-drawn pixel creatures and cardboard controls pieced together with marker and masking tape. "
        "Playful lo-fi arcade illustration with purple and orange spot ink, no letters or numbers.",
        "#241742", "#fcf5ff", "#ffa6e5", "collage")),
    (("sourdough",), PosterStyle(
        "A flour-dusted counter with an unevenly sliced loaf, a jar of starter and hand-drawn flour specks. "
        "Warm pencil and watercolor cookbook illustration on rough cream paper.",
        "#fff1dc", "#3e2420", "#9a3b30", "collage")),
    (("fermentation",), PosterStyle(
        "Unmarked glass jars with bubbles, cabbage, and pickling vegetables, rendered as a bold homemade "
        "science-fair cut-paper still life in beet red and dill green.",
        "#f1eac9", "#303522", "#7c304a", "collage")),
    (("tennis",), PosterStyle(
        "A hand-drawn tennis racquet and a single acid-yellow tennis ball on sandy blue court lines. "
        "Grainy two-ink sports print with an off-centre action crop.",
        "#082e3d", "#eefff9", "#caf780", "bleed")),
    (("wrestling",), PosterStyle(
        "A wrestling mat seen directly from above, intersecting chalk-white circles and a single cone of "
        "dusty blue light. Rough charcoal and screen print ink, energetic diagonal cropping.",
        "#171719", "#fff9ee", "#ecc058", "bleed")),
]

CATEGORY_STYLES = {
    "Arts": PosterStyle("An expressive hand-cut composition of colored paper and art materials, visible torn edges.",
                        "#ffe8ec", "#401e33", "#9e2854", "collage"),
    "Career": PosterStyle("Letterpress stationery, an unmarked notebook and pencils arranged on a desk.",
                          "#15293c", "#f2f8ff", "#89cfeb", "museum"),
    "Clubs": PosterStyle("Loose marker illustration of mismatched chairs clustered in a campus meeting room.",
                         "#fff1c8", "#30254a", "#63478d", "collage"),
    "Food": PosterStyle("A hand-painted still life of a shared table setting on a patterned cotton cloth.",
                        "#fff2db", "#41241c", "#a24527", "collage"),
    "Sports": PosterStyle("High-contrast screen print of dramatic empty court markings with grainy sweeping shadows.",
                          "#161f31", "#f5f8ff", "#ffc669", "bleed"),
    "Wellness": PosterStyle("Soft pencil and watercolor illustration of leaves and a sunlit quiet space.",
                            "#e6f1e6", "#163d32", "#286450", "museum"),
    "Other": PosterStyle("A hand-drawn architectural sketch of an inviting campus gathering space.",
                          "#262038", "#fbf5ff", "#dfb7ff", "museum"),
}


def poster_style(title, category, description=""):
    for context in (title.lower(), description.lower()):
        for keywords, style in EVENT_STYLES:
            if any(keyword in context for keyword in keywords):
                return style
    return CATEGORY_STYLES.get(category, CATEGORY_STYLES["Other"])


def poster_font(size, bold=False, serif=False):
    linux_family = "DejaVuSerif" if serif else "DejaVuSans"
    linux_filename = f"{linux_family}{'-Bold' if bold else ''}.ttf"
    mac_family = "Georgia" if serif else "Arial"
    mac_filename = f"{mac_family}{' Bold' if bold else ''}.ttf"
    for path in (Path("/usr/share/fonts/truetype/dejavu") / linux_filename,
                 Path("/System/Library/Fonts/Supplemental") / mac_filename):
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def render_poster(art, style, title, date, time, location, admission, registration):
    poster = Image.new("RGB", (1080, 2500), style.paper)
    draw = ImageDraw.Draw(poster)
    centered = style.layout == "program"
    margin = 78 if centered else 66
    y = 62

    def place_art(height, inset=0, shift=0):
        nonlocal y
        width = 1080 - 2 * inset - abs(shift)
        left = inset + max(0, shift)
        poster.paste(ImageOps.fit(art, (width, height)), (left, y))
        y += height

    def place_text(value, size, columns, color, bold=False, serif=False):
        nonlocal y
        if not value:
            return
        text = "\n".join(line for part in value.splitlines() for line in wrap(part, columns))
        font = poster_font(size, bold=bold, serif=serif)
        bounds = draw.multiline_textbbox((0, 0), text, font=font, spacing=8)
        width = bounds[2] - bounds[0]
        limit = 1080 - 2 * margin
        if width > limit:
            font = poster_font(int(size * limit / width), bold=bold, serif=serif)
            bounds = draw.multiline_textbbox((0, 0), text, font=font, spacing=8)
            width = bounds[2] - bounds[0]
        x = (1080 - width) // 2 if centered else margin
        draw.multiline_text((x - bounds[0], y - bounds[1]), text, font=font, fill=color,
                            align="center" if centered else "left", spacing=8)
        y += bounds[3] - bounds[1] + 24

    if style.layout == "museum":
        place_art(605, inset=64)
        y += 62
    if centered:
        draw.line((440, y, 640, y), fill=style.accent, width=3)
        y += 48
    elif style.layout == "bleed":
        draw.rectangle((margin, y, margin + 218, y + 16), fill=style.accent)
        y += 54

    if style.layout == "collage":
        draw.polygon([(52, y + 8), (326, y), (334, y + 29), (57, y + 40)], fill=style.accent)
        y += 58

    place_text(title, 94 if centered else 86, 23, style.ink, bold=True, serif=style.serif)

    if style.layout == "collage":
        place_art(575, inset=32, shift=38)
        y += 52
    elif style.layout == "cinema":
        place_art(440)
        y += 48
    elif centered:
        place_art(490, inset=165)
        y += 66

    place_text(f"{date}\n{time}", 43, 38, style.accent, bold=True)
    place_text(location, 37, 45, style.ink)
    place_text("\n".join(part for part in (admission, registration) if part), 30, 57, style.ink)
    if style.layout == "bleed":
        y += 20
        place_art(max(470, 1340 - y))
    else:
        y += 48

    poster = poster.crop((0, 0, 1080, y))
    if centered:
        ImageDraw.Draw(poster).rectangle((27, 27, 1052, y - 28), outline=style.accent, width=2)
    output = BytesIO()
    poster.save(output, format="WEBP", quality=90)
    return output.getvalue()


def generate(token, title, category, date, time, location, admission, registration, *, description=""):
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    model = "@cf/black-forest-labs/flux-1-schnell"
    style = poster_style(title, category, description)
    response = request_json(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}", token, {
            "prompt": (
                f"{style.artwork} Render only the artwork, on a flat surface, without readable text, "
                "signatures, logos, people posing for a camera, or a poster mockup."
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

    return render_poster(art, style, title, date, time, location, admission, registration)
