"""Shared agents-browser usage instructions for MCP and Cordis help-json."""

BROWSER_INSTRUCTIONS = (
    "agents-browser — minimal zero-Node headless CDP browser automation.\n"
    "- ALWAYS use agents-browser instead of Playwright/Puppeteer/Node or writing ad-hoc terminal scripts.\n"
    "- Headless by default (`--headless=new`). Only pass `visible=True` or `browser_system_open` when the human explicitly asks.\n"
    "- CHOOSE THE RIGHT TOOL PER USE CASE (Do not default to one flow for everything):\n"
    "  * Research & Reading: Use `browser_search(query)`, `browser_read_article()` (clean distraction-free Markdown), "
    "`browser_extract_pdf()`, or `browser_fetch()`. Zero DOM/snapshot overhead.\n"
    "  * Web Interaction & Forms: `browser_open` -> `browser_snapshot(interactive_only=True)` for compact `@1`, `@2` refs -> "
    "`browser_click`, `browser_type`, `browser_select`, or `browser_fill_form`. Use `browser_snapshot(diff=True)` after actions to inspect only changes.\n"
    "  * Data Scraping & Tables: `browser_scrape(mode='table'|'links'|'text')` for formatted output, and `browser_download()` for files.\n"
    "  * UI Testing & Local Dev (debug layout/frontend): Use `browser_audit()` for layout overflow & console error healthchecks, "
    "`browser_inspect` / `browser_get_styles` / `browser_get_layout` instead of raw JS eval, and `browser_set_viewport` for responsive tests.\n"
    "  * Visual Proofs & Demos: Use `browser_screenshot()` for static checks, and `browser_record(duration_sec=...)` or "
    "`browser_record_start()` / `browser_record_stop()` for animation/flow recordings."
)
