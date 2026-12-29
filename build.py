"""Builds the clickable nest: README.md and output/ from nest.png, ranking.txt and projects/.

Run:  python build.py      (needs Pillow: pip install pillow)
"""
import colorsys
import hashlib
import html
import math
import re
import sys
from collections import Counter
from itertools import product
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
PROJECTS_URL = "https://github.com/Shreemahor/Shreemahor/tree/main/projects"

# Where icons may sit in nest.png after its empty border is trimmed, as fractions
# of its width and height: center x, center y, radius x, radius y.
# Change this when nest.png changes.
NEST_AREA = (0.485, 0.50, 0.36, 0.37)

TIER_SIZES = {"CENTER": 1.0, "MIDDLE": 0.75, "EDGE": 0.55}
TAPER = 0.15             # how much icons shrink from first to last within a tier
MAX_ICON = 0.24          # largest icon, as a fraction of the image width
MIN_VISIBLE = 0.60       # no icon is ever covered more than this allows
MIN_CLICKABLE = 0.60     # share of each icon's visible part that should open its own link

UNIT = 16                # pixels per 1% of width, so whole-number % slices line up exactly
WIDTH = 100 * UNIT
MIN_ROW = 8              # in units. GitHub's text lines are 21px tall, and a row shorter
                         # than that leaves a gap: 8% of a 278px wide phone README is 22px.
COLUMNS = (1, 10, 20, 25)  # each row is cut into one of these numbers of equal slices.
                         # Never mix widths in a row: browsers round their heights differently,
                         # which leaves hairline cracks between rows at some screen sizes.
GRID = 4                 # layout is worked out on a map this many times smaller


def warn(message):
    print("WARNING:", message)


# ---------- reading the projects ----------

def read_ranking():
    """Return [(folder name, tier)], best first."""
    ranking, tier = {}, "CENTER"
    for line in (ROOT / "ranking.txt").read_text("utf-8-sig").splitlines():
        line = line.strip()
        if line.upper().rstrip(":") in TIER_SIZES:
            tier = line.upper().rstrip(":")
        elif line in ranking:
            warn(f"{line} is in ranking.txt twice, using the first one")
        elif line and not line.startswith("#"):
            ranking[line] = tier

    folders = sorted(p.name for p in (ROOT / "projects").glob("*") if p.is_dir())
    for name in [n for n in ranking if n not in folders]:
        warn(f"{name} is in ranking.txt but has no folder in projects, skipping it")
        del ranking[name]
    for name in folders:
        if name not in ranking:
            warn(f"{name} is missing from ranking.txt, putting it last")
            ranking[name] = "EDGE"
    # Tiers always run CENTER, MIDDLE, EDGE, whatever order the file has them in.
    return sorted(ranking.items(), key=lambda item: list(TIER_SIZES).index(item[1]))


def read_project(name, tier):
    folder = ROOT / "projects" / name
    readme = folder / "README.md"
    lines = readme.read_text("utf-8-sig").splitlines() if readme.exists() else []
    lines = [line.strip() for line in lines if line.strip()]
    title = next((line[2:].strip() for line in lines if line.startswith("# ")), name)
    bullets = [line for line in lines if line.startswith(("- ", "* "))]
    sentence = next((line for line in lines if line[0] != "#" and line not in bullets), "")
    items = [re.search(r"\]\((\S+?)\)|(https?://\S+)", line) for line in bullets]
    links = [m[1] or m[2] for m in items if m]
    if not links:
        warn(f"{name} has no links in its README.md, so its icon opens its folder page")

    one_web_link = len(links) == 1 and links[0].startswith(("http://", "https://"))
    icon_file = folder / "icon.png"
    icon = Image.open(icon_file).convert("RGBA") if icon_file.exists() else draw_initials(name, title)
    return {
        "name": name,
        "tier": tier,
        "title": title,
        "tooltip": f"{title}: {sentence}" if sentence else title,
        "url": links[0] if one_web_link else f"{PROJECTS_URL}/{quote(name)}",
        "icon": icon.crop(icon.getchannel("A").getbbox()),
    }


def draw_initials(name, title):
    words = re.findall(r"\w+", title) or [name]
    initials = (words[0][0] + words[1][0] if len(words) > 1 else words[0][:2]).upper()
    hue = hashlib.sha256(name.encode()).digest()[0] / 256
    fill = tuple(round(255 * c) for c in colorsys.hsv_to_rgb(hue, 0.55, 0.85))
    big = Image.new("RGBA", (1024, 1024))
    draw = ImageDraw.Draw(big)
    draw.ellipse((8, 8, 1016, 1016), fill=fill, outline="white", width=48)
    draw.text((512, 512), initials, "white", ImageFont.load_default(440), anchor="mm")
    return big.resize((512, 512), Image.LANCZOS)


# ---------- arranging the icons ----------

def solid(icon):
    """The part of an icon that counts as visible: 255 where it is mostly opaque."""
    return icon.getchannel("A").point(lambda a: 255 if a > 127 else 0)


def fit(image, size):
    scale = size / max(image.size)
    return image.resize([max(1, round(side * scale)) for side in image.size], Image.LANCZOS)


def relative_sizes(projects):
    tiers = [p["tier"] for p in projects]
    return [TIER_SIZES[t] * (1 - TAPER * (i - tiers.index(t)) / tiers.count(t))
            for i, t in enumerate(tiers)]


def spiral(turn):
    """Points from the middle (0, 0) outward to a circle of radius 1, rotated by part of a turn."""
    angle = radius = 0.0
    while radius <= 1:
        a = angle + turn * math.tau
        yield radius * math.cos(a), radius * math.sin(a)
        angle += 0.03 / max(radius, 0.03)
        radius = 0.04 * angle / math.tau


def try_layout(masks, area, visible, turn):
    """Walk the spiral once, giving each icon the first spot where enough of it shows.

    Better icons are placed first and sit on top, so nothing placed later can cover them.
    Returns the icon centers, or None if they don't all fit.
    """
    cx, cy, rx, ry = area
    taken = Image.new("L", (WIDTH // GRID, WIDTH // GRID))
    centers, points = [], spiral(turn)
    for mask in masks:
        w, h = mask.size
        total = mask.histogram()[255]
        for px, py in points:
            x, y = px * rx, py * ry
            if (x / max(1, rx - w / 2)) ** 2 + (y / max(1, ry - h / 2)) ** 2 > 1:
                continue
            left, top = round(cx + x - w / 2), round(cy + y - h / 2)
            spot = taken.crop((left, top, left + w, top + h))
            if ImageChops.darker(spot, mask).histogram()[255] <= total * (1 - visible):
                taken.paste(255, (left, top), mask)
                centers.append((cx + x, cy + y))
                break
        else:
            return None
    return centers


def arrange(projects, height):
    """Use the biggest icons that fit and are easy to click, overlapping only as much as needed.

    Returns the icon spots [(center x, center y, size)] and the slices that go with them.
    """
    cx, cy, rx, ry = NEST_AREA
    area = [cx * WIDTH / GRID, cy * height / GRID, rx * WIDTH / GRID, ry * height / GRID]
    sizes = relative_sizes(projects)
    icons = [fit(p["icon"], MAX_ICON * WIDTH / GRID) for p in projects]
    biggest, smallest, best = MAX_ICON * WIDTH, 0, None
    while biggest > smallest:
        masks = [solid(fit(icon, biggest * s / GRID)) for icon, s in zip(icons, sizes)]
        # The 0.02 covers rounding. Different spiral directions give more layouts to choose from.
        for visible, turn in product((0.9, 0.8, 0.7, MIN_VISIBLE + 0.02), (0, 0.25, 0.5, 0.75)):
            centers = try_layout(masks, area, visible, turn)
            if not centers:
                continue
            owners = Image.new("L", (WIDTH // GRID, height // GRID))
            for i in reversed(range(len(masks))):
                w, h = masks[i].size
                x, y = centers[i]
                owners.paste(i + 1, (round(x - w / 2), round(y - h / 2)), masks[i])
            plan, clickable = plan_slices(owners, len(projects))
            score = sum(c >= MIN_CLICKABLE for c in clickable), min(clickable)
            if not best or score > best_score:
                best_score = score
                spots = [(x * GRID, y * GRID, biggest * s) for (x, y), s in zip(centers, sizes)]
                best = spots, plan, clickable
            if score[0] == len(projects):
                return best
            # Don't shrink forever looking for a perfect layout: settle for the best one.
            smallest = smallest or biggest * 0.7
        biggest *= 0.96
    return best


def paint(nest, projects, spots):
    """Return the finished picture and how much of each icon is visible in it."""
    picture, owners = nest.copy(), Image.new("L", nest.size)
    totals = [0] * len(projects)
    for i in reversed(range(len(projects))):  # best last, so it ends up on top
        x, y, size = spots[i]
        icon = fit(projects[i]["icon"], size)
        corner = round(x - icon.width / 2), round(y - icon.height / 2)
        picture.alpha_composite(icon, corner)
        owners.paste(i + 1, corner, solid(icon))
        totals[i] = solid(icon).histogram()[255]
    shown = owners.histogram()
    visible = [shown[i + 1] / total for i, total in enumerate(totals)]
    return picture, visible


# ---------- cutting it into linked slices ----------

def plan_slices(owners, count):
    """Choose rows, and a number of slices for each, that send the most visible icon area to its own link.

    owners is a map, GRID times smaller than the picture, of which icon (1, 2, 3...) shows where.
    Returns [(top, bottom, owner of each slice)] in units, and each icon's clickable share.
    An icon scores 0 if clicking around its middle would open something else.
    """
    per_unit = UNIT // GRID
    rows = owners.height // per_unit
    cells = [[Counter() for _ in range(100)] for _ in range(rows)]
    shown, sum_x, sum_y = owners.histogram(), Counter(), Counter()
    for i, owner in enumerate(owners.tobytes()):
        if owner:
            y, x = divmod(i, owners.width)
            cells[y // per_unit][x // per_unit][owner] += 1
            sum_x[owner] += x
            sum_y[owner] += y

    # People click the middle of an icon, so the units around it count extra when choosing cuts.
    middles, weights = [], [[dict(cell) for cell in row] for row in cells]
    for icon in range(1, count + 1):
        x, y = sum_x[icon] / shown[icon] / per_unit, sum_y[icon] / shown[icon] / per_unit
        middles.append({(int(y + dy), int(x + dx)) for dy in (-1, 0, 1) for dx in (-1, 0, 1)})
        for y, x in middles[-1]:
            weights[y][x][icon] = weights[y][x].get(icon, 0) + 0.3 * shown[icon]

    def pick(cell, area):
        """The icon that gets this slice, or 0 for plain nest."""
        if not cell:
            return 0
        # Dividing by the square root of its size gives small icons a fairer chance.
        best = max(cell, key=lambda o: (cell[o] / math.sqrt(shown[o]), -o))
        return best if cell[best] >= 0.2 * area * per_unit ** 2 else 0

    # best[y] = (cost, top of last row, its owners) for the cheapest way to cut units 0..y
    best = {0: (0, None, None)}
    for top in range(rows):
        if top not in best:
            continue
        bands = {n: [Counter() for _ in range(n)] for n in COLUMNS}
        for bottom in range(top + 1, min(rows, top + 3 * MIN_ROW) + 1):
            for x, cell in enumerate(weights[bottom - 1]):
                for owner, n in cell.items():
                    for columns, band in bands.items():
                        band[x * columns // 100][owner] += n
            if bottom - top < MIN_ROW:
                continue
            for columns, band in bands.items():
                picks = [pick(cell, (bottom - top) * 100 / columns) for cell in band]
                missed = Counter()
                for cell, p in zip(band, picks):
                    if len(cell) > (p in cell):  # something here isn't picked
                        for owner, n in cell.items():
                            if owner != p:
                                missed[owner] += n
                # Squared, so one badly cut icon costs more than several slightly cut ones.
                lost = sum((n / shown[owner]) ** 2 for owner, n in missed.items())
                cost = best[top][0] + lost + 0.0005 * columns  # avoids pointless extra slices
                if bottom not in best or cost < best[bottom][0]:
                    best[bottom] = cost, top, picks

    plan, links, bottom = [], [], rows  # links[y][x] is the icon that unit opens
    while bottom:
        _, top, picks = best[bottom]
        plan.insert(0, (top, bottom, picks))
        links = [[picks[x * len(picks) // 100] for x in range(100)]] * (bottom - top) + links
        bottom = top

    clickable = []
    for icon, middle in enumerate(middles, 1):
        hits = sum(cells[y][x][icon] for y in range(rows) for x in range(100) if links[y][x] == icon)
        clickable.append(hits / shown[icon] if all(links[y][x] == icon for y, x in middle) else 0)
    return plan, clickable


def write_slices(picture, plan, projects):
    output = ROOT / "output"
    output.mkdir(exist_ok=True)
    files, lines = set(), []
    for top, bottom, owners in plan:
        line, percent = "", 100 // len(owners)
        for column, owner in enumerate(owners):
            left = column * percent
            piece = picture.crop((left * UNIT, top * UNIT, (left + percent) * UNIT, bottom * UNIT))
            # Hash the pixels, not the file, so a new Pillow version doesn't rename everything.
            digest = hashlib.sha256(repr(piece.size).encode() + piece.tobytes()).hexdigest()[:10]
            file = f"nest-{digest}.png"
            files.add(file)
            if not (output / file).exists():
                piece.save(output / file, optimize=True)
            project = projects[owner - 1] if owner else None
            url = project["url"] if project else PROJECTS_URL
            tooltip = project["tooltip"] if project else "All projects"
            alt = project["title"] if project else "All projects"
            line += (f'<a href="{html.escape(url)}" title="{html.escape(tooltip)}">'
                     f'<img src="output/{file}" width="{percent}%" align="top" '
                     f'alt="{html.escape(alt)}"></a>')
        lines.append(line)
    readme = ("<!-- Made by build.py. Don't edit this file, your changes would be overwritten. -->\n"
              "<p>\n" + "<br>\n".join(lines) + "\n</p>\n")
    (ROOT / "README.md").write_text(readme, "utf-8", newline="\n")
    for old in output.glob("nest-*.png"):
        if old.name not in files:
            old.unlink()
    return len(files), sum((output / file).stat().st_size for file in files)


def load_nest():
    nest = Image.open(ROOT / "nest.png").convert("RGBA")
    nest = nest.crop(nest.getchannel("A").getbbox())
    nest = nest.resize((WIDTH, round(nest.height * WIDTH / nest.width)), Image.LANCZOS)
    # Pad the bottom so the height is a whole number of units too.
    padded = Image.new("RGBA", (WIDTH, math.ceil(nest.height / UNIT) * UNIT))
    padded.paste(nest)
    return padded


def main():
    sys.stdout.reconfigure(errors="replace")  # don't crash on emoji in a Windows terminal
    projects = [read_project(name, tier) for name, tier in read_ranking()]
    if not projects:
        sys.exit("No projects yet. Add projects/<name>/README.md and run this again.")
    if len(projects) > 255:
        sys.exit("The nest holds at most 255 projects.")

    nest = load_nest()
    spots, plan, clickable = arrange(projects, nest.height)
    picture, visible = paint(nest, projects, spots)

    for project, seen, clicks in zip(projects, visible, clickable):
        print(f"{project['tier']:7} {seen:4.0%} visible {clicks:4.0%} clickable  "
              f"{project['name']} -> {project['url']}")
        if seen < MIN_VISIBLE:
            sys.exit(f"{project['name']} is less than {MIN_VISIBLE:.0%} visible. Nothing was written.")
        if clicks < MIN_CLICKABLE:
            warn(f"{project['name']} is hard to click because its neighbors are too close")
    count, size = write_slices(picture, plan, projects)
    print(f"Built README.md with {len(projects)} projects, {count} slices, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
