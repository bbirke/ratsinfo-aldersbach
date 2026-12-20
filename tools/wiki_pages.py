"""Render the wiki articles in data/wiki/articles/ as pages of the archive.

Called by build_archive.py for each language. Articles are Markdown with lasting source
references in square brackets, several separated by "; ":
    [12.11.2025#TOP04-05; 2026-04:16; doc:niederschrift-auszug-1]
An agenda item links to its decision page, a newsletter page or document to the PDF.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from html import escape
import math
import random
import re
import shutil
import textwrap

REF = re.compile(r"\s*\[((?:\d\d\.\d\d\.\d{4}#TOP|\d{4}-\d\d:\d|doc:)[^\]]*)\]")


def load(ba, lang: str) -> list[dict]:
    """Subjects that have an article in this language, with its text."""
    base = ba.ROOT / "data/wiki"
    if not (base / "subjects.json").exists():
        return []
    out = []
    for subject in json.loads((base / "subjects.json").read_text(encoding="utf-8"))["subjects"]:
        path = base / "articles" / f"{subject['slug']}.{lang}.md"
        if path.exists():
            text = path.read_text(encoding="utf-8").strip()
            head, _, body = text.partition("\n")
            lead = REF.sub("", body.strip().split("\n\n")[0])
            out.append(subject | {"title": head.lstrip("# ").strip(), "body": body.strip(), "lead": lead})
    return out


def source_link(ba, ref: str, items: dict, docs: dict, root: str) -> str | None:
    esc, T = ba.esc, ba.T
    if ref.startswith("doc:"):
        doc = docs.get(ref[4:])
        return doc and f'{T("Document")}: <a href="{ba.doc_href(doc, root)}">{esc(doc["_title"])}</a>'
    if "#TOP" in ref:
        it = items.get(ref)
        return it and (f'{T("Council meeting of {date}, TOP {top}").format(date=esc(it["meeting_date"]), top=esc(it["top"]))}: '
                       f'<a href="{root}{ba.decision_path(it)}">{ba.heading(it, 110)}</a>')
    issue, page = ref.split(":")
    name = f"klosterkurier-{issue}"
    return (f'{esc(ba.issue_label(name))}: <a href="{ba.site(root)}files/klosterkurier/{name}.pdf#page={page}">'
            f'{T("page {n}").format(n=page)}</a>')


UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def contents(ba, html: str) -> str:
    """The contents of an article page from its h2 headings, for the left column (a folded block on phones)."""
    heads = re.findall(r'<h2 id="([^"]+)"[^>]*>(.*?)</h2>', html)
    if len(heads) < 2:
        return ""
    rows = "".join(f'<li><a href="#{i}">{re.sub(r"<sup.*?</sup>|<[^>]+>", "", t)}</a></li>' for i, t in heads)
    return (f'<details class="wiki-toc" open data-toc><summary>{ba.T("Contents")}</summary>'
            f'<ol>{rows}</ol></details>')


def render_body(ba, text: str, resolve) -> tuple[str, list[str]]:
    """HTML of the article and its sources in the order they are first cited."""
    order: list[str] = []

    def inline(part: str) -> str:
        out, pos = [], 0
        for m in REF.finditer(part):
            out.append(ba.esc(part[pos:m.start()]))
            marks = []
            for ref in (r.strip() for r in m[1].split(";")):
                if resolve(ref) is None:
                    print(f"WARNING: wiki cites unknown source {ref}")
                    continue
                if ref not in order:
                    order.append(ref)
                n = order.index(ref) + 1
                tip = ba.esc(re.sub(r"<[^>]+>", "", resolve(ref)))  # what the number stands for, on hover
                marks.append(f'<a href="#q{n}" title="{tip}" aria-label="{ba.T("Source {n}").format(n=n)}">{n}</a>')
            out.append(f'<sup class="cite">{" ".join(marks)}</sup>' if marks else "")
            pos = m.end()
        out.append(ba.esc(part[pos:]))
        html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", "".join(out))
        return re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"<em>\1</em>", html)

    blocks = []
    for n, block in enumerate(re.split(r"\n\s*\n", text)):
        block = block.strip()
        if block.startswith("#"):
            level = min(4, len(block) - len(block.lstrip("#")))
            text = block.lstrip("# ")
            anchor = "s-" + re.sub(r"[^a-z0-9]+", "-", REF.sub("", text).lower().translate(UMLAUTS)).strip("-")[:50]
            blocks.append(f'<h{level} id="{anchor}">{inline(text)}</h{level}>')
        elif block.startswith("- "):
            rows = "".join(f"<li>{inline(' '.join(r.split()))}</li>" for r in re.split(r"\n(?=- )", block) for r in [r[2:]])
            blocks.append(f"<ul>{rows}</ul>")
        elif block:
            cls = ' class="lead"' if n == 0 else ""
            blocks.append(f"<p{cls}>{inline(' '.join(block.split()))}</p>")
    return "\n".join(blocks), order


def load_links(ba, slugs: set) -> list[dict]:
    path = ba.ROOT / "data/wiki/links.json"
    links = json.loads(path.read_text(encoding="utf-8"))["links"] if path.exists() else []
    return [x for x in links if {x["a"], x["b"]} <= slugs]


def timeline(ba, refs: list[str], cited: list[str], items: dict, root: str) -> str:
    """The council decisions on a subject in order of date, with the outcome of each."""
    rows = sorted((items[r] for r in refs if r in items), key=lambda it: (it["_dk"], it["_tk"]))
    if not rows or (len(rows) == 1 and set(refs) <= set(cited)):  # already among the sources
        return ""
    rows.reverse()  # newest at the top
    one = lambda it: (f'<li><span class="when">{ba.esc(it["meeting_date"])} <span class="top-no">TOP {ba.esc(it["top"])}</span>'  # noqa: E731
                      f'{ba.badge(it["_kind"])}</span><a class="what" href="{root}{ba.decision_path(it)}">{ba.heading(it, 120)}</a></li>')
    shown, older = rows[:SHOWN], rows[SHOWN:]
    more = (f'<details class="timeline-more"><summary>{ba.T("{n} earlier decisions").format(n=len(older))}</summary>'
            f'<ol class="timeline">{"".join(map(one, older))}</ol></details>') if older else ""
    return (f'<section id="timeline" aria-labelledby="tl-h"><h2 id="tl-h">{ba.T("Timeline of council decisions")}</h2>'
            f'<ol class="timeline">{"".join(map(one, shown))}</ol>{more}</section>')


SHOWN = 6  # decisions shown before the older ones are folded away


def ego(ba, slug: str, near: list[tuple[dict, dict]], cards: dict) -> str:
    """A small graph: the article in the middle, the connected articles around it."""
    W, H, R = 260, 250, 70
    name = lambda s, a: (cards.get(s, {}).get(f"short_{ba.i18n.LANG}") or a["title"])  # noqa: E731
    me = cards.get(slug, {}).get(f"short_{ba.i18n.LANG}") or ""
    parts = []
    for i, (_, o) in enumerate(near):
        ang = -math.pi / 2 + 2 * math.pi * i / len(near)
        x, y = W / 2 + R * math.cos(ang) * 1.3, H / 2 + R * math.sin(ang)
        label = textwrap.wrap(name(o["slug"], o), 15, break_long_words=False)[:2]
        half = max(map(len, label)) * 3.1 + 2  # about half the width of the label at 11 px
        tx = min(max(x, half), W - half)  # centred under or over its point, but never outside the picture
        dy = -10 - 13 * (len(label) - 1) if y < H / 2 - 5 else 19
        text = "".join(f'<tspan x="{tx:.0f}" dy="{dy if k == 0 else 13}">{ba.esc(t)}</tspan>' for k, t in enumerate(label))
        parts.append(f'<line x1="{W / 2}" y1="{H / 2}" x2="{x:.0f}" y2="{y:.0f}"/>'
                     f'<a href="{o["slug"]}.html"><circle cx="{x:.0f}" cy="{y:.0f}" r="7"/>'
                     f'<text x="{tx:.0f}" y="{y:.0f}" text-anchor="middle">{text}</text></a>')
    centre = "".join(f'<tspan x="{W / 2}" dy="{0 if k == 0 else 13}">{ba.esc(t)}</tspan>' for k, t in enumerate(textwrap.wrap(me, 16, break_long_words=False)[:2]))
    return (f'<svg class="ego" viewBox="0 0 {W} {H}" role="img" aria-label="{ba.T("Connected subjects")}">{"".join(parts)}'
            f'<circle class="me" cx="{W / 2}" cy="{H / 2}" r="11"/><text class="me" x="{W / 2}" y="{H / 2 + 28}" text-anchor="middle">{centre}</text></svg>')


COLOURS = ("#d62728", "#1f4fd6", "#8a2be2", "#c46a00", "#0a8f5b", "#c2187f", "#5b4636", "#008b9a")


def research(ba, slug: str, start: int = 0) -> tuple[str, list[str]]:
    """What the research agent (wiki_research.py) found outside the council archive: map and findings.
    Its sources continue the numbering of the article (start) and are returned for the one list of sources."""
    path = ba.ROOT / "data/wiki/research" / f"{slug}.json"
    if not path.exists():
        return "", []
    data, T, esc, lang = json.loads(path.read_text(encoding="utf-8")), ba.T, ba.esc, ba.i18n.LANG
    order: list[tuple] = []

    def label(doc: str, page: int | None) -> str:
        d = data["documents"][doc]
        return (d["title"] or d["url"].rsplit("/", 1)[-1]) + (f', {T("page {n}").format(n=page)}' if page and d["kind"] == "pdf" else "")

    def cite(doc: str, page: int | None) -> str:
        if (doc, page) not in order:
            order.append((doc, page))
        n = start + order.index((doc, page)) + 1
        return f'<a href="#q{n}" title="{esc(label(doc, page))}" aria-label="{T("Source {n}").format(n=n)}">{n}</a>'

    rows, shapes = [], []
    for n, f in enumerate(data["features"]):
        colour = COLOURS[n % len(COLOURS)]
        if f["kind"] == "corridor":
            exact = T("Corridor, not an exact route")
        elif f["kind"] == "points" and f["accuracy_m"] == 50:
            exact = T("Parcels named in the document, outlines from the official parcel map (Bavarian survey office, CC BY 4.0)")
        elif f["accuracy_m"] <= 5:
            exact = T("Exact coordinates from the plan documents")
        else:
            exact = T("Read off a printed map, accurate to about {n} m").format(n=math.ceil(f["accuracy_m"] / 10) * 10)
        rows.append(f'<li><label><input type="checkbox" checked data-feature="{esc(f["id"])}"><span class="swatch {f["kind"]}" style="--c:{colour}"></span>'
                    f'<strong>{esc(f["name"][lang])}</strong></label> <span class="route-status">{esc(f["status"][lang])}</span>'
                    f'<p>{esc(f["note"][lang])}<sup class="cite">{cite(f["doc"], f["page"])}</sup> <span class="meta">{exact}.</span></p></li>')
        shapes.append({"id": f["id"], "name": f["name"][lang], "kind": f["kind"], "colour": colour, "width": f["width_m"],
                       "labels": f["labels"] and [x[lang] if isinstance(x, dict) else x for x in f["labels"]], "points": [[y, x] for x, y in f["coordinates"]],
                       # small parcels would vanish on an overview, they get a dot as well
                       "areas": [a and {"ring": [[y, x] for x, y in a["ring"]], "dot": a["m2"] < 3000} for a in f.get("areas") or []]})
    drawn = (f'<div class="bamap tall" data-map="research" data-shapes="{esc(json.dumps(shapes, ensure_ascii=False))}">'
             f'<div class="bamap-note">{T("Map loads when visible (needs internet)")}</div></div>'
             f'<ul class="map-legend">{"".join(rows)}</ul>') if shapes else ""
    found = "".join(f'<li>{esc(f[lang])}<sup class="cite">{" ".join(cite(d, p) for d, p in dict.fromkeys((s["doc"], s["page"]) for s in f["sources"]))}</sup></li>'
                    for f in data["findings"])
    tables = ""
    for x in data.get("tables", []):
        marks = " ".join(cite(d, p) for d, p in dict.fromkeys((s["doc"], s["page"]) for s in x["sources"]))
        head = "".join(f'<th scope="col">{esc(c[lang])}</th>' for c in x["columns"])
        body = "".join("<tr>" + "".join(f"<td>{esc(c[lang])}</td>" for c in row) + "</tr>" for row in x["rows"])
        tables += (f'<h3>{esc(x["title"][lang])}<sup class="cite">{marks}</sup></h3><div class="table-scroll" tabindex="0">'
                   f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
    gaps = "".join(f"<li>{esc(g[lang])}</li>" for g in data["gaps"])
    cites = []
    for n, (doc, page) in enumerate(order, 1):
        d = data["documents"][doc]
        host = re.sub(r"^https?://(www\.)?|/.*", "", d["url"])
        at = f"#page={page}" if page and d["url"].lower().split("?")[0].endswith(".pdf") else ""
        name = d["title"] or d["url"].rsplit("/", 1)[-1]
        cites.append(f'<li id="q{start + n}">{esc(host)}: <a href="{esc(d["url"])}{at}" rel="noopener">{esc(name)}</a>'
                     + (f', {T("page {n}").format(n=page)}' if page and d["kind"] == "pdf" else "") + "</li>")
    day = ".".join(reversed(data["researched"].split("-")))
    return (f'<section class="wiki-research"><h2 id="research">{T("Beyond the council archive")}</h2>'
            f'<p class="meta">{T("Researched by a local language model in public sources on {date}. This part is not based on council documents.").format(date=day)}</p>'
            f'{drawn}{tables}<ul class="findings">{found}</ul>'
            + (f'<h3>{T("Not found")}</h3><ul>{gaps}</ul>' if gaps else "") + "</section>"), cites


BOX_W, GAP_X, GAP_Y = 168, 26, 30


def layout(nodes: list[str], links: list[dict], widths: dict, heights: dict) -> dict[str, tuple[float, float]]:
    """The best of several force layouts. Fixed seeds, so the same data always gives the same picture."""
    def flaws(pos):
        """Lines that run behind a box they do not belong to count most, then crossing lines."""
        behind = 0
        for x in links:
            (x1, y1), (x2, y2) = pos[x["a"]], pos[x["b"]]
            for s in nodes:
                if s not in (x["a"], x["b"]):
                    behind += any(abs(x1 + (x2 - x1) * k / 24 - pos[s][0]) < widths[s] / 2 + 4
                                  and abs(y1 + (y2 - y1) * k / 24 - pos[s][1]) < heights[s] / 2 + 4 for k in range(1, 24))
        side = lambda p, q, o: (q[0] - p[0]) * (o[1] - p[1]) > (q[1] - p[1]) * (o[0] - p[0])  # noqa: E731
        ends = [(pos[x["a"]], pos[x["b"]]) for x in links]
        crossing = sum(side(a, b, c) != side(a, b, d) and side(c, d, a) != side(c, d, b)
                       for i, (a, b) in enumerate(ends) for c, d in ends[i + 1:] if not {a, b} & {c, d})
        return 3 * behind + crossing

    tries = []
    for seed in range(24):
        order = list(nodes)
        random.Random(seed).shuffle(order)
        tries.append(force(order, links, widths, heights))
    return min(tries, key=flaws)


def force(nodes: list[str], links: list[dict], widths: dict, heights: dict) -> dict[str, tuple[float, float]]:
    n = len(nodes)
    pos = {s: [math.cos(2 * math.pi * i / n) * 420, math.sin(2 * math.pi * i / n) * 300] for i, s in enumerate(nodes)}
    pairs = [(a, b) for i, a in enumerate(nodes) for b in nodes[i + 1:]]
    steps = 300
    for step in range(steps):
        move = {s: [-pos[s][0] * .02, -pos[s][1] * .04] for s in nodes}
        for a, b in pairs:
            dx, dy = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
            d2 = max(dx * dx + dy * dy, 1)
            push = 42000 / d2
            for s, sign in ((a, 1), (b, -1)):
                move[s][0] += sign * dx / math.sqrt(d2) * push
                move[s][1] += sign * dy / math.sqrt(d2) * push
        for x in links:
            for s, o in ((x["a"], x["b"]), (x["b"], x["a"])):
                move[s][0] += (pos[o][0] - pos[s][0]) * .06
                move[s][1] += (pos[o][1] - pos[s][1]) * .06
        limit = 30 * (1 - step / steps) + 1
        for s in nodes:
            length = math.hypot(*move[s]) or 1
            for k in (0, 1):
                pos[s][k] += move[s][k] / length * min(length, limit)
    for _ in range(800):  # push overlapping boxes apart
        moved = False
        for a, b in pairs:
            dx, dy = pos[b][0] - pos[a][0], pos[b][1] - pos[a][1]
            ox, oy = (widths[a] + widths[b]) / 2 + GAP_X - abs(dx), (heights[a] + heights[b]) / 2 + GAP_Y - abs(dy)
            if ox > 0 and oy > 0:
                moved, k = True, 0 if ox < oy else 1
                shift = (min(ox, oy) / 2 + .5) * (1 if (dx, dy)[k] >= 0 else -1)
                pos[a][k] -= shift
                pos[b][k] += shift
        if not moved:
            break
    return {s: (p[0], p[1]) for s, p in pos.items()}


def graph_svg(ba, articles: list[dict], links: list[dict]) -> str:
    esc, short = ba.esc, "title_" + ba.i18n.LANG
    linked = {s for x in links for s in (x["a"], x["b"])}
    shown = [a for a in articles if a["slug"] in linked]
    lines = {a["slug"]: textwrap.wrap(a[short], 23, break_long_words=False) for a in shown}
    heights = {s: 16 + 16 * len(rows) for s, rows in lines.items()}
    widths = {s: max(BOX_W, 7.4 * max(map(len, rows)) + 14) for s, rows in lines.items()}
    pos = layout([a["slug"] for a in shown], links, widths, heights)
    left = min(x - widths[s] / 2 for s, (x, _) in pos.items()) - 12
    top = min(y - heights[s] / 2 for s, (_, y) in pos.items()) - 12
    width = max(x + widths[s] / 2 for s, (x, _) in pos.items()) + 12 - left
    height = max(y + heights[s] / 2 for s, (_, y) in pos.items()) + 12 - top
    edges = "".join(f'<line data-a="{x["a"]}" data-b="{x["b"]}" x1="{pos[x["a"]][0]:.0f}" y1="{pos[x["a"]][1]:.0f}" '
                    f'x2="{pos[x["b"]][0]:.0f}" y2="{pos[x["b"]][1]:.0f}"/>' for x in links)
    boxes = []
    for a in shown:
        s, (x, y) = a["slug"], pos[a["slug"]]
        first = y - (len(lines[s]) - 1) * 8 + 4.5
        text = "".join(f'<tspan x="{x:.0f}" y="{first + 16 * i:.0f}">{esc(row)}</tspan>' for i, row in enumerate(lines[s]))
        boxes.append(f'<a href="{s}.html" data-node="{s}" class="{a["type"]}" aria-label="{esc(a[short])}"><rect x="{x - widths[s] / 2:.0f}" '
                     f'y="{y - heights[s] / 2:.0f}" width="{widths[s]:.0f}" height="{heights[s]}" rx="8"/><text>{text}</text></a>')
    return (f'<svg class="wiki-graph" viewBox="{left:.0f} {top:.0f} {width:.0f} {height:.0f}" style="min-width:{width * .8:.0f}px" '
            f'role="group" aria-label="{ba.T("How the subjects are connected")}">{edges}{"".join(boxes)}</svg>')


def render(ba, articles: list[dict], items: list[dict], docs: list[dict]) -> None:
    T, esc, root = ba.T, ba.esc, "../"
    by_ref = {it["id"].split("#", 1)[1]: it for it in items}
    by_doc = {d["id"]: d for d in docs}
    by_slug = {a["slug"]: a for a in articles}
    links = load_links(ba, set(by_slug))

    def why(x: dict) -> str:
        """The reason for a connection with numbered links to its sources."""
        marks = []
        for ref in x["sources"]:
            href = re.search(r'href="([^"]+)"', source_link(ba, ref, by_ref, by_doc, root) or "")
            if href:
                marks.append(f'<a href="{href[1]}" aria-label="{T("Source {n}").format(n=len(marks) + 1)}">{len(marks) + 1}</a>')
        return f'{esc(x[ba.i18n.LANG])}<sup class="cite">{" ".join(marks)}</sup>'

    kinds = {"project": T("Project"), "topic": T("Topic")}
    cards_path = ba.ROOT / "data/wiki/cards.json"
    cards = json.loads(cards_path.read_text(encoding="utf-8")) if cards_path.exists() else {}
    for a in articles:
        html, order = render_body(ba, a["body"], lambda r: source_link(ba, r, by_ref, by_doc, root))
        cites = [f'<li id="q{n}">{source_link(ba, r, by_ref, by_doc, root)}</li>' for n, r in enumerate(order, 1)]
        extra, more = research(ba, a["slug"], len(order))
        cites += more  # one list: the research continues the numbering of the article
        near = [(x, by_slug[x["b"] if x["a"] == a["slug"] else x["a"]]) for x in links if a["slug"] in (x["a"], x["b"])]
        related = (f'<section class="wiki-connected" aria-labelledby="related"><h2 id="related">{T("Connected subjects")}</h2>{ego(ba, a["slug"], near, cards)}'
                   f'<ul class="wiki-related">'
                   + "".join(f'<li><a href="{o["slug"]}.html">{esc(cards.get(o["slug"], {}).get(f"short_{ba.i18n.LANG}") or o["title"])}</a>'
                             f'<details><summary>{T("Why connected")}</summary>{why(x)}</details></li>' for x, o in near)
                   + f'</ul><p class="meta"><a href="graph.html#{a["slug"]}">{T("Show in the graph")}</a></p></section>') if near else ""
        data = ba.ROOT / "data/wiki/research" / f"{a['slug']}.json"
        news = extra and json.loads(data.read_text(encoding="utf-8")).get("update")
        if news:
            html = (f'<p class="wiki-update"><strong>{T("New since the council documents")}:</strong> {esc(news[ba.i18n.LANG])} '
                    f'<a href="#research">{T("Details and sources")}</a></p>\n{html}')
        line = timeline(ba, a["items"], order, by_ref, root)
        short = cards.get(a["slug"], {}).get(f"short_{ba.i18n.LANG}")
        heading = (f'<h1>{esc(short)}</h1><p class="wiki-subtitle">{esc(a["title"])}</p>' if short and short != a["title"]
                   else f'<h1>{esc(a["title"])}</h1>')
        tl_inline = line.replace(' id="timeline"', "").replace(' aria-labelledby="tl-h"', "").replace(' id="tl-h"', "")  # second copy for one column
        page_html = f"""{html}
{extra}
{related}
<div class="wl-inline">{tl_inline}</div>"""
        toc = contents(ba, page_html + '<h2 id="sources">' + T("Sources") + "</h2>")
        body = f"""<div class="wiki-layout">
<article class="prose wiki">
<p class="eyebrow">{kinds[a["type"]]}</p>
{heading}
<div class="wl-toc-inline">{toc.replace(" open data-toc", " data-toc")}</div>
{page_html}
<section class="wiki-sources" aria-labelledby="sources"><h2 id="sources">{T("Sources")}</h2><ol>{"".join(cites)}</ol>
<p class="meta">{T("Written by a local language model from these sources and checked against them automatically. The linked originals are authoritative.")}</p></section>
</article>
<aside class="wl-left">{toc.replace("data-toc", "data-toc-side")}</aside>
<aside class="wl-right">{line}</aside>
</div>"""
        crumb = short or (a["title"][:60] + ("..." if len(a["title"]) > 60 else ""))
        ba.page(f"wiki/{a['slug']}.html", short or a["title"], body, active="wiki/index.html", desc=a["lead"][:200], maps='data-map="' in extra,
                crumbs=[("wiki/index.html", "Wiki"), (None, crumb)])

    ba.page("wiki/index.html", "Wiki", overview(ba, articles, by_ref, bool(links)), active="wiki/index.html", maps=True)

    if not links:
        return
    rows = "".join(f'<li data-a="{x["a"]}" data-b="{x["b"]}"><a href="{x["a"]}.html">{esc(by_slug[x["a"]]["title"])}</a> &harr; '
                   f'<a href="{x["b"]}.html">{esc(by_slug[x["b"]]["title"])}</a><br>{why(x)}</li>' for x in links)
    alone = [a for a in articles if not any(a["slug"] in (x["a"], x["b"]) for x in links)]
    others = (f'<h2>{T("Without a connection in the sources")}</h2><ul>'
              + "".join(f'<li><a href="{a["slug"]}.html">{esc(a["title"])}</a></li>' for a in alone) + "</ul>") if alone else ""
    ba.page("wiki/graph.html", T("Graph of the subjects"), f"""<p class="eyebrow">Wiki</p>
<h1>{T("How the subjects are connected")}</h1>
<p class="lead">{T("A line means that a source states the connection. Select a subject to see only its connections.")}</p>
<div data-wiki-graph><div class="wiki-graph-scroll">{graph_svg(ba, articles, links)}</div>
<p class="wiki-graph-key"><span class="project">{T("Project")}</span> <span class="topic">{T("Topic")}</span></p>
<p class="wiki-graph-picked" aria-live="polite" hidden><a class="btn primary" data-open>{T("Open article")}</a> <button type="button" class="btn" data-all>{T("Show all connections")}</button></p>
<h2>{T("Connections")}</h2><ul class="wiki-related">{rows}</ul></div>
{others}""", active="wiki/index.html", crumbs=[("wiki/index.html", "Wiki"), (None, T("Graph of the subjects"))])


# --- overview ---------------------------------------------------------------------------------
CATEGORIES = {  # key: English label, icon (24x24 stroke path)
    "housing": ("Housing", "M3 11l9-7 9 7M5 10v10h14V10M10 20v-6h4v6"),
    "business": ("Business", "M3 20V10l6 4v-4l6 4V5h6v15zM3 20h18"),
    "energy": ("Energy", "M13 2L4 14h7l-1 8 9-12h-7z"),
    "traffic": ("Traffic", "M4 16l2-6h12l2 6zM4 16v3M20 16v3M7 13h.01M17 13h.01M8 10l1-4h6l1 4"),
    "water_nature": ("Water & nature", "M12 3s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z"),
    "children": ("Children & school", "M12 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 22v-5a6 6 0 0 1 12 0v5"),
    "village": ("Village & buildings", "M12 2v4M10 4h4M8 22V10l4-4 4 4v12M4 22h16M11 22v-4h2v4"),
    "community": ("Municipality & services", "M3 9l9-5 9 5M5 9v10M9 9v10M15 9v10M19 9v10M3 21h18"),
    "safety_clubs": ("Fire brigade & clubs", "M12 22c4 0 7-3 7-7 0-4-3-6-4-10-2 2-3 4-3 6-1-1-2-2-2-4-3 3-5 5-5 8 0 4 3 7 7 7z"),
}
STATUS = {"planned": "Planned", "in_procedure": "In procedure", "under_construction": "Under construction",
          "done": "Done", "stopped": "Stopped", "ongoing": "Ongoing"}
TILES = "https://sgx.geodatenzentrum.de/wmts_basemapde/tile/1.0.0/de_basemapde_web_raster_farbe/default/GLOBAL_WEBMERCATOR/{z}/{y}/{x}.png"


def icon(path: str) -> str:
    return (f'<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>')


def mapcut(place: dict, folder: Path) -> str | None:
    """The map around a place as one image of 480 x 280 pixels, stitched from basemap.de tiles once and kept in data/wiki/images/maps."""
    name = f"map-{place['lat']:.5f}-{place['lon']:.5f}.jpg"
    if (folder / name).exists():
        return name
    try:
        import urllib.request
        from PIL import Image
    except ImportError:
        return None
    z, n = 15, 2 ** 15
    x = (place["lon"] + 180) / 360 * n * 256
    y = (1 - math.asinh(math.tan(math.radians(place["lat"]))) / math.pi) / 2 * n * 256
    left, top = int(x) - 240, int(y) - 140
    canvas = Image.new("RGB", (480, 280), "white")
    for tx in range(left // 256, (left + 480) // 256 + 1):
        for ty in range(top // 256, (top + 280) // 256 + 1):
            req = urllib.request.Request(TILES.format(z=z, x=tx, y=ty), headers={"User-Agent": "ratsinfo-archive-build/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    canvas.paste(Image.open(io.BytesIO(r.read())).convert("RGB"), (tx * 256 - left, ty * 256 - top))
            except OSError:
                return None
    folder.mkdir(parents=True, exist_ok=True)
    canvas.save(folder / name, quality=82)
    return name


def thumb(card: dict, photo: dict | None = None, src: str = "", label_text: str = "Symbolbild", mapfile: str | None = None) -> str:
    """The picture the model chose, else a small map around the place of the article, else the icon of its category."""
    cat = card.get("category") or "community"
    place = card.get("place")
    if photo:
        free = photo["licence"].lower().replace(" ", "") in ("cc0", "publicdomain", "pdm", "cc0-1.0")
        credit = "" if free else f'<span class="credit">{escape(photo["author"] or "Wikimedia Commons")}, {escape(photo["licence"])}</span>'
        label = f'<span class="symbol">{label_text}</span>' if photo["kind"] == "stock" else ""
        return f'<div class="wthumb photo cat-{cat}"><img src="{src}{photo["file"]}" alt="" loading="lazy">{label}{credit}</div>'
    if place and mapfile:  # one small image made at build time
        return (f'<div class="wthumb cat-{cat}"><img class="mapcut" src="{src}{mapfile}" alt="" loading="lazy">'
                f'<span class="pin">{icon(CATEGORIES.get(cat, CATEGORIES["community"])[1])}</span></div>')
    return f'<div class="wthumb noplace cat-{cat}">{icon(CATEGORIES.get(cat, CATEGORIES["community"])[1])}</div>'


def overview(ba, articles: list[dict], by_ref: dict, graph: bool) -> str:
    """Cards with a short title, state, category and place; the newest council activity first; filter, search and a map."""
    T, esc, lang = ba.T, ba.esc, ba.i18n.LANG
    path = ba.ROOT / "data/wiki/cards.json"
    cards = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    images = ba.ROOT / "data/wiki/images"
    shelf = {c["id"]: c for c in json.loads((images / "catalog.json").read_text(encoding="utf-8"))} if (images / "catalog.json").exists() else {}
    shown = {c["picture"]: shelf[c["picture"]] for c in cards.values() if c.get("picture") in shelf}
    (ba.ARCHIVE / "assets/wiki").mkdir(parents=True, exist_ok=True)
    for c in shown.values():  # only the pictures in use go onto the site
        target = ba.ARCHIVE / "assets/wiki" / c["file"]
        if not target.exists():
            source = images / "used" / c["file"]  # committed copies of the chosen pictures
            shutil.copy2(source if source.exists() else images / "files" / c["file"], target)
    src = ba.site("../") + "assets/wiki/"
    maps = {}  # the map sections of cards without a photo
    for slug, c in cards.items():
        if c.get("place") and c.get("picture") not in shelf:
            name = mapcut(c["place"], images / "maps")
            if name:
                if not (ba.ARCHIVE / "assets/wiki" / name).exists():
                    shutil.copy2(images / "maps" / name, ba.ARCHIVE / "assets/wiki" / name)
                maps[slug] = name

    def last(a: dict) -> str:
        days = [by_ref[r]["meeting_date"] for r in a["items"] if r in by_ref]
        return max(days, key=lambda d: d.split(".")[::-1]) if days else ""
    rows = []
    for a in articles:
        c = cards.get(a["slug"], {})
        rows.append((last(a), a, c))
    rows.sort(key=lambda r: r[0].split(".")[::-1], reverse=True)

    def one(day: str, a: dict, c: dict, big: bool = False) -> str:
        short = c.get(f"short_{lang}") or a["title"]
        cat, status = c.get("category") or "community", c.get("status")
        words = " ".join((short, a["title"], a["lead"], T(CATEGORIES.get(cat, ("",))[0]), c.get("place", {}) and c["place"].get("name") or ""))
        badge = f'<span class="wstatus st-{status}">{T(STATUS[status])}</span>' if status in STATUS else ""
        when = f'<span class="wwhen">{T("Last in council")}: {esc(day)}</span>' if day else ""
        lead = f'<p class="clamp-3">{esc(a["lead"])}</p>' if big else ""
        return (f'<a class="wcard{" big" if big else ""}" href="{a["slug"]}.html" data-cat="{cat}" data-slug="{a["slug"]}" '
                f'data-words="{esc(words)}" title="{esc(a["title"])}">{thumb(c, shown.get(c.get("picture")), src, T("Symbolic picture"), maps.get(a["slug"]))}<div class="wbody">'
                f'<span class="wcat cat-{cat}">{T(CATEGORIES.get(cat, ("",))[0])}</span><h3>{esc(short)}</h3>{lead}'
                f'<div class="wmeta">{badge}{when}</div></div></a>')
    newest = "".join(one(d, a, c, True) for d, a, c in rows[:4])
    used = [k for k in CATEGORIES if any((c.get("category") or "community") == k for _, _, c in rows)]
    chips = (f'<button type="button" class="wchip" aria-pressed="true" data-cat="">{T("All")} <span class="n">{len(rows)}</span></button>'
             + "".join(f'<button type="button" class="wchip cat-{k}" aria-pressed="false" data-cat="{k}">{icon(CATEGORIES[k][1])}{T(CATEGORIES[k][0])} '
                       f'<span class="n">{sum((c.get("category") or "community") == k for _, _, c in rows)}</span></button>' for k in used))
    pins = [{"lat": c["place"]["lat"], "lon": c["place"]["lon"], "slug": a["slug"], "cat": c.get("category") or "community",
             "title": c.get(f"short_{lang}") or a["title"], "status": T(STATUS[c["status"]]) if c.get("status") in STATUS else ""}
            for _, a, c in rows if c.get("place")]
    if shown:
        credits = "".join(f'<li><a href="{esc(c["page"])}"><img src="{src}{c["file"]}" alt="" loading="lazy"></a><div><strong>{esc(c["shows"])}</strong><br>'
                       f'{esc(c["author"] or "Wikimedia Commons")}, <a href="{esc(c["licence_url"] or c["page"])}">{esc(c["licence"])}</a>, '
                       f'<a href="{esc(c["page"])}">Wikimedia Commons</a></div></li>' for c in sorted(shown.values(), key=lambda c: c["shows"]))
        ba.page("wiki/credits.html", T("Picture credits"), f"""<p class="eyebrow">Wiki</p><h1>{T("Picture credits")}</h1>
<p class="lead">{T("The pictures on the wiki overview come from Wikimedia Commons. Photos of Aldersbach show the subject or its place; the other photos show the theme in general.")}</p>
<ul class="wcredits">{credits}</ul>""", active="wiki/index.html", crumbs=[("wiki/index.html", "Wiki"), (None, T("Picture credits"))])
    return f"""<div class="wiki-index" data-wiki-index>
<p class="eyebrow">Wiki</p>
<h1>{T("What is going on in Aldersbach")}</h1>
<p class="lead">{T("Each article explains one subject from its beginning to the latest known state, with a source for every claim.")}</p>
<section class="wnew-box" aria-labelledby="wnew-h"><h2 id="wnew-h">{T("Latest in the council")}</h2>
<div class="wnew">{newest}</div></section>
<h2 id="all">{T("All subjects")}</h2>
<div class="wtools">
<label class="wsearch"><span class="sr-only">{T("Search the wiki")}</span><input type="search" placeholder="{T("Search the wiki")}" data-wsearch></label>
<div class="wview" role="group" aria-label="{T("View")}"><button type="button" class="btn" aria-pressed="true" data-wview="list">{T("List")}</button><button type="button" class="btn" aria-pressed="false" data-wview="map">{T("Map")}</button></div>
</div>
<div class="wchips" role="group" aria-label="{T("Categories")}">{chips}</div>
<div class="bamap tall" data-map="wiki" data-pins="{esc(json.dumps(pins, ensure_ascii=False))}" hidden></div>
<div class="wgrid" data-wgrid>{"".join(one(d, a, c) for d, a, c in rows)}</div>
<p class="wnone" hidden>{T("No subject matches.")}</p>
<p class="meta">{T("Map sections: basemap.de / BKG. Short titles, states, categories and pictures are chosen by a local language model from the articles.")}
{f' <a href="credits.html">{T("Picture credits")}</a>' if shown else ""}
{f' <a href="graph.html">{T("Graph of the subjects")}</a>' if graph else ""}</p>
</div>"""


def latest_list(ba, articles: list[dict], items: list[dict], n: int) -> str:
    """The wiki subjects with the latest council activity, as list rows for the home page."""
    T, esc, lang = ba.T, ba.esc, ba.i18n.LANG
    by_ref = {it["id"].split("#", 1)[1]: it for it in items}
    path = ba.ROOT / "data/wiki/cards.json"
    cards = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def last(a: dict) -> str:
        days = [by_ref[r]["meeting_date"] for r in a["items"] if r in by_ref]
        return max(days, key=lambda d: d.split(".")[::-1]) if days else ""
    rows = sorted(((last(a), a) for a in articles), key=lambda r: r[0].split(".")[::-1], reverse=True)[:n]
    out = []
    for day, a in rows:
        c = cards.get(a["slug"], {})
        status = f'<span class="wstatus st-{c["status"]}">{T(STATUS[c["status"]])}</span> ' if c.get("status") in STATUS else ""
        out.append(f'<li><a class="thread-link" href="wiki/{a["slug"]}.html"><span class="subj">{esc(c.get(f"short_{lang}") or a["title"])}</span>'
                   f'<span class="meta">{status}{T("Last in council")}: {esc(day)}</span></a></li>')
    return "".join(out)
