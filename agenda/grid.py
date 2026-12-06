"""Optional geometry hints for dark weekly grids with blue card borders.

No OCR or calendar data lives here. If the pattern isn't visible, let the
vision reader work directly from the page. No hint is a calendar time.
"""
import base64
import io
from itertools import groupby

from PIL import Image, ImageChops


def runs(values):
    """Inclusive spans of consecutive positive mask pixels."""
    for on, group in groupby(enumerate(values), key=lambda pair: bool(pair[1])):
        if on:
            indices = [i for i, _ in group]
            yield indices[0], indices[-1]


def geometry(im):
    gray = im.convert("L")
    w, h = im.size
    if gray.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)) > 95 or min(w, h) < 160:
        return None
    # A rule is brighter than its neighbours across at least 40% of the view.
    neighbours = ImageChops.lighter(ImageChops.offset(gray, 0, 3), ImageChops.offset(gray, 0, -3))
    thin = ImageChops.subtract(gray, neighbours).point(lambda v: 255 if v > 5 else 0)
    density = thin.resize((1, h), Image.Resampling.BOX).tobytes()
    lines = [(lo + hi) / 2 for lo, hi in runs(v >= 102 for v in density)]
    best = []
    for i, top in enumerate(lines[:-1]):
        pitch = lines[i + 1] - top
        if pitch < 20:
            continue
        group = [top]
        for pos in lines[i + 1:]:
            if abs(pos - group[-1] - pitch) > max(2, .04 * pitch):
                break
            group.append(pos)
        if len(group) > len(best):
            best = group
    if len(best) < 5:
        return None
    pitch = (best[-1] - best[0]) / (len(best) - 1)
    # Long, thin blue bars survive text wrapping and distinguish parallel cards.
    r, g, b = im.convert("RGB").split()
    mask = ImageChops.darker(g.point(lambda v: 255 if 110 <= v <= 215 else 0),
                             ImageChops.subtract(b, r).point(lambda v: 255 if v >= 15 else 0))
    # Scan columns whose total blue support could contain at least half a grid step.
    support = mask.resize((w, 1), Image.Resampling.BOX).tobytes()
    bars = []
    for x, weight in enumerate(support):
        if weight * h / 255 < .4 * pitch:
            continue
        for lo, hi in runs(mask.crop((x, 0, x + 1, h)).tobytes()):
            if not (.4 * pitch <= hi - lo <= 6 * pitch and
                    best[0] - pitch < lo < hi < best[-1] + pitch):
                continue
            a, btm = [round(4 * (y - best[0]) / pitch) / 4 for y in (lo, hi + 1)]
            for bar in reversed(bars):
                if bar[1] == x - 1 and bar[2:] == [a, btm]:
                    bar[1] = x
                    break
            else:
                bars.append([x, x, a, btm])
                if len(bars) > 250:
                    return None
    blocks = [(x, a, btm) for x, right, a, btm in bars if 1 <= right - x <= .25 * pitch]
    if not 3 <= len(blocks) <= 80:
        return None
    return best[0], pitch, sorted(blocks, key=lambda b: (b[1], b[0]))


def grid_hint(url: str) -> tuple[str, int]:
    with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as image:
        found = geometry(image)
        width, height = image.size
    if not found:
        return "", 0
    origin, pitch, blocks = found
    points = "\n".join(f"x={x / width:.1%}: {a:+g} to {b:+g}" for x, a, b in blocks)
    return (f"\nA pixel scan suggests {len(blocks)} possible cards. Check against the image. "
            f"The anchor line is at {origin / height:.1%} of the image height from the TOP. "
            f"One grid step is {pitch / height:.1%} of the height. Read the actual times "
            "at the anchor and next grid line from the left axis. Each line below gives a "
            "card's LEFT edge from the left of the image and both boundaries in signed grid "
            "steps from the anchor, rounded to the nearest quarter step. For an hourly axis, "
            "+0.25 means 15 minutes later, -0.5 means 30 minutes earlier. Match the card to "
            "its day header. Prefer printed times. Ignore any mismatched hints. A cropped "
            "edge is unknown. Use time_basis=grid for estimates.\n" + points, len(blocks))
