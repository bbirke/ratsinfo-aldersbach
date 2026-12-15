# Ratsinfo-Archiv Aldersbach

An independent citizen archive of the decisions of the Gemeinderat Aldersbach
(Landkreis Passau), reconstructed from the municipal newsletter "Aldersbacher
Klosterkurier" and documents from aldersbach.de. German source text verbatim,
English summaries, every item linked to the printed PDF page.

The published site is the static folder [`archive/`](archive/): **German is the
default**, the complete English version is generated next to it under
[`archive/en/`](archive/en/) and linked from the DE/EN switch in the header.
The site has no server-side parts and also works when opened from disk
(`archive/index.html`, `archive/en/index.html`).

## Layout

| Path | What |
|---|---|
| `archive/` | Generated static site, German (published to GitHub Pages). Do not hand-edit, except `archive/vendor/` |
| `archive/en/` | Generated English tree, same pages and shared assets/data |
| `tools/build_archive.py` | Builds `archive/` from `data/` |
| `tools/i18n.py` | English UI strings → German translations used by the build |
| `tools/site/` | Hand-edited stylesheet, scripts and coat of arms, copied to `archive/assets/` |
| `tools/*.py` | Collection, extraction, verification and geocoding pipeline |
| `data/` | Extracted items (`items.jsonl`), document list, geocoding cache |
| `CONCEPT.md` | Information architecture and design concept |

`sources/` (raw PDFs and pages, about 380 MB) is not in the repository. The
build copies every PDF the site links to into `archive/files/`.

## Languages

Every page exists twice: German at `/`, English at `/en/`. The header switch is a
plain link to the same page in the other language, so both versions work without
JavaScript, can be bookmarked and print correctly.

German pages lead with the **verbatim German source text** of each agenda item
and keep the English summary in a collapsible block; English pages lead with the
English summary and keep the German source text verbatim in a collapsible block.
The UI strings live in English in `build_archive.py`, wrapped in `T("...")`; the
German translations are in `tools/i18n.py`. A string without a translation falls
back to English and is reported at the end of the build.

## Rebuild and publish

```bash
python tools/build_archive.py
```

Use `--no-pdfs` to regenerate the pages without re-copying PDFs. Commit the
changed `archive/` and push to `main`; the workflow in
`.github/workflows/pages.yml` deploys it to GitHub Pages.

Preview locally:

```bash
python -m http.server 8777 --directory archive
```

## Credits

* Item extraction: the English subjects and decisions, topic tags, facts and
  quotes were produced by GLM-5.3-Flash (run locally) from the German source
  text, then checked literally against that text by `tools/verify.py`.
* Coat of arms: Wikimedia Commons, "DEU Aldersbach COA.svg" (public domain).
* Maps: Leaflet, basemap.de / OpenStreetMap contributors, BayernAtlas (ALKIS).
