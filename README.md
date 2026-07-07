# OKF Export

> **Hermes-native OKF v0.1 bundle producer** — exports any llm-wiki or markdown-frontmatter knowledge base as a portable, spec-conformant Open Knowledge Format bundle with interactive graph visualization.

---

## Overview

This tool converts a directory of markdown files with YAML frontmatter (e.g. a [Karpathy-style LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)) into an **OKF v0.1 conformant bundle** — a portable, version-controllable knowledge representation that any OKF-aware tool can consume.

The **source wiki remains your canonical authoring environment** (Obsidian, VS Code, any editor). OKF bundles are generated artifacts produced on demand for sharing, serving, or CI.

### What OKF Is

The [Open Knowledge Format (OKF)](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md) is a universal, vendor-neutral format for representing knowledge as plain markdown files with YAML frontmatter. It is:

- **Human- and agent-readable** — no SDK or query language needed
- **Version-controllable** — bundles live in git; pull requests, diffs, and blame work naturally
- **Portable** — a bundle is a directory; ship as tarball, host in any repo, or sync to any filesystem
- **Graph-shaped** — concepts link to each other via standard markdown links, not just parent/child hierarchy
- **Minimally opinionated** — only `type` is required; everything else is optional and extensible

---

## Features

- **Wiki → OKF conversion** — reads any directory of markdown + frontmatter files, produces spec-conformant output
- **`[[wikilinks]]` → markdown links** — converts Obsidian-style wikilinks to bundle-relative markdown links per OKF §5.1
- **Progressive disclosure** — auto-generates `index.md` files at every directory level
- **Interactive graph viewer** — produces a self-contained `viz.html` with force-directed graph, search, filter, and backlinks (Cytoscape.js + marked.js)
- **Fast, zero deps** — pure Python 3, only requires PyYAML
- **Cron-ready** — schedule weekly exports, serve the bundle directory

---

## Quick Start

```bash
# Install dependency
pip install pyyaml

# Export a wiki as an OKF bundle
python3 okf-export.py ~/wiki ./bundles/home-lab --name "Home Lab Wiki"

# Open the interactive graph
open ./bundles/home-lab/viz.html
```

---

## Usage

```
usage: okf-export.py [-h] [--name NAME] [--no-viz] [--serve] [--port PORT]
                     source dest

Export any llm-wiki or markdown-frontmatter knowledge base as an
OKF v0.1 conformant bundle with interactive viz.html graph.

positional arguments:
  source         Source wiki directory
  dest           Output bundle directory

options:
  --name NAME    Bundle display name (default: source dir name)
  --no-viz       Skip viz.html generation
  --serve        Serve bundle directory via Python HTTP server after export
  --port PORT    Port for --serve (default: 8000)
```

### Examples

```bash
# Basic export
python3 okf-export.py ~/wiki ./bundles/home-lab

# With custom display name
python3 okf-export.py ~/wiki ./bundles/home-lab --name "Home Lab"

# Skip graph generation (faster for large wikis)
python3 okf-export.py ~/wiki ./bundles/home-lab --no-viz

# Export and serve immediately
python3 okf-export.py ~/wiki ./bundles/home-lab --serve --port 8080
```

---

## Output Structure

An OKF bundle is a directory tree of markdown files. Example:

```
bundles/home-lab/
├── index.md                # Root index with okf_version: "0.1"
├── concepts/
│   ├── index.md            # Auto-generated directory listing
│   ├── llama-switcher.md   # OKF concept: type, title, tags, timestamp
│   └── omada-sdn.md
├── entities/
│   ├── index.md
│   ├── c5ai02.md           # OKF entity: type, title, resource, tags, timestamp
│   └── hermes01.md
└── viz.html                # Self-contained interactive graph viewer
```

### OKF Conformance (§9)

1. ✅ Every non-reserved `.md` file contains parseable YAML frontmatter
2. ✅ Every frontmatter block contains a non-empty `type` field
3. ✅ Reserved filenames (`index.md`, `log.md`) are excluded from concepts
4. ✅ Root `index.md` declares `okf_version: "0.1"` (§11)
5. ✅ Consumers can tolerate: missing optional fields, unknown types, unknown keys, broken links

### What Gets Converted

| Source Format | OKF Output |
|---|---|
| `type: entity` + any YAML keys | Preserved; `type` required, extra keys kept as extensions (§4.1) |
| `[[concept-name]]` | `[Concept Name](/concepts/concept-name.md)` — bundle-relative (§5.1) |
| `[[page|Display Text]]` | `[Display Text](/page.md)` — pipe syntax supported |
| `resource:` field | Kept as-is (OKF recommended, priority 3) |
| `updated:` date | Mapped to `timestamp:` per OKF convention |
| `raw/`, `_archive/`, `assets/` directories | Skipped automatically |
| `index.md`, `log.md`, `SCHEMA.md` | Excluded (reserved filenames per §3.1) |

---

## The Visualizer

The generated `viz.html` is a **self-contained interactive HTML file** — one file, no backend, no server-side install. Open it in any modern browser or host it on any static file server.

![OKF Visualizer concept](docs/viz-screenshot.png)

### What It Shows

- **Force-directed graph** of every concept, colored by type
- **Detail panel** — frontmatter (type, description, resource link, tags) and rendered markdown body
- **Internal links** rewired to navigate within the viewer
- **"Cited by" backlinks** — computed from the reverse link graph
- **Search** — matches title, concept ID, and tags
- **Type filter** — show/hide by concept type
- **Switchable layouts** — cose (force-directed), concentric, breadth-first, circle, grid

### How It's Built

The HTML embeds the bundle as a JSON blob and uses [Cytoscape.js](https://js.cytoscape.org/) for the graph and [marked](https://marked.js.org/) for in-browser markdown rendering, both loaded from CDN. No data leaves the page.

---

## Integration

### As a Hermes Skill

This project doubles as a Hermes Agent skill. Copy `SKILL.md` to `~/.hermes/skills/okf-export/` and `okf-export.py` to `~/.hermes/scripts/`:

```bash
cp okf-export.py ~/.hermes/scripts/
cp -r skills/okf-export/ ~/.hermes/skills/
```

Then use it from any Hermes session:

```
/skill okf-export
```

### Via Cron

```bash
# Weekly export
0 9 * * 1 cd /path/to/okf-export && python3 okf-export.py ~/wiki ./bundles/home-lab --no-viz
```

### As a Library

```python
from okf_export import scan_wiki, export_bundle, build_graph, generate_viz_html
from pathlib import Path

concepts = scan_wiki(Path("~/wiki").expanduser())
stats = export_bundle(concepts, bundle_root=Path("./bundles/my-bundle"))
graph = build_graph(concepts)
bytes_w = generate_viz_html(graph, "My Bundle", Path("./bundles/my-bundle/viz.html"))
```

---

## Related

- [OKF Specification (v0.1)](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md) — the format this tool produces
- [Google Cloud Knowledge Catalog](https://github.com/GoogleCloudPlatform/knowledge-catalog) — upstream repo with reference agent and visualizer
- [Karpathy's LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) — the wiki pattern this tool was designed for
- [Hermes Agent](https://github.com/NousResearch/hermes-agent) — the AI agent framework this tool integrates with

---

## License

MIT