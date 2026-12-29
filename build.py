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

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
PROJECTS_URL = "https://github.com/Shreemahor/Shreemahor/tree/main/projects"

# Where icons may sit in nest.png after its empty border is trimmed, as fractions
# of its width and height: center x, center y, radius x, radius y.
# Change this when nest.png changes.
NEST_AREA = (0.495, 0.48, 0.34, 0.35)
CROWDED = 1.12           # how much wider that area gets as the nest fills up to 30 projects

SMALLEST = 0.6           # size of the lowest-ranked icons compared to the best one
SHRINK = 0.6             # how fast sizes fall from the best to the smallest, rank by rank
GLOW = (1.0, 0.65)       # light each icon casts on the nest: best rank, lowest rank. (0, 0) is off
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
NUDGES = 12              # how often to try fixing a promising layout by moving its blocked icons
GRID = 4                 # layout is worked out on a map this many times smaller


def warn(message):
    print("WARNING:", message)


# ---------- reading the projects ----------

def read_ranking():
    """Return the project folder names, best first."""
    folders = sorted(p.name for p in (ROOT / "projects").glob("*") if p.is_dir())
    ranking = []
    for line in (ROOT / "ranking.txt").read_text("utf-8-sig").splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        if name in ranking:
            warn(f"{name} is in ranking.txt twice, using the first one")
        elif name not in folders:
            warn(f"{name} is in ranking.txt but has no folder in projects, skipping it")
        else:
            ranking.append(name)
    for name in folders:
        if name not in ranking:
            warn(f"{name} is missing from ranking.txt, putting it last")
            ranking.append(name)
    return ranking


def read_project(name):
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
    icon = icon.crop(icon.getchannel("A").getbbox())
    return {
        "name": name,
        "title": title,
        "tooltip": f"{title}: {sentence}" if sentence else title,
        "url": links[0] if one_web_link else f"{PROJECTS_URL}/{quote(name)}",
        "icon": icon,
        "shape": fill_gaps(icon),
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

def solid(mask):
    """Make a soft-edged mask hard: 255 where it is mostly opaque, 0 elsewhere."""
    return mask.point(lambda a: 255 if a > 127 else 0)


def fill_gaps(icon):
    """The icon's outline as if a rubber band were stretched around it (its convex hull).

    This whole shape is clickable, so the gap under a robot arm still opens the robot arm.
    """
    mask = solid(icon.getchannel("A"))
    points = []
    for y in range(mask.height):
        box = mask.crop((0, y, mask.width, y + 1)).getbbox()
        if box:
            points += [(box[0], y), (box[2] - 1, y)]

    def half(points):
        chain = []
        for x, y in points:
            while len(chain) > 1:
                (ax, ay), (bx, by) = chain[-2:]
                if (bx - ax) * (y - ay) > (by - ay) * (x - ax):
                    break
                chain.pop()
            chain.append((x, y))
        return chain[:-1]

    points = sorted(set(points))
    ImageDraw.Draw(mask).polygon(half(points) + half(points[::-1]), fill=255)
    return mask


def fit(image, size):
    scale = size / max(image.size)
    return image.resize([max(1, round(side * scale)) for side in image.size], Image.LANCZOS)


def spiral(turn):
    """Points from the middle (0, 0) outward to a circle of radius 1, rotated by part of a turn."""
    angle = radius = 0.0
    while radius <= 1:
        a = angle + turn * math.tau
        yield radius * math.cos(a), radius * math.sin(a)
        angle += 0.03 / max(radius, 0.03)
        radius = 0.04 * angle / math.tau


def try_layout(masks, art, area, visible, turn, skips):
    """Walk the spiral once, giving each icon the first spot where enough of it shows.

    Better icons are placed first and sit on top, so nothing placed later can cover them.
    masks are the clickable shapes and art is the drawn part of each, and enough of both must show.
    skips says how many good spots each icon should pass up first.
    Returns the icon centers, or None if they don't all fit.
    """
    cx, cy, rx, ry = area
    taken = Image.new("L", (WIDTH // GRID, WIDTH // GRID))
    centers, points = [], spiral(turn)
    for mask, drawn, skip in zip(masks, art, skips):
        w, h = mask.size
        limits = [(m, m.histogram()[255] * (1 - visible)) for m in (mask, drawn)]
        for px, py in points:
            x, y = px * rx, py * ry
            if (x / max(1, rx - w / 2)) ** 2 + (y / max(1, ry - h / 2)) ** 2 > 1:
                continue
            left, top = round(cx + x - w / 2), round(cy + y - h / 2)
            spot = taken.crop((left, top, left + w, top + h))
            if all(ImageChops.darker(spot, m).histogram()[255] <= most for m, most in limits):
                if skip:
                    skip -= 1
                    continue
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
    count = len(projects)
    cx, cy, rx, ry = NEST_AREA
    grow = 1 + (CROWDED - 1) * min(1, (count - 1) / 29)
    area = [n / GRID for n in (cx * WIDTH, cy * height, rx * grow * WIDTH, ry * grow * height)]
    sizes = [SMALLEST + (1 - SMALLEST) * SHRINK ** rank for rank in range(count)]
    shapes = [fit(p["shape"], MAX_ICON * WIDTH / GRID) for p in projects]
    drawings = [fit(p["icon"].getchannel("A"), MAX_ICON * WIDTH / GRID) for p in projects]

    def attempt(visible, turn, skips):
        """Lay the icons out one way. Returns (score, layout, blocked icons), or None if they don't fit."""
        centers = try_layout(masks, art, area, visible, turn, skips)
        if not centers:
            return None
        owners = Image.new("L", (WIDTH // GRID, height // GRID))
        for i in reversed(range(count)):
            w, h = masks[i].size
            x, y = centers[i]
            owners.paste(i + 1, (round(x - w / 2), round(y - h / 2)), masks[i])
        plan, clickable = plan_slices(owners, count)
        blocked = [i for i, share in enumerate(clickable) if share < MIN_CLICKABLE]
        spots = [(x * GRID, y * GRID, biggest * s) for (x, y), s in zip(centers, sizes)]
        return (-len(blocked), min(clickable)), (spots, plan, clickable), blocked

    biggest, smallest, best = MAX_ICON * WIDTH, 0, None
    while biggest > smallest:
        masks, art = ([solid(fit(image, biggest * s / GRID)) for image, s in zip(images, sizes)]
                      for images in (shapes, drawings))
        tries = []
        # The 0.04 covers rounding. Different spiral directions give more layouts to choose from.
        for visible, turn in product((0.9, 0.8, 0.7, MIN_VISIBLE + 0.04), (0, 0.25, 0.5, 0.75)):
            result = attempt(visible, turn, [0] * count)
            if result:
                if not result[2]:
                    return result[1]
                tries.append((result, visible, turn))
        tries.sort(key=lambda t: t[0][0], reverse=True)
        for result, visible, turn in tries[:2]:  # nudge the two most promising ones
            skips = [0] * count
            for _ in range(NUDGES):
                if not best or result[0] > best[0]:
                    best = result
                skips[result[2][0]] += 4  # slide the first blocked icon along a bit
                result = attempt(visible, turn, skips)
                if not result:
                    break
                if not result[2]:
                    return result[1]
        # Don't shrink forever looking for a perfect layout: settle for the best one.
        if best:
            smallest = smallest or biggest * 0.7
        biggest *= 0.96
    return best[1]


def glow_color(icon):
    """The icon's most colorful color, at full brightness."""
    total = [0, 0, 0]
    for r, g, b, a in icon.resize((32, 32)).getdata():
        weight = (a * (max(r, g, b) - min(r, g, b))) ** 2
        total = [t + weight * c for t, c in zip(total, (r, g, b))]
    return [t / max(total) if max(total) else 1 for t in total]


def add_glow(nest, projects, spots):
    """Let every icon light up the nest around it, a little more for better ranks."""
    light = Image.new("RGB", (nest.width // GRID, nest.height // GRID))
    for rank, (project, (x, y, size)) in enumerate(zip(projects, spots)):
        shape = fit(project["icon"].getchannel("A"), size / GRID)
        spot = Image.new("L", light.size)
        spot.paste(shape, (round(x / GRID - shape.width / 2), round(y / GRID - shape.height / 2)))
        near, far = (spot.filter(ImageFilter.GaussianBlur(size / GRID * r)) for r in (0.07, 0.25))
        halo = ImageChops.screen(near, far)
        power = GLOW[0] + (GLOW[1] - GLOW[0]) * rank / max(1, len(projects) - 1)
        channels = [halo.point(lambda v, c=c: round(v * c * power)) for c in glow_color(project["icon"])]
        light = ImageChops.screen(light, Image.merge("RGB", channels))
    light = light.resize(nest.size, Image.BICUBIC)
    twigs = nest.convert("RGB")
    lit = ImageChops.add(twigs, ImageChops.multiply(twigs, light))      # brightens the twigs
    lit = ImageChops.screen(lit, light.point(lambda v: round(v * 0.75)))  # and adds a soft haze
    lit.putalpha(nest.getchannel("A"))
    return lit


def paint(nest, projects, spots):
    """Return the finished picture and how much of each icon is visible in it."""
    picture, owners = add_glow(nest, projects, spots), Image.new("L", nest.size)
    totals = [0] * len(projects)
    for i in reversed(range(len(projects))):  # best last, so it ends up on top
        x, y, size = spots[i]
        icon = fit(projects[i]["icon"], size)
        corner = round(x - icon.width / 2), round(y - icon.height / 2)
        picture.alpha_composite(icon, corner)
        drawn = solid(icon.getchannel("A"))
        owners.paste(i + 1, corner, drawn)
        totals[i] = drawn.histogram()[255]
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

    # The same weights added up per slice, for each number of columns: slices[columns][y]
    slices = {columns: [] for columns in COLUMNS}
    for columns, slice_rows in slices.items():
        for row in weights:
            total = Counter()
            for x, cell in enumerate(row):
                for owner, n in cell.items():
                    total[x * columns // 100, owner] += n
            slice_rows.append([(x, owner, n) for (x, owner), n in total.items()])

    # best[y] = (cost, top of last row, its owners) for the cheapest way to cut units 0..y
    best = {0: (0, None, None)}
    roots = [math.sqrt(n) for n in shown]
    for top in range(rows):
        if top not in best:
            continue
        for columns, slice_rows in slices.items():
            band = [{} for _ in range(columns)]
            for bottom in range(top + 1, min(rows, top + 3 * MIN_ROW) + 1):
                for x, owner, n in slice_rows[bottom - 1]:
                    band[x][owner] = band[x].get(owner, 0) + n
                if bottom - top < MIN_ROW:
                    continue
                least = 0.2 * (bottom - top) * 100 / columns * per_unit ** 2
                picks, missed = [], {}
                for cell in band:
                    # Give the slice to the icon with the most in it, or 0 for plain nest.
                    # Dividing by the square root of its size gives small icons a fairer chance.
                    pick = max(cell, key=lambda o: cell[o] / roots[o]) if len(cell) > 1 else next(iter(cell), 0)
                    if pick and cell[pick] < least:
                        pick = 0
                    picks.append(pick)
                    for owner, n in cell.items():
                        if owner != pick:
                            missed[owner] = missed.get(owner, 0) + n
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

    hits = Counter()
    for cell_row, link_row in zip(cells, links):
        for cell, link in zip(cell_row, link_row):
            hits[link] += cell.get(link, 0)
    clickable = [hits[icon] / shown[icon] if all(links[y][x] == icon for y, x in middle) else 0
                 for icon, middle in enumerate(middles, 1)]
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
    projects = [read_project(name) for name in read_ranking()]
    if not projects:
        sys.exit("No projects yet. Add projects/<name>/README.md and run this again.")
    if len(projects) > 255:
        sys.exit("The nest holds at most 255 projects.")

    nest = load_nest()
    spots, plan, clickable = arrange(projects, nest.height)
    picture, visible = paint(nest, projects, spots)

    for rank, (project, seen, clicks) in enumerate(zip(projects, visible, clickable), 1):
        print(f"{rank:3}. {seen:4.0%} visible {clicks:4.0%} clickable  "
              f"{project['name']} -> {project['url']}")
        if seen < MIN_VISIBLE:
            sys.exit(f"{project['name']} is less than {MIN_VISIBLE:.0%} visible. Nothing was written.")
        if clicks < MIN_CLICKABLE:
            warn(f"{project['name']} is hard to click because its neighbors are too close")
    count, size = write_slices(picture, plan, projects)
    print(f"Built README.md with {len(projects)} projects, {count} slices, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
