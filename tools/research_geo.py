"""Geometry for the research agent: coordinates, fitting a map page to the ground, tracing lines.

The model says which points it means, the numbers are computed here. Everything is kept in
UTM zone 32 (metres, ETRS89), the system German planning documents use, and converted to
longitude/latitude only for output.
"""
from __future__ import annotations

import io
import math
import re
import struct
import urllib.request

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont
from scipy import ndimage
from skimage.graph import route_through_array

UA = "Mozilla/5.0 (compatible; research-agent/1.0)"
TILES = ("https://sgx.geodatenzentrum.de/wmts_basemapde/tile/1.0.0/de_basemapde_web_raster_farbe/"
         "default/GLOBAL_WEBMERCATOR/{z}/{y}/{x}.png")
COLOURS = ("#d62728", "#1f4fd6", "#8a2be2", "#e07b00", "#0a8f5b", "#c2187f", "#5b4636", "#008b9a")

# --- UTM (Krueger series, ETRS89/WGS84, better than 1 mm inside and next to the zone) ------------
_F = 1 / 298.257222101
_N = _F / (2 - _F)
_A = 6378137 / (1 + _N) * (1 + _N ** 2 / 4 + _N ** 4 / 64)
_ALPHA = (_N / 2 - 2 / 3 * _N ** 2 + 5 / 16 * _N ** 3, 13 / 48 * _N ** 2 - 3 / 5 * _N ** 3, 61 / 240 * _N ** 3)
_BETA = (_N / 2 - 2 / 3 * _N ** 2 + 37 / 96 * _N ** 3, _N ** 2 / 48 + _N ** 3 / 15, 17 / 480 * _N ** 3)
_DELTA = (2 * _N - 2 / 3 * _N ** 2 - 2 * _N ** 3, 7 / 3 * _N ** 2 - 8 / 5 * _N ** 3, 56 / 15 * _N ** 3)
_K = 0.9996


def to_utm(lon: float, lat: float, zone: int = 32) -> tuple[float, float]:
    phi, lam = math.radians(lat), math.radians(lon - (zone * 6 - 183))
    c = 2 * math.sqrt(_N) / (1 + _N)
    t = math.sinh(math.atanh(math.sin(phi)) - c * math.atanh(c * math.sin(phi)))
    xi, eta = math.atan2(t, math.cos(lam)), math.atanh(math.sin(lam) / math.sqrt(1 + t * t))
    e = eta + sum(a * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, a in enumerate(_ALPHA, 1))
    n = xi + sum(a * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, a in enumerate(_ALPHA, 1))
    return 500000 + _K * _A * e, _K * _A * n


def to_lonlat(e: float, n: float, zone: int = 32) -> tuple[float, float]:
    xi, eta = n / (_K * _A), (e - 500000) / (_K * _A)
    xi0 = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(_BETA, 1))
    eta0 = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(_BETA, 1))
    chi = math.asin(math.sin(xi0) / math.cosh(eta0))
    phi = chi + sum(d * math.sin(2 * j * chi) for j, d in enumerate(_DELTA, 1))
    return zone * 6 - 183 + math.degrees(math.atan2(math.sinh(eta0), math.cos(xi0))), math.degrees(phi)


# --- fitting a map image to the ground -----------------------------------------------------------
def fit(pixels: list, ground: list) -> tuple[list[float], list[float]]:
    """North-up or rotated map without distortion: e = a*x + b*y + c, n = b*x - a*y + d.
    Returns the four numbers and the error of each control point in metres."""
    rows, values = [], []
    for (x, y), (e, n) in zip(pixels, ground):
        rows += [[x, y, 1, 0], [-y, x, 0, 1]]
        values += [e, n]
    origin = np.array([ground[0][0], ground[0][1]] * len(ground))
    (a, b, c, d), *_ = np.linalg.lstsq(np.array(rows, float), np.array(values) - origin, rcond=None)
    params = [float(a), float(b), float(c + ground[0][0]), float(d + ground[0][1])]
    errors = [math.dist(apply(params, p), g) for p, g in zip(pixels, ground)]
    return params, errors


def apply(params: list[float], point) -> tuple[float, float]:
    a, b, c, d = params
    x, y = point
    return a * x + b * y + c, b * x - a * y + d


def without_each(pixels: list, ground: list) -> list[float]:
    """Error of each control point when the others alone place the map. A wrong point cannot hide in the average."""
    out = []
    for i in range(len(pixels)):
        params, _ = fit(pixels[:i] + pixels[i + 1:], ground[:i] + ground[i + 1:])
        out.append(math.dist(apply(params, pixels[i]), ground[i]))
    return out


def tilt(params: list[float], lon: float, lat: float) -> float:
    """Degrees by which the top of the fitted map points away from true north."""
    return math.degrees(math.atan2(-params[1], params[0])) + (lon - 9) * math.sin(math.radians(lat))


def hectares(ring: list) -> float:
    """Area of a lon/lat ring."""
    p = [to_utm(*c) for c in ring]
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))) / 20000


# --- fitting by the network of roads or parcels ---------------------------------------------------
def network(kind: str, bounds: tuple[float, float, float, float]) -> tuple[np.ndarray, float, float, float]:
    """What a printed map is compared with, as a mask in UTM: the main roads of the base map, or all parcel
    boundaries. bounds in UTM metres; returns mask, left, top, metres per pixel."""
    w, s, e, n = bounds
    if kind == "parcels":
        m = max(e - w, n - s) / 4000
        url = (PARCELS.split("&BBOX")[0] + f"&BBOX={w},{s},{e},{n}&WIDTH={round((e - w) / m)}&HEIGHT={round((n - s) / m)}")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120) as r:
            return np.array(Image.open(io.BytesIO(r.read())).convert("L")) < 170, w, n, m
    corners = [to_lonlat(*c) for c in ((w, s), (w, n), (e, s), (e, n))]
    image, at = basemap((min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners)), 2600)
    hsv = np.array(image.convert("HSV")).astype(int)
    yellow = (hsv[..., 0] > 28) & (hsv[..., 0] < 48) & (hsv[..., 1] > 70) & (hsv[..., 2] > 180)
    m = max(e - w, n - s) / 2000
    xs, ys = np.meshgrid(np.linspace(w, e, 9), np.linspace(n, s, 9))  # the projection is smooth: a few points are enough
    px = np.array([at(*to_lonlat(x, y)) for x, y in zip(xs.ravel(), ys.ravel())])
    cols, rows = np.meshgrid(np.arange(round((e - w) / m)), np.arange(round((n - s) / m)))
    grid = [rows * m / (n - s) * 8, cols * m / (e - w) * 8]
    x, y = (ndimage.map_coordinates(px[:, i].reshape(9, 9), grid, order=3, mode="nearest") for i in (0, 1))
    return ndimage.map_coordinates(yellow.astype(np.uint8), [y, x], order=0) > 0, w, n, m


def same_colour(rgb: np.ndarray, colour, tolerance: int = 60, tint: int = 12, least: float = .4) -> np.ndarray:
    """Pixels of a printed line. Thin lines are blurred with the paper, so the tint counts more than the brightness."""
    hsv = np.array(Image.fromarray(rgb).convert("HSV")).astype(int)
    h, s, v = np.array(Image.new("RGB", (1, 1), tuple(int(c) for c in colour)).convert("HSV"))[0, 0].astype(int)
    if s < 50 or not tint:  # grey or black, or no tint wanted
        return (np.linalg.norm(rgb.astype(int) - np.array(colour), axis=2) < tolerance) & ((hsv[..., 1] < 50) | (s >= 50))
    turn = np.abs((hsv[..., 0] - h + 128) % 256 - 128)
    return (turn < tint) & (hsv[..., 1] > max(50, s * least)) & (hsv[..., 2] > v * .5)


def snap(rgb: np.ndarray, colour, params: list[float], kind: str) -> dict:
    """align() with several readings of the colour; the clearest result counts. clear says how much worse the best
    other position is: near 1 the lines fit almost as well elsewhere, so the result means nothing."""
    grey = max(colour) - min(colour) < 25
    tries = [{"tolerance": x} for x in (20, 30, 45)] if grey else [{"tint": x, "least": y} for x, y in ((12, .4), (20, .25), (30, .25), (20, .55))] + [{"tolerance": 55, "tint": 0}]
    best = None
    for options in tries:
        mask = same_colour(rgb, colour, **options)
        if not 150 <= mask.sum() <= mask.size * .2:
            continue
        rows, cols = np.nonzero(mask)
        found = align(np.c_[cols, rows], params, kind, 900 if kind == "roads" else 500)
        found |= {"clear": found["second"] / max(found["score"], .1), "pixels": np.c_[cols, rows]}
        if best is None or found["clear"] * found["near"] > best["clear"] * best["near"]:
            best = found
    if best is None:
        raise ValueError("this colour is hardly there, or covers too much of the image")
    return best


def snap_lines(lines: list[list], params: list[float], kind: str) -> dict:
    """align() with traced lines instead of a colour."""
    points = np.array([(p[0] + (q[0] - p[0]) * k / n, p[1] + (q[1] - p[1]) * k / n) for line in lines for p, q in zip(line, line[1:])
                       for n in [max(1, round(math.dist(p, q) / 3))] for k in range(n)])
    if len(points) < 30:
        raise ValueError("the traces are too short")
    found = align(points, params, kind)
    return found | {"clear": found["second"] / max(found["score"], .1), "pixels": points}


def align(points: np.ndarray, params: list[float], kind: str, reach: float = 900) -> dict:
    """Move, turn and scale a roughly placed map until its printed lines lie on the real ones.
    points: pixels of those lines on the page. The rough placement may be off by about reach metres."""
    from scipy.optimize import minimize
    rng = np.random.default_rng(1)
    points = points[rng.permutation(len(points))[:4000]].astype(float)
    a, b, c, d = params
    ground = np.c_[a * points[:, 0] + b * points[:, 1] + c, b * points[:, 0] - a * points[:, 1] + d]
    middle = ground.mean(0)
    low, high = ground.min(0) - 2 * reach, ground.max(0) + 2 * reach
    mask, left, top, m = network(kind, (*low, *high))
    if not mask.any():
        raise ValueError("no such lines in this region")
    away = ndimage.distance_transform_edt(~mask) * m
    rel = ground - middle

    def distances(v, sample=slice(None)):
        k, turn, dx, dy = 1 + v[0], v[1], v[2], v[3]
        co, si = k * math.cos(turn), k * math.sin(turn)
        x = rel[sample, 0] * co - rel[sample, 1] * si + middle[0] + dx
        y = rel[sample, 0] * si + rel[sample, 1] * co + middle[1] + dy
        return ndimage.map_coordinates(away, [(top - y) / m, (x - left) / m], order=1, mode="nearest")

    def cost(v, cap, sample=slice(None)):
        return float(np.minimum(distances(v, sample), cap).mean()) + turned(v)
    # maps have north at the top: in their grid it is between 1.3 degrees left and 3.6 degrees right of true north
    tilted = tilt(params, *to_lonlat(*middle))
    allowed = (-1.3, 3.6) if -12 < tilted < 14 else (tilted - 6, tilted + 6)

    def turned(v) -> float:
        now = tilted - math.degrees(v[1])
        out = 200 * max(0.0, allowed[0] - now, now - allowed[1])  # metres of penalty per degree
        # a map shrunk to a point or pushed far away fits everywhere and means nothing
        return out + 5000 * max(0.0, abs(v[0]) - .12) + max(0.0, math.hypot(v[2], v[3]) - 1.5 * reach)
    few, step, starts = slice(0, 500), reach / 4, []
    cap = max(150.0, reach / 4)
    for k in np.arange(-.09, .091, .03):
        for turn in np.radians(tilted - np.linspace(*allowed, 5)):
            for dx in np.arange(-reach, reach + 1, step):
                for dy in np.arange(-reach, reach + 1, step):
                    v = (k, turn, dx, dy)
                    starts.append((cost(v, cap, few), v))
    starts.sort(key=lambda s: s[0])
    size = np.abs(rel).max()
    found = []
    for _, v in starts[:24]:
        v = np.array(v)
        for cap_now in (cap, cap / 3, 40):
            scale = np.array([size, size, 1, 1])  # all four in metres
            v = minimize(lambda u: cost(u / scale, cap_now), v * scale, method="Powell", options={"xtol": .5, "ftol": 1e-5}).x / scale
        found.append((cost(v, 40), tuple(v)))
    found.sort(key=lambda s: s[0])
    best = found[0][1]
    others = [f for f, v in found if math.dist(v[2:], best[2:]) > 150]
    k, turn, dx, dy = 1 + best[0], best[1], best[2], best[3]
    co, si = k * math.cos(turn), k * math.sin(turn)
    na, nb = a * co - b * si, b * co + a * si
    origin = np.array([c, d]) - middle
    out = [na, nb, float(origin[0] * co - origin[1] * si + middle[0] + dx), float(origin[0] * si + origin[1] * co + middle[1] + dy)]
    off = distances(best)
    return {"params": [float(x) for x in out], "near": float((off < 40).mean()), "median": float(np.median(off)),
            "moved": math.hypot(dx, dy), "scaled": k, "score": found[0][0], "second": min(others, default=40.0)}


# --- tracing -------------------------------------------------------------------------------------
def colour_at(rgb: np.ndarray, x: float, y: float, radius: int) -> np.ndarray:
    """The most saturated colour near a point: lines are coloured, the base map is mostly pale."""
    h, w = rgb.shape[:2]
    part = rgb[max(0, int(y) - radius):min(h, int(y) + radius + 1), max(0, int(x) - radius):min(w, int(x) + radius + 1)]
    flat = part.reshape(-1, 3).astype(int)
    spread = flat.max(1) - flat.min(1)
    return np.median(flat[spread >= np.percentile(spread, 92)], axis=0)


def trace(rgb: np.ndarray, via: list, colour=None, tolerance: int = 60) -> dict:
    """Follow one colour through the given points. Works for thin lines and for broad bands,
    where the path keeps to the middle and the width of the band is measured."""
    size = max(rgb.shape[:2])
    radius = max(6, size // 110)
    if colour is None:
        colour = colour_at(rgb, *via[0], radius)
    mask = np.linalg.norm(rgb.astype(int) - np.array(colour), axis=2) < tolerance
    mask = ndimage.binary_closing(mask, iterations=2)
    if not mask.any():
        raise ValueError("nothing on the page has this colour")
    depth = ndimage.distance_transform_edt(mask)
    away, nearest = ndimage.distance_transform_edt(~mask, return_indices=True)
    cost = np.where(mask, 1 + 6 / (depth + .5), 60.0)
    snapped, moved = [], []
    for x, y in via:
        x, y = min(max(int(x), 0), rgb.shape[1] - 1), min(max(int(y), 0), rgb.shape[0] - 1)
        moved.append(float(away[y, x]))
        snapped.append((int(nearest[0][y, x]), int(nearest[1][y, x])))
    far = [i + 1 for i, d in enumerate(moved) if d > 3 * radius]
    if far:
        raise ValueError(f"points {far} are far from anything in the colour rgb{tuple(int(c) for c in colour)}; "
                         "zoom in and read the positions again, or give the colour")
    path = []
    for p, q in zip(snapped, snapped[1:]):
        path += route_through_array(cost, p, q, fully_connected=True, geometric=True)[0]
    on = float(np.mean([mask[p] for p in path]))
    width = 2 * float(np.median([depth[p] for p in path]))
    line = simplify([(float(x), float(y)) for y, x in path], max(1.5, size / 900, width / 8))
    return {"points": line, "colour": [int(c) for c in colour], "on_colour": on, "width_px": width}


def outlines(rgb: np.ndarray, colour, tolerance: int, least: float) -> list[list]:
    """Outline of every closed area of one colour, the largest first. Holes such as lettering belong to the area."""
    from skimage.measure import find_contours
    mask = np.linalg.norm(rgb.astype(int) - np.array(colour), axis=2) < tolerance
    mask = ndimage.binary_fill_holes(ndimage.binary_closing(np.pad(mask, 3), iterations=2))
    mask = ndimage.binary_opening(mask, iterations=2)  # lines of the same colour are no areas
    labels, count = ndimage.label(mask)
    sizes = ndimage.sum(mask, labels, range(1, count + 1)) if count else []
    out = []
    for k in sorted(range(count), key=lambda k: -sizes[k]):
        if sizes[k] < least or len(out) == 40:
            break
        ring = max(find_contours(np.pad(labels == k + 1, 1).astype(float), .5), key=len) - 4
        half = len(ring) // 2
        xy = [(float(x), float(y)) for y, x in ring]
        out.append(simplify(xy[:half + 1], 1.5)[:-1] + simplify(xy[half:], 1.5)[:-1])
    return out


def simplify(points: list, tolerance: float) -> list:
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    length = math.dist(points[0], points[-1]) or 1e-9
    far, at = max((abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / length if length > 1e-6
                   else math.dist((x, y), (x1, y1)), i) for i, (x, y) in enumerate(points[1:-1], 1))
    if far <= tolerance:
        return [points[0], points[-1]]
    return simplify(points[:at + 1], tolerance)[:-1] + simplify(points[at:], tolerance)


# --- pictures for the model ----------------------------------------------------------------------
def font(size: int):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        try:
            return ImageFont.truetype("arial.ttf", size)
        except OSError:
            return ImageFont.load_default()


def with_grid(image: Image.Image) -> Image.Image:
    """Thin lines every 100 thousandths with their numbers, so positions can be read off."""
    image = image.convert("RGB")
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw, (w, h) = ImageDraw.Draw(layer), image.size
    f = font(max(11, w // 85))
    for k in range(100, 1000, 100):
        x, y = w * k / 1000, h * k / 1000
        draw.line([(x, 0), (x, h)], fill=(0, 0, 0, 70))
        draw.line([(0, y), (w, y)], fill=(0, 0, 0, 70))
        for at in ((x + 2, 1), (2, y + 1)):
            box = draw.textbbox(at, str(k), font=f)
            draw.rectangle(box, fill=(255, 255, 255, 215))
            draw.text(at, str(k), fill=(0, 0, 0, 255), font=f)
    return Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB")


def draw_lines(image: Image.Image, lines: list, width: int = 3) -> Image.Image:
    """lines: [(points, colour, label)] in pixels; corners are marked."""
    image = image.convert("RGB")
    draw, f = ImageDraw.Draw(image), font(max(12, image.width // 75))
    for points, colour, label in lines:
        points = [tuple(p) for p in points]
        if len(points) > 3 and points[0] == points[-1]:  # an area: filled, corners not marked
            layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
            ImageDraw.Draw(layer).polygon(points, fill=(*ImageColor.getrgb(colour), 80))
            image = Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB")
            draw = ImageDraw.Draw(image)
            draw.line(points, fill=colour, width=width)
            x, y = sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)
            box = draw.textbbox((x, y), label, font=f, anchor="mm")
            draw.rectangle([box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2], fill="white")
            draw.text((x, y), label, fill=colour, font=f, anchor="mm")
            continue
        if len(points) > 1:
            draw.line(points, fill="white", width=width + 3)
            draw.line(points, fill=colour, width=width)
        for x, y in points:
            draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=colour, outline="white")
        x, y = points[len(points) // 2]
        box = draw.textbbox((x + 8, y - 8), label, font=f)
        draw.rectangle([box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2], fill="white")
        draw.text((x + 8, y - 8), label, fill=colour, font=f)
    return image


def world(lon: float, lat: float, z: int) -> tuple[float, float]:
    s = 256 * 2 ** z
    return (lon + 180) / 360 * s, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * s


_tiles: dict[str, Image.Image] = {}


def basemap(bounds: tuple[float, float, float, float], size: int = 1200):
    """Official base map for (west, south, east, north); returns the image and lon/lat -> pixel."""
    west, south, east, north = bounds
    for z in range(17, 6, -1):
        x0, y0 = world(west, north, z)
        x1, y1 = world(east, south, z)
        if max(x1 - x0, y1 - y0) <= size:
            break
    pad = 40
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    image = Image.new("RGB", (max(200, int(x1 - x0)), max(200, int(y1 - y0))), "#f2f2ee")
    for tx in range(int(x0 // 256), int(x1 // 256) + 1):
        for ty in range(int(y0 // 256), int(y1 // 256) + 1):
            url = TILES.format(z=z, x=tx, y=ty)
            if url not in _tiles:
                try:
                    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
                        _tiles[url] = Image.open(io.BytesIO(r.read())).convert("RGB")
                except OSError:
                    continue
            image.paste(_tiles[url], (int(tx * 256 - x0), int(ty * 256 - y0)))
    return image, lambda lon, lat: (world(lon, lat, z)[0] - x0, world(lon, lat, z)[1] - y0)


def basemap_bounds(bounds: tuple, size: tuple[int, int]) -> list[float]:
    """Zoom, left, top, width and height of an image made by basemap(), to read positions off it again."""
    west, south, east, north = bounds
    for z in range(17, 6, -1):
        x0, y0 = world(west, north, z)
        x1, y1 = world(east, south, z)
        if max(x1 - x0, y1 - y0) <= 1200:
            break
    return [z, x0 - 40, y0 - 40, *size]


def ground_at(g: list[float], x: float, y: float) -> tuple[float, float]:
    """Position in thousandths of a base map image -> lon/lat."""
    z, left, top, w, h = g
    s = 256 * 2 ** z
    px, py = left + w * x / 1000, top + h * y / 1000
    return px / s * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / s))))


# --- geodata -------------------------------------------------------------------------------------
def shapefile(shp: bytes, dbf: bytes, prj: str, coding: str = "utf-8") -> list[dict]:
    """Shapes of an ESRI shapefile with their attributes, in lon/lat. Rings that are holes are left out."""
    zone = re.search(r"UTM[_ ]zone[_ ](32|33)N?", prj, re.I)
    if not zone and not prj.strip().upper().startswith("GEOGCS"):
        raise ValueError(f"unknown coordinate system: {prj[:120]}")

    def place(x: float, y: float) -> list[float]:
        return list(to_lonlat(x % 1_000_000, y, int(zone[1]))) if zone else [x, y]
    count, head, size = struct.unpack("<IHH", dbf[4:12])
    fields, at = [], 32
    while dbf[at] != 13:
        fields.append((dbf[at:at + 11].split(b"\0")[0].decode("ascii", "replace"), dbf[at + 16]))
        at += 32
    rows = []
    for i in range(count):
        row, at, values = dbf[head + i * size:head + (i + 1) * size], 1, {}
        for name, length in fields:
            values[name] = " ".join(row[at:at + length].decode(coding, "replace").replace("\0", " ").split())
            at += length
        rows.append(values)
    out, at, n = [], 100, 0
    while at + 12 <= len(shp):
        length = struct.unpack(">i", shp[at + 4:at + 8])[0] * 2
        body, at = shp[at + 8:at + 8 + length], at + 8 + length
        values, n = rows[n] if n < len(rows) else {}, n + 1
        kind = struct.unpack("<i", body[:4])[0] % 10
        if kind == 1:
            parts = [[struct.unpack("<dd", body[4:20])]]
        elif kind in (3, 5):
            p, total = struct.unpack("<ii", body[36:44])
            starts = [*struct.unpack(f"<{p}i", body[44:44 + 4 * p]), total]
            points = list(struct.iter_unpack("<dd", body[44 + 4 * p:44 + 4 * p + 16 * total]))
            parts = [points[a:b] for a, b in zip(starts, starts[1:])]
            if kind == 5:  # outer rings run clockwise
                parts = [r for r in parts if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1])) < 0]
        else:
            continue
        out.append({"kind": {1: "point", 3: "line", 5: "area"}[kind], "about": values, "parts": [[place(*c) for c in r] for r in parts]})
    return out


# --- parcels -------------------------------------------------------------------------------------
PARCELS = ("https://geoservices.bayern.de/od/wms/alkis/v1/parzellarkarte?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0"
           "&LAYERS=by_alkis_parzellarkarte_umr_schwarz&STYLES=&CRS=EPSG:25832&FORMAT=image/png"
           "&BBOX={w},{s},{e},{n}&WIDTH={px}&HEIGHT={px}")  # Bavarian survey office, open data, CC BY 4.0


def region_at(free: np.ndarray, row: int, col: int) -> np.ndarray:
    """The area around a pixel up to the boundary lines. Buildings and lettering inside count as part of it."""
    labels, _ = ndimage.label(free)  # only straight neighbours, so nothing leaks diagonally through a line
    near = labels[max(0, row - 6):row + 7, max(0, col - 6):col + 7]
    start = labels[row, col] or np.bincount(near[near > 0]).argmax()
    region = ndimage.binary_fill_holes(labels == start)
    for _ in range(8):  # the middle may lie in a building: go on to the area that encloses it completely
        edge = region.any(0)[[0, -1]].any() or region.any(1)[[0, -1]].any()
        around = np.unique(labels[ndimage.binary_dilation(region, iterations=3) & ~region])
        around = around[around > 0]
        outer = None if edge or not len(around) else next((ndimage.binary_fill_holes(labels == k) for k in around
                                                          if (ndimage.binary_fill_holes(labels == k) & region).sum() == region.sum()), None)
        if outer is None:
            break
        region = outer
    return region


def parcel_outline(lon: float, lat: float) -> dict:
    """Outline of the parcel around a point, read off the official parcel map. Long streams are cut at 2.5 km."""
    from skimage.measure import find_contours
    e, n = to_utm(lon, lat)
    for half, px in ((150, 1500), (400, 2000), (1000, 3000), (2500, 5000)):
        url = PARCELS.format(w=e - half, s=n - half, e=e + half, n=n + half, px=px)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=90) as r:
            free = np.array(Image.open(io.BytesIO(r.read())).convert("L")) > 200
        region = region_at(free, px // 2, px // 2)
        cut = bool(region[[0, -1]].any() or region[:, [0, -1]].any())
        if not cut:
            break
    ring = max(find_contours(np.pad(region, 1).astype(float), .5), key=len) - 1
    m = 2 * half / px
    points = simplify([(float(x), float(y)) for y, x in ring[:len(ring) // 2 + 1]], 1.2)[:-1] \
        + simplify([(float(x), float(y)) for y, x in ring[len(ring) // 2:]], 1.2)[:-1]
    return {"ring": [[round(c, 6) for c in to_lonlat(e - half + x * m, n + half - y * m)] for x, y in points],
            "m2": round(float(region.sum()) * m * m), "cut": cut}
