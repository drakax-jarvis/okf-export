#!/usr/bin/env python3
"""
OKF Export — Hermes-native OKF bundle producer.

Converts any Hermes llm-wiki or markdown-frontmatter knowledge base into
an Open Knowledge Format v0.1 conformant bundle, with optional interactive
viz.html graph.

Usage:
  python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab
  python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab --no-viz
  python3 ~/.hermes/scripts/okf-export.py ~/bassforecast/wiki ~/bassforecast/wiki/okf-bundles/project
  python3 ~/.hermes/scripts/okf-export.py ~/wiki ~/wiki/okf-bundles/home-lab --name "Home Lab OKF" --serve
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ── Configuration ──────────────────────────────────────────────────────────

# Nodes that should NOT be treated as concept documents
RESERVED_NAMES: set[str] = {"index.md", "log.md", "SCHEMA.md", "README.md",
                            "changes.html", "LICENSE.md", "CHANGELOG.md",
                            "CONTRIBUTING.md", "CODE_OF_CONDUCT.md"}

# Directories to skip entirely
SKIP_DIRS: set[str] = {"_archive", "raw", "raw/assets", "raw/articles",
                       "raw/papers", "raw/transcripts", "assets", "static",
                       "templates", "node_modules", ".git", "__pycache__",
                       ".hermes"}

# Directories whose contents should be treated as concept documents even
# though the parent is a skip dir (e.g., archived concepts are still OKF)
ALWAYS_INCLUDE_DIRS: set[str] = {"_archive/entities", "_archive/concepts"}

# Default OKF version
OKF_VERSION = "0.1"

# Color palette for node types
TYPE_PALETTE: dict[str, str] = {
    "entity": "#8b5cf6",
    "concept": "#3b82f6",
    "comparison": "#f59e0b",
    "query": "#10b981",
    "summary": "#06b6d4",
    "raw-source": "#64748b",
    "schema": "#94a3b8",
    "playbook": "#ef4444",
    "reference": "#10b981",
}
DEFAULT_NODE_COLOR = "#94a3b8"


# ── Data Model ─────────────────────────────────────────────────────────────

@dataclass
class Concept:
    """A single OKF concept document."""
    id: str                    # bundle-relative path without .md, e.g. "entities/c5ai02"
    filepath: Path             # original source file path
    frontmatter: dict[str, Any]
    body: str
    links_to: list[str] = field(default_factory=list)

    @property
    def concept_type(self) -> str:
        return str(self.frontmatter.get("type", "Unknown"))

    @property
    def title(self) -> str:
        return str(self.frontmatter.get("title", self.id.split("/")[-1]))

    @property
    def description(self) -> str:
        return str(self.frontmatter.get("description", ""))

    @property
    def resource(self) -> str:
        return str(self.frontmatter.get("resource", ""))

    @property
    def tags(self) -> list[str]:
        raw = self.frontmatter.get("tags", [])
        if isinstance(raw, list):
            return [str(t) for t in raw]
        if isinstance(raw, str):
            return [raw]
        return []

    @property
    def timestamp(self) -> str:
        return str(self.frontmatter.get("updated", self.frontmatter.get("timestamp", "")))

    def to_node_dict(self) -> dict[str, Any]:
        color = TYPE_PALETTE.get(self.concept_type, DEFAULT_NODE_COLOR)
        size = 30 + min(60, len(self.body) // 200)
        return {
            "data": {
                "id": self.id,
                "label": self.title,
                "type": self.concept_type,
                "description": self.description,
                "resource": self.resource,
                "tags": self.tags,
                "color": color,
                "size": size,
            }
        }


# ── Frontmatter Parsing ────────────────────────────────────────────────────

_FM_DELIM = "---"
_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
_MDLINK_RE = re.compile(r"\]\(([^)\s]+\.md)(?:#[A-Za-z0-9_\-]*)?\)")


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter from markdown text. Returns (frontmatter, body)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FM_DELIM:
        return {}, text

    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == _FM_DELIM:
            end_idx = i
            break
    if end_idx is None:
        return {}, text

    fm_text = "\n".join(lines[1:end_idx])
    try:
        import yaml
        fm = yaml.safe_load(fm_text) or {}
    except Exception:
        fm = {}
    if not isinstance(fm, dict):
        fm = {}

    body = "\n".join(lines[end_idx + 1:])
    if body.startswith("\n"):
        body = body[1:]
    return fm, body


# ── Link Extraction ────────────────────────────────────────────────────────

def extract_wikilinks(body: str, doc_dir: Path, bundle_root: Path) -> list[str]:
    """Extract [[wikilinks]] from an Obsidian-style body and resolve to bundle-relative IDs."""
    out: list[str] = []
    seen: set[str] = set()

    for m in _WIKILINK_RE.finditer(body):
        target = m.group(1).strip()
        if "/" in target:
            # Absolute-looking wikilink: [[entities/c5ai02]]
            # Strip .md if present
            target = target.replace(".md", "")
            out.append(target)
            continue

        # Relative wikilink: try to find by name in the bundle
        # We'll handle this during the second pass after all concepts are known
        # For now, just record the raw name
        out.append(target)

    # Also extract standard markdown links to .md files
    for m in _MDLINK_RE.finditer(body):
        target = m.group(1)
        if "://" in target:
            continue
        try:
            resolved = (doc_dir / target).resolve().relative_to(bundle_root.resolve())
        except (ValueError, OSError):
            continue
        rel = resolved.as_posix()
        if rel.endswith(".md"):
            rel = rel[:-3]
        if rel and rel not in seen:
            seen.add(rel)
            out.append(rel)

    return out


def resolve_wikilinks(links: list[str], name_to_id: dict[str, str]) -> list[str]:
    """Resolve short wikilink names to concept IDs."""
    result = []
    for link in links:
        if "/" in link:
            # Already looks like a concept ID
            result.append(link)
        elif link in name_to_id:
            result.append(name_to_id[link])
        # else: broken link, skip
    return result


# ── OKF Body Generation ────────────────────────────────────────────────────

def convert_wikilinks_to_mdlinks(body: str, name_to_id: dict[str, str],
                                  concept_ids: set[str]) -> str:
    """Convert [[wikilinks]] to OKF bundle-relative markdown links."""

    def _replace_wikilink(m: re.Match) -> str:
        target = m.group(1).strip()
        display = m.group(2)
        if display is not None:
            display = display.strip()
        else:
            display = target

        # If it has a slash, treat as concept ID directly
        if "/" in target:
            tid = target.replace(".md", "")
            if tid in concept_ids:
                return f"[{display}](/{tid}.md)"
            return f"[{display}](/{tid}.md)"  # OKF tolerates broken links

        # Resolve by name
        if target in name_to_id:
            cid = name_to_id[target]
            return f"[{display}](/{cid}.md)"

        # Try filename-based lookup
        for cid in concept_ids:
            if cid.endswith("/" + target) or cid == target:
                return f"[{display}](/{cid}.md)"

        # Unknown — leave as plain text (OKF spec §5.3 tolerates broken links)
        return f"[{display}](/{target}.md)"

    return _WIKILINK_RE.sub(_replace_wikilink, body)


# ── Bundle Scanner ─────────────────────────────────────────────────────────

def _should_skip(path: Path) -> bool:
    """Check if a directory should be skipped."""
    rel = path.relative_to(path.anchor) if path.is_absolute() else path
    parts = set(path.parts)
    for skip in SKIP_DIRS:
        skip_parts = set(skip.split("/"))
        if skip_parts.issubset(parts):
            # Check if it's an ALWAYS_INCLUDE_DIR
            for inc in ALWAYS_INCLUDE_DIRS:
                inc_parts = set(inc.split("/"))
                if inc_parts.issubset(parts):
                    return False
            return True
    return False


def scan_wiki(wiki_root: Path) -> list[Concept]:
    """Scan a wiki directory and return all concepts found."""
    concepts: list[Concept] = []
    for md_path in sorted(wiki_root.rglob("*.md")):
        # Skip reserved names
        if md_path.name in RESERVED_NAMES:
            continue

        # Skip certain directories
        if _should_skip(md_path.parent):
            continue

        rel = md_path.relative_to(wiki_root).with_suffix("")
        concept_id = "/".join(rel.parts)

        text = md_path.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(text)

        concept = Concept(
            id=concept_id,
            filepath=md_path,
            frontmatter=fm,
            body=body,
        )
        concepts.append(concept)

    return concepts


def build_name_index(concepts: list[Concept]) -> dict[str, str]:
    """Build a mapping from page title/name to concept ID for wikilink resolution."""
    idx: dict[str, str] = {}
    for c in concepts:
        # Index by title
        if c.title:
            idx[c.title] = c.id
        # Index by filename (last part of concept ID)
        name = c.id.split("/")[-1]
        if name not in idx:
            idx[name] = c.id
        # Index by lowercased version for fuzzy matching
        name_lower = name.lower().replace("-", " ").replace("_", " ")
        if name_lower not in idx:
            idx[name_lower] = c.id
    return idx


# ── OKF Export ─────────────────────────────────────────────────────────────

def export_bundle(concepts: list[Concept], src_root: Path, bundle_root: Path,
                  bundle_name: str | None = None) -> dict[str, int]:
    """Write OKF bundle to bundle_root from scanned concepts."""
    name_to_id = build_name_index(concepts)
    concept_ids = {c.id for c in concepts}

    # Create output directory
    bundle_root.mkdir(parents=True, exist_ok=True)

    # Write root index.md with okf_version
    version = OKF_VERSION
    if bundle_name:
        index_fm = f"---\nokf_version: \"{version}\"\ntitle: {bundle_name}\n---\n\n"
    else:
        index_fm = f"---\nokf_version: \"{version}\"\n---\n\n"

    # Build directory structure
    dirs: dict[str, list[Concept]] = {}  # dirname -> [concepts in that dir]
    for c in concepts:
        parts = c.id.split("/")
        if len(parts) > 1:
            d = "/".join(parts[:-1])
            dirs.setdefault(d, []).append(c)
        else:
            dirs.setdefault("", []).append(c)

    # Write concept documents
    written = 0
    for c in concepts:
        out_path = bundle_root / f"{c.id}.md"
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # Convert wikilinks to OKF bundle-relative links
        body = convert_wikilinks_to_mdlinks(c.body, name_to_id, concept_ids)

        # Build OKF-conformant frontmatter
        fm = {
            "type": c.concept_type,
            "title": c.title,
        }
        if c.description:
            fm["description"] = c.description
        if c.resource:
            fm["resource"] = c.resource
        if c.tags:
            fm["tags"] = c.tags
        if c.timestamp:
            fm["timestamp"] = c.timestamp

        # Add any extra frontmatter keys not already covered
        for k, v in c.frontmatter.items():
            if k not in ("type", "title", "description", "resource", "tags",
                         "updated", "timestamp", "created", "confidence",
                         "contested", "contradictions", "sources", "okf_version"):
                fm[k] = v

        # Serialize
        import yaml
        fm_text = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).rstrip()
        body_text = body if body.endswith("\n") else body + "\n"
        content = f"---\n{fm_text}\n---\n\n{body_text}"

        out_path.write_text(content, encoding="utf-8")
        written += 1

    # Generate index.md files for each subdirectory
    for dirname, dir_concepts in dirs.items():
        if not dirname:
            continue

        idx_path = bundle_root / dirname / "index.md"
        idx_path.parent.mkdir(parents=True, exist_ok=True)

        section_name = dirname.split("/")[-1].replace("-", " ").title()
        lines = [f"# {section_name}\n"]

        for c in sorted(dir_concepts, key=lambda x: x.title.lower()):
            desc = f" - {c.description}" if c.description else ""
            lines.append(f"* [{c.title}]({c.id.split('/')[-1]}.md){desc}")

        idx_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Write root index
    root_lines = []
    # Group by top-level directory
    top_dirs: dict[str, list[Concept]] = {}
    for c in concepts:
        parts = c.id.split("/")
        top = parts[0] if len(parts) > 1 else ""
        top_dirs.setdefault(top, []).append(c)

    for top in sorted(top_dirs.keys()):
        if not top:
            continue
        section = top.replace("-", " ").title()
        root_lines.append(f"# {section}\n")
        for c in sorted(top_dirs[top], key=lambda x: x.title.lower()):
            desc = f" - {c.description}" if c.description else ""
            rel_link = f"{c.id}.md" if "/" not in c.id else f"{top}/{c.id.split('/', 1)[1]}.md"
            root_lines.append(f"* [{c.title}]({rel_link}){desc}")
        root_lines.append("")

    root_index = index_fm + "\n" + "\n".join(root_lines)
    (bundle_root / "index.md").write_text(root_index, encoding="utf-8")

    return {
        "concepts_written": written,
        "directories": len(dirs),
    }


# ── Graph Building ─────────────────────────────────────────────────────────

def build_graph(concepts: list[Concept]) -> dict[str, Any]:
    """Build the Cytoscape.js graph data structure."""
    name_to_id = build_name_index(concepts)
    concept_ids = {c.id for c in concepts}

    # Resolve links
    for c in concepts:
        links = extract_wikilinks(c.body, c.filepath.parent, c.filepath.parent.parent
                                  if c.filepath.parent.name != c.id.split("/")[0]
                                  else c.filepath.parent)
        resolved = resolve_wikilinks(links, name_to_id)
        c.links_to = [l for l in resolved if l in concept_ids and l != c.id]

    nodes = [c.to_node_dict() for c in concepts]

    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str]] = set()
    for c in concepts:
        for target in c.links_to:
            key = (c.id, target)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            edges.append({
                "data": {
                    "id": f"{c.id}__{target}",
                    "source": c.id,
                    "target": target,
                }
            })

    bodies = {c.id: c.body for c in concepts}
    types = sorted({c.concept_type for c in concepts})

    return {
        "nodes": nodes,
        "edges": edges,
        "bodies": bodies,
        "types": types,
        "palette": TYPE_PALETTE,
    }


# ── Viz HTML Generation ────────────────────────────────────────────────────

def generate_viz_html(graph: dict[str, Any], bundle_name: str,
                       out_path: Path) -> int:
    """Generate a self-contained viz.html from the graph data."""
    # CSS
    css = """* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
  font-size: 14px;
  color: #0f172a;
  background: #f8fafc;
  display: flex;
  flex-direction: column;
  height: 100vh;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  background: #fff;
  border-bottom: 1px solid #e2e8f0;
  flex-shrink: 0;
}
.title strong { font-size: 16px; margin-right: 8px; }
.muted { color: #64748b; font-size: 12px; }
.controls { display: flex; gap: 8px; flex-wrap: wrap; }
.controls input, .controls select, .controls button {
  font-size: 13px;
  padding: 5px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  background: #fff;
}
.controls input { width: 200px; }
.controls button { cursor: pointer; background: #f1f5f9; }
.controls button:hover { background: #e2e8f0; }
main {
  display: flex;
  flex: 1;
  min-height: 0;
}
#graph {
  flex: 1 1 60%;
  background: #fff;
  border-right: 1px solid #e2e8f0;
  min-width: 0;
  position: relative;
}
#detail {
  flex: 0 0 40%;
  overflow-y: auto;
  padding: 18px 22px;
  background: #fff;
}
#detail-empty {
  text-align: center;
  margin-top: 40px;
}
.detail-header { margin-bottom: 12px; }
.detail-header h1 {
  font-size: 18px;
  margin: 4px 0 2px;
  font-weight: 600;
}
.type-chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 11px;
  font-weight: 600;
  color: #fff;
  background: #94a3b8;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
dl.frontmatter {
  display: grid;
  grid-template-columns: 90px 1fr;
  row-gap: 4px;
  column-gap: 12px;
  margin: 8px 0 12px;
  font-size: 13px;
}
dl.frontmatter dt { color: #64748b; font-weight: 500; }
dl.frontmatter dd { margin: 0; }
dl.frontmatter a { color: #2563eb; word-break: break-all; }
.tag {
  display: inline-block;
  padding: 1px 6px;
  margin: 0 4px 2px 0;
  border-radius: 4px;
  background: #f1f5f9;
  color: #475569;
  font-size: 11px;
}
hr { border: none; border-top: 1px solid #e2e8f0; margin: 14px 0; }
#detail-body { font-size: 13px; line-height: 1.55; }
#detail-body h1 { font-size: 16px; margin: 18px 0 6px; padding-bottom: 4px; border-bottom: 1px solid #e2e8f0; }
#detail-body h2 { font-size: 14px; margin: 14px 0 4px; }
#detail-body h3 { font-size: 13px; margin: 12px 0 4px; }
#detail-body p { margin: 6px 0; }
#detail-body code { background: #f1f5f9; padding: 1px 4px; border-radius: 3px; font-size: 12px; font-family: ui-monospace, "SF Mono", Consolas, monospace; }
#detail-body pre { background: #0f172a; color: #e2e8f0; padding: 10px 12px; border-radius: 6px; overflow-x: auto; font-size: 12px; }
#detail-body pre code { background: transparent; color: inherit; padding: 0; }
#detail-body ul, #detail-body ol { padding-left: 22px; margin: 6px 0; }
#detail-body li { margin: 2px 0; }
#detail-body table { border-collapse: collapse; margin: 8px 0; }
#detail-body th, #detail-body td { border: 1px solid #e2e8f0; padding: 4px 8px; font-size: 12px; }
#detail-body a.internal { color: #2563eb; cursor: pointer; }
#detail-body a.external { color: #2563eb; }
#detail-backlinks { margin-top: 18px; }
#detail-backlinks h2 { font-size: 13px; color: #64748b; margin-bottom: 6px; }
#detail-backlinks ul { padding-left: 18px; }
#detail-backlinks a { color: #2563eb; cursor: pointer; }
"""

    # JS
    js = """(function () {
  const bundle = window.BUNDLE;
  const bundleName = window.BUNDLE_NAME;
  document.title = bundleName + " \\u2014 OKF Viewer";
  document.getElementById("bundle-name").textContent = bundleName;

  const typeSelect = document.getElementById("filter-type");
  for (const t of bundle.types) {
    const opt = document.createElement("option");
    opt.value = t; opt.textContent = t;
    typeSelect.appendChild(opt);
  }

  const backlinks = {};
  for (const edge of bundle.edges) {
    const { source, target } = edge.data;
    (backlinks[target] ||= []).push(source);
  }

  const nodeIndex = {};
  for (const n of bundle.nodes) nodeIndex[n.data.id] = n.data;

  const cy = cytoscape({
    container: document.getElementById("graph"),
    elements: [...bundle.nodes, ...bundle.edges],
    style: [
      { selector: "node", style: { "background-color": "data(color)", "label": "data(label)", "color": "#0f172a", "font-size": 11, "text-valign": "bottom", "text-margin-y": 4, "text-wrap": "wrap", "text-max-width": 120, "width": "data(size)", "height": "data(size)", "border-width": 1, "border-color": "#0f172a" } },
      { selector: "node:selected", style: { "border-width": 3, "border-color": "#f59e0b" } },
      { selector: "edge", style: { "width": 1.5, "line-color": "#cbd5e1", "target-arrow-color": "#cbd5e1", "target-arrow-shape": "triangle", "curve-style": "bezier", "arrow-scale": 0.9 } },
      { selector: "edge:selected", style: { "line-color": "#f59e0b", "target-arrow-color": "#f59e0b", "width": 2.5 } },
      { selector: ".dim", style: { "opacity": 0.15 } },
    ],
    layout: { name: "cose", animate: false, padding: 30 },
    wheelSensitivity: 0.2,
  });

  cy.on("tap", "node", (evt) => showDetail(evt.target.id()));
  cy.on("tap", (evt) => { if (evt.target === cy) clearSelection(); });

  document.getElementById("layout").addEventListener("change", (e) => {
    cy.layout({ name: e.target.value, animate: false, padding: 30 }).run();
  });
  document.getElementById("reset").addEventListener("click", () => { cy.fit(null, 30); clearSelection(); });

  document.getElementById("search").addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    if (!q) { cy.elements().removeClass("dim"); return; }
    cy.nodes().forEach((n) => {
      const d = n.data();
      const hay = (d.label || "").toLowerCase() + " " + d.id.toLowerCase() + " " + (d.tags || []).join(" ").toLowerCase();
      n.toggleClass("dim", !hay.includes(q));
    });
    cy.edges().forEach((edge) => { edge.toggleClass("dim", edge.source().hasClass("dim") || edge.target().hasClass("dim")); });
  });

  document.getElementById("filter-type").addEventListener("change", (e) => {
    const t = e.target.value;
    if (!t) { cy.elements().removeClass("dim"); return; }
    cy.nodes().forEach((n) => { n.toggleClass("dim", n.data("type") !== t); });
    cy.edges().forEach((edge) => { edge.toggleClass("dim", edge.source().hasClass("dim") || edge.target().hasClass("dim")); });
  });

  function clearSelection() {
    cy.elements().unselect();
    document.getElementById("detail-empty").hidden = false;
    document.getElementById("detail-content").hidden = true;
  }

  function showDetail(conceptId) {
    const data = nodeIndex[conceptId];
    if (!data) return;
    cy.elements().unselect();
    const node = cy.getElementById(conceptId);
    if (node) node.select();

    document.getElementById("detail-empty").hidden = true;
    const content = document.getElementById("detail-content");
    content.hidden = false;

    const chip = document.getElementById("detail-type");
    chip.textContent = data.type;
    chip.style.background = data.color;

    document.getElementById("detail-title").textContent = data.label;
    document.getElementById("detail-id").textContent = conceptId;
    document.getElementById("detail-description").textContent = data.description || "\\u2014";

    const resourceEl = document.getElementById("detail-resource");
    resourceEl.innerHTML = "";
    if (data.resource) {
      const a = document.createElement("a");
      a.href = data.resource; a.textContent = data.resource; a.target = "_blank"; a.rel = "noopener"; a.className = "external";
      resourceEl.appendChild(a);
    } else {
      resourceEl.textContent = "\\u2014";
    }

    const tagsEl = document.getElementById("detail-tags");
    tagsEl.innerHTML = "";
    if (data.tags && data.tags.length) {
      for (const t of data.tags) {
        const span = document.createElement("span");
        span.className = "tag"; span.textContent = t;
        tagsEl.appendChild(span);
      }
    } else {
      tagsEl.textContent = "\\u2014";
    }

    const body = bundle.bodies[conceptId] || "";
    const html = marked.parse(body, { breaks: false, gfm: true });
    const bodyEl = document.getElementById("detail-body");
    bodyEl.innerHTML = html;
    rewriteInternalLinks(bodyEl);

    const bl = backlinks[conceptId] || [];
    const blSection = document.getElementById("detail-backlinks");
    const blList = document.getElementById("backlinks-list");
    blList.innerHTML = "";
    if (bl.length) {
      blSection.hidden = false;
      for (const src of bl) {
        const li = document.createElement("li");
        const a = document.createElement("a");
        a.textContent = nodeIndex[src]?.label || src;
        a.dataset.target = src;
        a.addEventListener("click", () => showDetail(src));
        li.appendChild(a);
        const muted = document.createElement("span");
        muted.className = "muted"; muted.textContent = " (" + src + ")";
        li.appendChild(muted);
        blList.appendChild(li);
      }
    } else {
      blSection.hidden = true;
    }

    cy.animate({ center: { eles: node }, zoom: Math.max(cy.zoom(), 1.0) }, { duration: 200 });
  }

  function rewriteInternalLinks(root) {
    root.querySelectorAll("a[href]").forEach((a) => {
      const href = a.getAttribute("href");
      if (!href) return;
      if (href.startsWith("/") && href.endsWith(".md")) {
        const target = href.slice(1, -3);
        if (nodeIndex[target]) {
          a.className = "internal";
          a.setAttribute("href", "javascript:void(0)");
          a.addEventListener("click", (e) => { e.preventDefault(); showDetail(target); });
          return;
        }
      }
      a.className = "external";
      a.setAttribute("target", "_blank"); a.setAttribute("rel", "noopener");
    });
  }

  const initial = bundle.nodes[0];
  if (initial) showDetail(initial.data.id);
})();
"""

    # Build HTML
    graph_json = json.dumps(graph)
    name_json = json.dumps(bundle_name)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>OKF Bundle Viewer</title>
<script src="https://cdn.jsdelivr.net/npm/cytoscape@3.28.1/dist/cytoscape.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/marked@12.0.0/marked.min.js"></script>
<style>
{css}
</style>
</head>
<body>
<header>
  <div class="title">
    <strong id="bundle-name"></strong>
    <span class="muted">OKF bundle</span>
  </div>
  <div class="controls">
    <input id="search" type="search" placeholder="Search title / id / tag">
    <select id="filter-type">
      <option value="">All types</option>
    </select>
    <select id="layout">
      <option value="cose">cose (force)</option>
      <option value="concentric">concentric</option>
      <option value="breadthfirst">breadth-first</option>
      <option value="circle">circle</option>
      <option value="grid">grid</option>
    </select>
    <button id="reset">Reset view</button>
  </div>
</header>
<main>
  <section id="graph"></section>
  <section id="detail">
    <div id="detail-empty" class="muted">Click a node to see its details.</div>
    <article id="detail-content" hidden>
      <header class="detail-header">
        <span class="type-chip" id="detail-type"></span>
        <h1 id="detail-title"></h1>
        <div class="muted" id="detail-id"></div>
      </header>
      <dl class="frontmatter">
        <dt>Description</dt><dd id="detail-description"></dd>
        <dt>Resource</dt><dd id="detail-resource"></dd>
        <dt>Tags</dt><dd id="detail-tags"></dd>
      </dl>
      <hr>
      <div id="detail-body"></div>
      <section id="detail-backlinks" hidden>
        <h2>Cited by</h2>
        <ul id="backlinks-list"></ul>
      </section>
    </article>
  </section>
</main>
<script>
window.BUNDLE_NAME = {name_json};
window.BUNDLE = {graph_json};
</script>
<script>
{js}
</script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return len(html.encode("utf-8"))


# ── Main CLI ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="OKF Export — produce OKF v0.1 bundles from Hermes wikis",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s ~/wiki ~/wiki/okf-bundles/home-lab
  %(prog)s ~/wiki ~/wiki/okf-bundles/home-lab --no-viz
  %(prog)s ~/bassforecast/wiki ~/bassforecast/wiki/okf-bundles/project --name "Bassforecast"
  %(prog)s ~/wiki ~/wiki/okf-bundles/home-lab --serve
""",
    )
    parser.add_argument("source", type=str, help="Source wiki directory")
    parser.add_argument("dest", type=str, help="Output bundle directory")
    parser.add_argument("--name", type=str, default=None, help="Bundle display name (default: source dir name)")
    parser.add_argument("--no-viz", action="store_true", help="Skip viz.html generation")
    parser.add_argument("--serve", action="store_true", help="Serve bundle directory via Python HTTP server after export")
    parser.add_argument("--port", type=int, default=8000, help="Port for --serve (default: 8000)")

    args = parser.parse_args()

    src = Path(args.source).resolve()
    dst = Path(args.dest).resolve()
    bundle_name = args.name or dst.name

    if not src.is_dir():
        print(f"ERROR: source directory not found: {src}", file=sys.stderr)
        sys.exit(1)

    print(f"OKF Export v{OKF_VERSION}")
    print(f"  Source: {src}")
    print(f"  Dest:   {dst}")
    print(f"  Name:   {bundle_name}")
    print()

    # Phase 1: Scan
    print("Scanning wiki...")
    concepts = scan_wiki(src)
    print(f"  Found {len(concepts)} concept documents")

    # Phase 2: Export
    print("Exporting OKF bundle...")
    counts = export_bundle(concepts, src, dst, bundle_name)
    print(f"  Written: {counts['concepts_written']} concept files")
    print(f"  Directories: {counts['directories']}")

    # Phase 3: Viz
    if not args.no_viz:
        print("Building graph...")
        graph = build_graph(concepts)
        print(f"  Nodes: {len(graph['nodes'])}")
        print(f"  Edges: {len(graph['edges'])}")
        print(f"  Types: {len(graph['types'])}")

        print("Generating viz.html...")
        viz_path = dst / "viz.html"
        bytes_written = generate_viz_html(graph, bundle_name, viz_path)
        print(f"  viz.html: {viz_path} ({bytes_written:,} bytes)")

    print()
    print("Done. Bundle is OKF v0.1 conformant.")
    print(f"  Open index:  {dst / 'index.md'}")
    if not args.no_viz:
        print(f"  Open viewer: {dst / 'viz.html'}")
    print()

    # Phase 4: Serve
    if args.serve:
        port = args.port
        print(f"Serving at http://0.0.0.0:{port}/")
        print("Press Ctrl+C to stop.")
        os.chdir(str(dst))
        subprocess.run([sys.executable, "-m", "http.server", str(port)],
                       check=False)


if __name__ == "__main__":
    main()