---
name: okf-export
description: "Export an llm-wiki or markdown-frontmatter knowledge base as an Open Knowledge Format (OKF) v0.1 conformant bundle with interactive viz.html graph"
version: 1.0.0
author: Hermes Agent
platforms: [linux, macos]
metadata:
  hermes:
    tags: [wiki, knowledge-base, export, okf, visualization]
    category: productivity
    related_skills: [llm-wiki, home-lab-wiki]
---

# OKF Export

Produces **OKF v0.1 conformant bundles** from any Hermes llm-wiki or markdown-frontmatter knowledge base. The output is a portable, version-controllable directory of markdown files that any OKF-aware consumer can read.

The script lives at `~/.hermes/scripts/okf-export.py` and requires only Python stdlib + PyYAML.

## What OKF Is

The [Open Knowledge Format (OKF)](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
is a universal, vendor-neutral format for representing knowledge as plain
markdown files with YAML frontmatter. It is designed to be:

- **Human- and agent-readable** — no SDK or query language needed
- **Version-controllable** — bundles live in git, diffs work naturally
- **Portable** — a bundle is a directory; ship as tarball, host on any repo
- **Graph-shaped** — concepts link to each other, not just parent/child

## What This Skill Does

Reads a wiki directory (your canonical source), converts it to OKF format,
and optionally generates a self-contained interactive HTML graph viewer:

```
Source Wiki (llm-wiki format)          OKF Bundle               viz.html
┌──────────────┐                    ┌──────────────────┐    ┌────────────┐
│ entities/    │   okf-export.py    │ index.md         │    │ Force-     │
│ concepts/    │ ──────────────────→│ entities/*.md    │───→│ directed   │
│ comparisons/ │                    │ concepts/*.md    │    │ graph      │
│ index.md     │                    │ viz.html (opt)   │    │ Search     │
│ log.md       │                    └──────────────────┘    │ Filter     │
└──────────────┘                                            │ Backlinks  │
  ─ Canonical source                                        └────────────┘
  ─ You edit here (Obsidian, VS Code, etc)                    ─ Consumable
  ─ Has [[wikilinks]], extra frontmatter                      ─ Self-contained
                                                              ─ Share via HTTP
```

The source wiki stays as your canonical authoring environment (Obsidian,
wikilinks, editor-friendly). OKF bundles are **generated artifacts** you
produce on demand for consumption, sharing, or CI.

## Usage

### Basic Export

```bash
# Export home-lab wiki
python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab

# Export with custom name
python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab --name "Home Lab Wiki"

# Export bassforecast project wiki
python3 ~/.hermes/scripts/okf-export.py ~/bassforecast/wiki ~/bassforecast/wiki/okf-bundles/project
```

### Options

| Flag | Default | Description |
|------|---------|-------------|
| `--name NAME` | Source dir name | Display name shown in viz.html header |
| `--no-viz` | — | Skip viz.html generation (faster) |
| `--serve` | — | Start Python HTTP server after export |
| `--port N` | 8000 | Port for `--serve` |

### Serve

```bash
# Export + serve immediately
python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab --serve --port 8080
# → Browse at http://localhost:8080/
# → Open viz.html for the interactive graph
```

### From Hermes Chat

```bash
# One-shot from inside a session
terminal(command="python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab --name 'Home Lab'")
```

Or via cron for scheduled exports:

```bash
hermes cron create every week \
  python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab --no-viz
```

## Output Structure

An OKF bundle is a directory tree. Example:

```
okf-bundles/home-lab/
├── index.md              # Root index with okf_version: "0.1"
├── concepts/
│   ├── index.md          # Generated directory listing
│   ├── home-lab.md       # OKF concept: type, title, description, tags, timestamp
│   ├── llama-switcher.md
│   └── omada-sdn.md
├── entities/
│   ├── index.md
│   ├── c5ai02.md         # OKF entity: type, title, resource, tags, timestamp
│   └── hermes01.md
└── viz.html              # Self-contained interactive graph viewer
```

### What Gets Converted

| Source Format | OKF Output |
|---------------|------------|
| YAML frontmatter (any keys) | Clean OKF frontmatter with `type`, `title`, `description`, `resource`, `tags`, `timestamp` |
| `[[wikilinks]]` | Standard markdown bundle-relative links `[text](/path/to/file.md)` |
| Extra frontmatter keys | Preserved as extensions (OKF spec §4.1) |
| `index.md`, `log.md`, `SCHEMA.md` | Skipped (reserved filenames per OKF §3.1) |
| `raw/`, `_archive/`, `assets/` | Skipped (not concept documents) |

### OKF Conformance

Every generated bundle satisfies OKF v0.1 conformance criteria (§9):

1. ✅ Every non-reserved `.md` file contains parseable YAML frontmatter
2. ✅ Every frontmatter block contains a non-empty `type` field
3. ✅ Reserved filenames (`index.md`, `log.md`) do not appear as concepts
4. ✅ Root `index.md` declares `okf_version: "0.1"` (optional per §11)
5. ✅ Consumers can tolerate: missing optional fields, unknown types, unknown keys, broken links (all OKF-permitted)

## The Visualizer

The `viz.html` is a self-contained interactive HTML file — one file, no backend,
no install on the viewing side. Uses Cytoscape.js (force-directed graph) and
marked.js (in-browser markdown rendering), both loaded from CDN.

**Features:**
- Force-directed graph of every concept, colored by type
- Detail panel: frontmatter (type, description, resource link, tags) + rendered body
- Internal markdown links rewired to navigate within the viewer
- "Cited by" backlinks from the reverse link graph
- Search box (matches title, concept id, and tags)
- Type filter and switchable graph layouts (cose / concentric / breadth-first / circle / grid)
- Click a node to read its full content

## Integration with Other Sources

The exporter is designed to work with any directory of markdown-frontmatter
files. You can extend it by:

1. **Writing custom source scrapers** that produce OKF-conformant markdown
   (see the `export_bundle()` function interface in the script)
2. **Using the viz generator standalone** — call `generate_viz_html()`
   with graph data from any source
3. **Combining multiple bundles** — OKF bundles are just directories;
   merge them by copying files

## Pitfalls

- **Requires PyYAML.** Install with `pip install pyyaml` if missing.
- **Large wikis (500+ pages)** — the viz HTML embeds all content as a JSON
  blob. For very large bundles, skip viz generation (`--no-viz`) or the
  HTML file may be large.
- **Non-standard type values** are handled gracefully but may show in
  the default color palette. Add custom colors to `TYPE_PALETTE` at the
  top of the script for better visualization.
- **The source wiki is NOT modified.** Export is a one-way, read-only
  operation from the canonical wiki. Changes flow source→bundle, never
  bundle→source.
- **Broken wikilinks** in the source are preserved as broken markdown
  links in the bundle. OKF spec §5.3 requires consumers to tolerate this.
- **CJK or Unicode filenames** — ensure your filesystem handles them.