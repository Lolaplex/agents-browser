"""
Sync agents-browser always-on rules, skills, and MCP server configuration across all installed IDEs.
Supports Cursor, Antigravity IDE, Claude Code, Claude Desktop, Zed (context_servers), Codex, VS Code (Cline/Roo-Code), Windsurf.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

SKILLS = ["browser-browse", "browser-scrape"]

MARKER = "<!-- agents-browser-sync -->"
MARKER_END = "<!-- /agents-browser-sync -->"
RULE_FILENAME = "agents-browser.mdc"

ALWAYS_ON_BODY = """# Browser Control (`agents-browser`)

- **Zero-Node Headless CDP (MCP & Standalone CLI)**: ALWAYS use `agents-browser` (MCP `browser_*` tools or CLI `agents-browser <cmd>`) instead of spawning Playwright/Puppeteer/Node or writing ad-hoc terminal scripts. Headless by default (`--headless=new`). Pass `visible=True` / `--visible` or `browser_system_open` only when explicitly requested.
- **Task-Adaptive Tool Selection (Pick the Right Tool Per Use Case)**:
  - *Research & Reading*: `browser_search(query)` (`search`), `browser_read_article()` (`read` — clean distraction-free markdown), `browser_extract_pdf()` (`extract-pdf`), `browser_fetch()` (`fetch`).
  - *Web Automation & Forms*: `browser_open` (`open`) → `browser_snapshot(interactive_only=True)` (`snapshot -i` for compact `@1`, `@2` refs) → `browser_click` (`click` with hit-test occlusion check), `browser_type` (`type`), `browser_select` (`select`), `browser_fill_form` (`fill`), `browser_scroll` (`scroll`), `browser_snapshot(diff=True)` (`snapshot -d` for delta changes).
  - *Data Scraping & Tables*: `browser_scrape(mode='table'|'links'|'text')` (`scrape`), `browser_download()` (`download`).
  - *UI Testing & Frontend Dev*: `browser_audit()` (`audit` — console errors & overflow check), `browser_inspect()` (`inspect`), `browser_get_styles()` (`styles`), `browser_get_layout()` (`layout`), `browser_set_viewport(preset='mobile'|'desktop')` (`viewport`).
  - *Visual Proofs & Demos*: `browser_screenshot()` (`screenshot` PNG), `browser_record()` (`record` MP4 video/screencast)."""


def _agents_home() -> Path:
    try:
        from agents_workspace import Workspace
        return Workspace.from_env().dir
    except ImportError:
        return _agents_host_dir()
    except Exception:
        try:
            from agents_workspace import Host
            return Host.from_env().resolve_entry_workspace().dir
        except Exception:
            return _agents_host_dir()


def splice_region(existing: str, begin: str, end: str, inner: str) -> str:
    """Replace or append a closed marked region. Text outside the markers stays."""
    payload = inner.strip("\n")
    block = f"{begin}\n{payload}\n{end}"
    text = existing or ""
    if begin in text and end in text:
        pre, rest = text.split(begin, 1)
        _, post = rest.split(end, 1)
        return pre + block + post
    if begin in text:
        pre, _rest = text.split(begin, 1)
        return (pre.rstrip() + "\n\n" if pre.strip() else "") + block + "\n"
    if not text.strip():
        return block + "\n"
    return text.rstrip() + "\n\n" + block + "\n"


def splice_browser_inject(existing: str, inner: str = ALWAYS_ON_BODY) -> str:
    return splice_region(existing or "", MARKER, MARKER_END, inner)


def rule_text() -> str:
    return (
        "---\n"
        "description: Minimal headless CDP browser automation (agents-browser). Always apply.\n"
        "alwaysApply: true\n"
        "---\n\n"
        f"{MARKER}\n\n"
        f"{ALWAYS_ON_BODY.strip()}\n\n"
        f"{MARKER_END}\n"
    )


def _bind_or_copy(dest: Path, src: Path) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        if dest.exists() and dest.resolve() == src.resolve():
            return str(dest)
    except OSError:
        pass
    if dest.exists() or dest.is_symlink():
        try:
            dest.unlink()
        except OSError:
            pass
    rel = os.path.relpath(str(src), start=str(dest.parent))
    try:
        os.symlink(rel, str(dest))
        return str(dest)
    except OSError:
        pass
    try:
        os.link(str(src), str(dest))
        return str(dest)
    except OSError:
        shutil.copy2(str(src), str(dest))
        return str(dest)


def zed_config_dir() -> Path:
    home = Path.home()
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")
        return Path(appdata) / "Zed"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Zed"
    return home / ".config" / "zed"


def sync_host_rules() -> List[str]:
    """Write ~/.agents/rules/agents-browser.mdc and bind into Cursor, Gemini, Windsurf rules."""
    home = Path.home()
    agents_rules = _agents_home() / "rules"
    agents_rules.mkdir(parents=True, exist_ok=True)
    canonical = agents_rules / RULE_FILENAME
    canonical.write_text(rule_text(), encoding="utf-8")
    written = [str(canonical)]

    host_rule_dirs = [
        home / ".cursor" / "rules",
        home / ".gemini" / "config" / "rules",
        home / ".codeium" / "windsurf" / "rules",
    ]
    for rdir in host_rule_dirs:
        rdir.mkdir(parents=True, exist_ok=True)
        written.append(_bind_or_copy(rdir / RULE_FILENAME, canonical))
    return written


def _upsert_agents_md(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    old = ""
    if path.exists() and not path.is_symlink():
        try:
            old = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            old = ""
    elif path.is_symlink():
        try:
            old = path.read_text(encoding="utf-8", errors="replace")
            path.unlink()
        except OSError:
            old = ""
    path.write_text(splice_browser_inject(old, ALWAYS_ON_BODY), encoding="utf-8")
    return str(path)


def _agents_host_dir() -> Path:
    """Host root (~/.agents) — inject targets live host-level (NAMING C62)."""
    try:
        from agents_workspace import Host
        return Host.from_env().dir
    except ImportError:
        raw = os.environ.get("AGENTS_HOST_DIR", "").strip()
        return Path(raw).expanduser() if raw else Path.home() / ".agents"


def sync_always_on_files() -> List[str]:
    """Splice <!-- agents-browser-sync --> block into global AGENTS.md / CLAUDE.md files."""
    home = Path.home()
    agents_home = _agents_host_dir()
    targets = [
        agents_home / "AGENTS.md",
        home / ".gemini" / "config" / "AGENTS.md",
        zed_config_dir() / "AGENTS.md",
        home / ".claude" / "AGENTS.md",
    ]
    written: List[str] = []
    for target in targets:
        written.append(_upsert_agents_md(target))

    for pair_dir in (agents_home, home / ".claude"):
        agents_md = pair_dir / "AGENTS.md"
        claude_md = pair_dir / "CLAUDE.md"
        if claude_md.exists() and not claude_md.is_symlink():
            try:
                c_text = claude_md.read_text(encoding="utf-8", errors="replace")
                a_text = agents_md.read_text(encoding="utf-8", errors="replace")
                if c_text != a_text and MARKER not in c_text:
                    written.append(_upsert_agents_md(claude_md))
                    continue
            except OSError:
                pass
        written.append(_bind_or_copy(claude_md, agents_md))
    return written


def merge_agent_mcp() -> List[str]:
    """Register the agents-browser MCP server in every installed agent app via agents_workspace."""
    try:
        from agents_workspace.apps import set_connected
    except ImportError:
        return ["FAIL all apps: agents_workspace is needed to register the MCP server"]
    try:
        rows = set_connected("all", True, ("agents-browser",))
    except KeyError:
        return []
    results: List[str] = []
    for row in rows:
        if row.get("error"):
            results.append(f"FAIL {row['name']}: {row['error']}")
        else:
            results.append(f"OK {row['name']}")
    return results

def get_skill_source(skill_name: str) -> Path:
    """Find skill directory in bundled package or development tree."""
    dev_path = Path(__file__).resolve().parents[2] / "skills" / skill_name
    if dev_path.exists():
        return dev_path
    bundled_path = Path(__file__).resolve().parent / "bundled" / "skills" / skill_name
    if bundled_path.exists():
        return bundled_path
    raise FileNotFoundError(f"Skill '{skill_name}' not found.")


def sync_skills() -> List[str]:
    """Copy skills to ~/.gemini/config/skills/, ~/.agents/skills/, ~/.cursor/skills/, and ~/.claude/skills/."""
    home = Path.home()
    targets = [
        home / ".gemini" / "config" / "skills",
        _agents_home() / "skills",
        home / ".cursor" / "skills",
        home / ".claude" / "skills",
    ]
    synced = []
    for skill in SKILLS:
        try:
            src = get_skill_source(skill)
        except FileNotFoundError:
            continue

        for target_base in targets:
            dest = target_base / skill
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / "SKILL.md", dest / "SKILL.md")
            synced.append(str(dest / "SKILL.md"))
    return synced


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync agents-browser rules, skills, and MCP server config.")
    parser.add_argument("--init", action="store_true", help="Auto-configure rules, skills, and MCP server in all installed IDEs")
    parser.parse_args(argv)

    rules_synced = sync_host_rules()
    always_on_synced = sync_always_on_files()
    print(f"Synced {len(rules_synced)} always-apply rules and {len(always_on_synced)} global instruction files.")

    skills_synced = sync_skills()
    print(f"Synced {len(skills_synced)} skill files:")
    for s in skills_synced:
        print(f" * {s}")

    mcp_results = merge_agent_mcp()
    print(f"\nConfigured MCP servers across {len(mcp_results)} host configs:")
    for r in mcp_results:
        print(f" * {r}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
