import os
import tempfile
import json
from pathlib import Path
from agents_browser.sync import _merge_mcp_server_into_file, _merge_zed_settings


def test_merge_mcp_server_into_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        config_file = Path(tmpdir) / "mcp.json"
        res = _merge_mcp_server_into_file(config_file)
        assert res.startswith("OK")
        assert config_file.exists()
        data = json.loads(config_file.read_text(encoding="utf-8"))
        assert "agents-browser" in data["mcpServers"]


def test_merge_zed_settings():
    with tempfile.TemporaryDirectory() as tmpdir:
        settings_file = Path(tmpdir) / "settings.json"
        res = _merge_zed_settings(settings_file)
        assert "Zed context_servers" in res
        data = json.loads(settings_file.read_text(encoding="utf-8"))
        assert "agents-browser" in data["context_servers"]


def test_find_browser_executable():
    from agents_browser.cdp import find_browser_executable
    exe = find_browser_executable()
    assert exe is not None
    assert Path(exe).exists()


def test_cdp_client_default_headless():
    from agents_browser.cdp import CDPClient
    c = CDPClient()
    # Should default to True (headless background mode)
    assert c.headless is True


def test_cdp_session_isolation():
    from agents_browser.cdp import CDPClient
    c_default = CDPClient()
    c_alpha = CDPClient(session="alpha")
    c_beta = CDPClient(session="beta")
    assert c_default.port == 9222
    assert c_alpha.port != 9222
    assert c_alpha.port != c_beta.port
    assert c_alpha.user_data_dir.name == "alpha"
    assert c_alpha.user_data_dir.parent.name == "sessions"


def test_session_state_persistence():
    from agents_browser.cdp import CDPClient
    with tempfile.TemporaryDirectory() as tmpdir:
        c = CDPClient(user_data_dir=tmpdir)
        c._save_session_state(target_id="TAB_123", last_interactive=["[@1] Button: OK"])
        loaded = c._load_session_state()
        assert loaded["target_id"] == "TAB_123"
        assert loaded["last_interactive"] == ["[@1] Button: OK"]


def test_tab_aliases_stable_pruned_and_persistent(monkeypatch, tmp_path):
    from agents_browser.cdp import CDPClient
    c = CDPClient(user_data_dir=str(tmp_path))
    def page(pid):
        return {"type": "page", "id": pid, "url": f"https://{pid.lower()}.test", "title": pid}

    live = [page("AAA"), page("BBB"), {"type": "worker", "id": "W1"}]
    monkeypatch.setattr(c, "_get_targets", lambda: live)

    aliases = c._tab_aliases()
    assert aliases == {"AAA": "tab-1", "BBB": "tab-2"}

    # BBB closes, CCC opens: lowest free number is reused, AAA keeps its alias
    live[:] = [page("AAA"), page("CCC")]
    aliases = c._tab_aliases()
    assert aliases == {"AAA": "tab-1", "CCC": "tab-2"}

    # A new client on the same profile sees the persisted aliases
    c2 = CDPClient(user_data_dir=str(tmp_path))
    monkeypatch.setattr(c2, "_get_targets", lambda: live)
    assert c2._tab_aliases() == aliases

    # Dead session state never clobbers: no browser -> empty, file untouched
    monkeypatch.setattr(c2, "_get_targets", lambda: (_ for _ in ()).throw(OSError()))
    assert c2._tab_aliases() == {}
    live.append(page("ZZZ"))
    monkeypatch.setattr(c2, "_get_targets", lambda: live)
    assert c2._tab_aliases()["ZZZ"] == "tab-3"

    # Ghost shells (dead renderer, never navigated) are filtered: no alias, no list entry
    live.append({"type": "page", "id": "GHOST", "url": "", "title": ""})
    assert "GHOST" not in c2._tab_aliases()


def test_switch_tab_resolves_alias_id_and_title(monkeypatch, tmp_path):
    import asyncio
    from agents_browser.cdp import CDPClient
    c = CDPClient(user_data_dir=str(tmp_path))
    c._get_targets = lambda: [
        {"type": "page", "id": "AAA", "title": "Example Domain", "url": "https://a.test"},
        {"type": "page", "id": "BBB", "title": "Other Page", "url": "https://b.test"},
    ]

    async def fake_connect(target_id=None, light=False):
        c._current_target_id = target_id

    async def fake_call(method, params=None, timeout=15.0):
        return {}

    monkeypatch.setattr(c, "connect", fake_connect)
    monkeypatch.setattr(c, "call", fake_call)

    out = asyncio.run(c.switch_tab("tab-2"))
    assert c._current_target_id == "BBB"
    assert "tab-2" in out and "Other Page" in out

    out = asyncio.run(c.switch_tab("example domain"))
    assert c._current_target_id == "AAA"
    assert "tab-1" in out

    out = asyncio.run(c.switch_tab("AAA"))
    assert c._current_target_id == "AAA"

    out = asyncio.run(c.switch_tab(".test"))
    assert "Ambiguous" in out

    out = asyncio.run(c.switch_tab("does-not-exist"))
    assert "no tab matching" in out.lower() and "tab-1" in out


def test_open_new_tab_uses_devtools_http_endpoint(monkeypatch, tmp_path):
    """new_tab must go through PUT /json/new — Target.createTarget ghosts on Vivaldi."""
    import asyncio
    import io
    import urllib.request
    from agents_browser.cdp import CDPClient

    c = CDPClient(user_data_dir=str(tmp_path))
    monkeypatch.setattr(c, "ensure_browser_running", lambda: None)

    calls = {}

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        calls["url"] = req.full_url if hasattr(req, "full_url") else req
        calls["method"] = getattr(req, "method", "GET")
        return FakeResp(json.dumps({"id": "T1"}).encode())

    async def fake_connect(target_id=None, light=False):
        c._current_target_id = target_id

    async def fake_eval(script):
        return "Some Title"

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(c, "connect", fake_connect)
    monkeypatch.setattr(c, "evaluate", fake_eval)
    monkeypatch.setattr(c, "_tab_aliases", lambda: {"T1": "tab-1"})

    out = asyncio.run(c.open("https://example.com", new_tab=True))
    assert calls["url"].startswith("http://127.0.0.1:9222/json/new?https://example.com")
    assert calls["method"] == "PUT"
    assert c._current_target_id == "T1"
    assert "tab-1" in out and "Some Title" in out


def test_help_json_cli_parity():
    from agents_browser.help_json import help_json
    spec = help_json()
    cmds = spec["commands"]
    # init/sync/install are setup commands: CLI subparsers only, never cordis_expose'd
    expected = [
        "serve", "skills", "open", "system-open", "headless", "close",
        "snapshot", "click", "type", "fill", "select", "scroll", "back", "reload",
        "wait", "find", "tabs", "switch-tab", "search", "read", "scrape", "screenshot",
        "download", "fetch", "extract-pdf", "audit", "inspect", "styles", "layout",
        "logs", "viewport", "eval", "record"
    ]
    for cmd in expected:
        assert cmd in cmds, f"Missing command in help_json: {cmd}"
        assert "side_effects" in cmds[cmd], f"Missing side_effects on {cmd}"


def test_cli_skills_command():
    import io
    from contextlib import redirect_stdout
    from agents_browser.__main__ import main

    f = io.StringIO()
    with redirect_stdout(f):
        main(["skills", "core"])
    out = f.getvalue()
    assert "Browser Browse Skill" in out
    assert "agents-browser snapshot -i" in out


def test_mcp_tools_registered():
    from agents_browser.mcp_server import mcp
    tools = [t.name for t in mcp._tool_manager.list_tools()]
    assert "browser_open" in tools
    assert "browser_system_open" in tools
    assert "browser_set_headless" in tools
    assert "browser_snapshot" in tools
    assert "browser_search" in tools
    assert "browser_screenshot" in tools
    assert "browser_download" in tools
    assert "browser_fetch" in tools
    assert "browser_extract_pdf" in tools
    # Coder evaluation & recording tools
    assert "browser_inspect" in tools
    assert "browser_audit" in tools
    assert "browser_get_styles" in tools
    assert "browser_get_layout" in tools
    assert "browser_get_logs" in tools
    assert "browser_set_viewport" in tools
    assert "browser_record" in tools
    assert "browser_record_start" in tools
    assert "browser_record_stop" in tools
    # Stdlib no-Chrome web tools
    assert "web_search" in tools
    assert "web_extract" in tools


def test_webtext_extract_blocks_and_links():
    from agents_browser.webtext import _TextExtractor

    html = """<html><head><title>T</title><style>x{}</style></head><body>
    <nav>menu</nav><h1>Head</h1><p>Hello world.</p>
    <a href="https://a.test/x">alink</a><script>bad()</script>
    </body></html>"""
    p = _TextExtractor()
    p.feed(html)
    texts = [t for _tag, t in p.blocks]
    assert "Head" in texts and "Hello world." in texts
    assert all("menu" not in t and "bad" not in t for t in texts)
    assert ("alink", "https://a.test/x") in p.links
    assert p.title == "T"


def test_webtext_ddg_parser_and_unwrap():
    from agents_browser.webtext import _DDGParser, _unwrap_url

    html = """<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fr.test%2F&rut=x">Title One</a>
    <a class="result__snippet">snip one</a>"""
    p = _DDGParser()
    p.feed(html)
    assert p.results[0]["title"] == "Title One"
    assert _unwrap_url(p.results[0]["url"]) == "https://r.test/"
    assert p.results[0]["snippet"] == "snip one"


def test_webtext_search_bad_engine():
    from agents_browser.webtext import web_search

    out = web_search("q", engine="nope")
    assert "Unknown engine" in out


def test_resolve_screenshot_path():
    from agents_browser.mcp_server import resolve_screenshot_path, screenshots_dir

    default = resolve_screenshot_path("")
    assert default.parent == screenshots_dir()
    assert default.name.startswith("shot-")
    assert default.suffix == ".png"

    named = resolve_screenshot_path("gangnam.png")
    assert named == screenshots_dir() / "gangnam.png"

    with tempfile.TemporaryDirectory() as tmpdir:
        abs_path = Path(tmpdir) / "custom.png"
        assert resolve_screenshot_path(str(abs_path)) == abs_path


def test_splice_browser_inject_preserves_other_blocks():
    from agents_browser.sync import splice_browser_inject, MARKER, MARKER_END

    existing = "<!-- agents-memory-sync -->\n# Memory\n<!-- /agents-memory-sync -->\n"
    spliced = splice_browser_inject(existing)
    assert "<!-- agents-memory-sync -->" in spliced
    assert MARKER in spliced
    assert MARKER_END in spliced
    # Idempotent second splice
    again = splice_browser_inject(spliced)
    assert again.count(MARKER) == 1


def test_sync_host_rules_and_always_on(monkeypatch):
    from agents_browser import sync as sync_mod

    with tempfile.TemporaryDirectory() as tmpdir:
        fake_home = Path(tmpdir)
        monkeypatch.setenv("AGENTS_HOST_DIR", str(fake_home / ".agents"))
        # Without an explicit id the resolver mints a ws_<hex> entry workspace;
        # pin "default" so the canonical rules path below is deterministic.
        monkeypatch.setenv("AGENTS_WORKSPACE", "default")
        monkeypatch.setattr(Path, "home", lambda: fake_home)
        rules = sync_mod.sync_host_rules()
        assert any("agents-browser.mdc" in r for r in rules)
        mdc = fake_home / ".agents" / "workspaces" / "default" / "rules" / "agents-browser.mdc"
        assert mdc.is_file()
        assert "alwaysApply: true" in mdc.read_text(encoding="utf-8")

        files = sync_mod.sync_always_on_files()
        agents_md = fake_home / ".agents" / "AGENTS.md"
        assert agents_md.is_file()
        assert sync_mod.MARKER in agents_md.read_text(encoding="utf-8")
        assert len(files) >= 4


def test_downloads_dir():
    from agents_browser.mcp_server import downloads_dir
    d = downloads_dir()
    assert d.exists()
    assert d.name == "downloads"


def test_event_listeners():
    from agents_browser.cdp import CDPClient
    c = CDPClient()
    received = []

    def listener(params):
        received.append(params)

    c.add_event_listener("Test.event", listener)
    assert "Test.event" in c._event_listeners
    c._dispatch_event("Test.event", {"hello": "world"})
    assert len(received) == 1
    assert received[0] == {"hello": "world"}

    c.remove_event_listener("Test.event", listener)
    c._dispatch_event("Test.event", {"foo": "bar"})
    assert len(received) == 1


def test_cdp_fetch_fast():
    import asyncio
    from agents_browser.cdp import CDPClient
    c = CDPClient()

    async def _test():
        res = await c.fetch("https://httpbin.org/get")
        assert "HTTP 200 GET" in res
        assert "application/json" in res

    asyncio.run(_test())


def test_recordings_dir():
    from agents_browser.mcp_server import recordings_dir
    d = recordings_dir()
    assert d.exists()
    assert d.name == "recordings"


def test_client_init_fields():
    from agents_browser.cdp import CDPClient
    c = CDPClient()
    assert hasattr(c, "console_logs")
    assert hasattr(c, "network_logs")
    assert hasattr(c, "recordings_dir")
    assert c.recordings_dir.name == "recordings"

def test_workspace_scoped_artifacts(monkeypatch, tmp_path):
    host = tmp_path / "host"
    (host / "workspaces" / "alpha").mkdir(parents=True)
    (host / "workspaces" / "alpha" / "workspace.json").write_text('{"id": "alpha"}')
    (host / "workspaces" / "beta").mkdir(parents=True)
    (host / "workspaces" / "beta" / "workspace.json").write_text('{"id": "beta"}')
    monkeypatch.setenv("AGENTS_HOST_DIR", str(host))
    from agents_browser.cdp import artifacts_dir, CDPClient
    monkeypatch.setenv("AGENTS_WORKSPACE", "alpha")
    a = artifacts_dir("screenshots")
    assert a == host / "workspaces" / "alpha" / "browser" / "screenshots"
    monkeypatch.setenv("AGENTS_WORKSPACE", "beta")
    b = artifacts_dir("screenshots")
    assert b == host / "workspaces" / "beta" / "browser" / "screenshots"
    # profile lives on the host, shared across workspaces
    monkeypatch.setenv("AGENTS_BROWSER_PROFILE", "sess one")
    c = CDPClient()
    assert c.user_data_dir == host / "browser" / "sessions" / "sess_one"
    assert c.downloads_dir == host / "workspaces" / "beta" / "browser" / "downloads"
    assert c.recordings_dir == host / "workspaces" / "beta" / "browser" / "recordings"


def test_default_session_dir_ws_profile_legacy_and_outside_warning(monkeypatch, tmp_path):
    import builtins
    import warnings
    from agents_browser.cdp import CDPClient

    host = tmp_path / "host"
    monkeypatch.setenv("AGENTS_HOST_DIR", str(host))
    monkeypatch.delenv("AGENTS_BROWSER_PROFILE", raising=False)
    monkeypatch.delenv("AGENTS_BROWSER_PROFILE_NAME", raising=False)
    monkeypatch.delenv("AGENTS_BROWSER_SESSION", raising=False)
    monkeypatch.delenv("AGENTS_WORKSPACE", raising=False)

    # Default resolves under <host>/browser/sessions/default
    c0 = CDPClient()
    assert c0.user_data_dir == host / "browser" / "sessions" / "default"

    # AGENTS_BROWSER_PROFILE set to host/browser path (by Workspace.env) uses ws.browser_profile
    (host / "workspaces" / "work").mkdir(parents=True)
    (host / "workspaces" / "work" / "workspace.json").write_text(
        json.dumps({"id": "work", "browser_profile": "work-prof"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENTS_WORKSPACE", "work")
    monkeypatch.setenv("AGENTS_BROWSER_PROFILE", str(host / "browser"))
    c_ws = CDPClient()
    assert c_ws.user_data_dir == host / "browser" / "sessions" / "work-prof"

    # Legacy <host>/browser/Default fallback when sessions/default does not exist
    host_leg = tmp_path / "host_leg"
    monkeypatch.setenv("AGENTS_HOST_DIR", str(host_leg))
    monkeypatch.delenv("AGENTS_WORKSPACE", raising=False)
    monkeypatch.delenv("AGENTS_BROWSER_PROFILE", raising=False)
    legacy = host_leg / "browser" / "Default"
    legacy.mkdir(parents=True)
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        c_leg = CDPClient(session="default")
    assert c_leg.user_data_dir == legacy
    assert any(issubclass(w.category, DeprecationWarning) for w in seen)
    monkeypatch.setenv("AGENTS_HOST_DIR", str(host))

    # Warning when explicit user_data_dir escapes browser_home()
    outside = tmp_path / "outside-profile"
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        CDPClient(user_data_dir=str(outside))
    assert any(
        issubclass(w.category, UserWarning) and "outside browser_home()" in str(w.message)
        for w in seen
    )

    # Standalone fallback without agents_workspace
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "agents_workspace" or name.startswith("agents_workspace."):
            raise ImportError("no agents_workspace")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    c_standalone = CDPClient()
    assert c_standalone.user_data_dir == host / "browser" / "sessions" / "default"


def test_managed_browser_candidates(monkeypatch, tmp_path):
    from agents_browser import cdp
    base = tmp_path / "browser"
    (base / "bin" / "chrome-headless-shell-linux64").mkdir(parents=True)
    (base / "bin" / "chrome-headless-shell-linux64" / "chrome-headless-shell").write_text("x")
    (base / "bin" / "chrome-linux64").mkdir(parents=True)
    (base / "bin" / "chrome-linux64" / "chrome").write_text("x")
    monkeypatch.setattr(cdp, "browser_home", lambda: base)
    cands = cdp.managed_browser_candidates()
    assert len(cands) == 2
    assert cands[0].endswith("chrome")  # full chrome preferred over shell
    assert "headless-shell" in cands[1]


def test_is_headless_shell():
    from agents_browser.cdp import is_headless_shell
    assert is_headless_shell("/x/chrome-headless-shell")
    assert is_headless_shell("C:\\bin\\chrome-headless-shell.exe")
    assert not is_headless_shell("/usr/bin/google-chrome")


def test_lite_default_and_blocklists(monkeypatch):
    monkeypatch.delenv("AGENTS_BROWSER_LITE", raising=False)
    from agents_browser.cdp import CDPClient, _LITE_BLOCK_URLS, _AD_BLOCK_URLS
    c = CDPClient()
    assert c._lite is True
    assert "*.png" in _LITE_BLOCK_URLS and "*.mp4" in _LITE_BLOCK_URLS
    assert "*doubleclick.net*" in _AD_BLOCK_URLS
    monkeypatch.setenv("AGENTS_BROWSER_LITE", "0")
    assert CDPClient()._lite is False


def test_disable_lite_offline():
    import asyncio
    from agents_browser.cdp import CDPClient
    c = CDPClient()
    asyncio.run(c._disable_lite())
    assert c._lite is False


def test_set_lite_toggle():
    import asyncio
    from agents_browser.cdp import CDPClient
    c = CDPClient()
    assert "off" in asyncio.run(c.set_lite(False))
    c2 = CDPClient()
    c2._lite = False
    assert "on" in asyncio.run(c2.set_lite(True))
    assert c2._lite is True


def test_fetch_text_json_passthrough(monkeypatch):
    from agents_browser import webtext
    monkeypatch.setattr(
        webtext, "_request", lambda url, timeout=20.0: b'{"a": 1, "b": [2, 3]}'
    )
    out = webtext.fetch_text("https://api.test/data")
    assert "```json" in out and '"a": 1' in out


def test_fill_form_accepts_dict_alias(monkeypatch):
    import asyncio
    from agents_browser import mcp_server

    class Fake:
        async def fill_form(self, fields, submit_selector=""):
            return f"{fields}|{submit_selector}"

    monkeypatch.setattr(mcp_server, "_client", Fake())
    out = asyncio.run(mcp_server.browser_fill_form(fields={"@1": "x"}))
    assert "'@1': 'x'" in out
    out2 = asyncio.run(mcp_server.browser_fill_form(fields_json='{"@2": "y"}'))
    assert "'@2': 'y'" in out2


def test_in_container_detection(monkeypatch):
    import os
    import sys
    from agents_browser import cdp
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os.path, "exists", lambda p: False)
    monkeypatch.setattr(Path, "read_text", lambda self, **kw: (_ for _ in ()).throw(OSError()))
    assert cdp._in_container() is False
    monkeypatch.setattr(os.path, "exists", lambda p: p == "/.dockerenv")
    assert cdp._in_container() is True
    monkeypatch.setattr(sys, "platform", "win32")
    assert cdp._in_container() is False



# --- Wave 20B: browser workspace isolation & multi-workspace resilience ---


def _mk_ws(host_dir, ws_id, browser_profile=None):
    from agents_workspace import Host
    host = Host.from_env()
    ws = host.create(ws_id, label=ws_id)
    if browser_profile:
        host.update_workspace(ws_id, browser_profile=browser_profile)
    return ws


def test_port_allocation_uses_ws_browser_profile(monkeypatch):
    """Workspace browser_profile must hash the port even without AGENTS_BROWSER_PROFILE_NAME."""
    from agents_browser.cdp import CDPClient
    monkeypatch.delenv("AGENTS_BROWSER_PROFILE_NAME", raising=False)
    monkeypatch.delenv("AGENTS_BROWSER_PROFILE", raising=False)
    monkeypatch.delenv("AGENTS_BROWSER_PORT", raising=False)
    _mk_ws(None, "wsa")
    _mk_ws(None, "wsb", browser_profile="wsb-profile")
    monkeypatch.setenv("AGENTS_WORKSPACE", "wsb")
    c = CDPClient()
    assert c.port != 9222
    assert c.user_data_dir.name == "wsb-profile"
    c2 = CDPClient()
    assert c2.port == c.port
    monkeypatch.setenv("AGENTS_WORKSPACE", "wsa")
    c3 = CDPClient()
    assert c3.port != c.port


def test_file_url_blocked_in_turn_context(monkeypatch):
    import asyncio
    from agents_browser.cdp import CDPClient
    monkeypatch.setenv("AGENTS_PERSONA", "some-agent")
    monkeypatch.delenv("AGENTS_BROWSER_ALLOW_FILE_URL", raising=False)
    c = CDPClient()
    out = asyncio.run(c.open("file:///etc/passwd"))
    assert "refused" in out
    monkeypatch.setenv("AGENTS_BROWSER_ALLOW_FILE_URL", "1")
    monkeypatch.delenv("AGENTS_PERSONA", raising=False)
    monkeypatch.setenv("AGENTS_WORKDIR_LOCK", "1")
    out2 = asyncio.run(c.open("file:///etc/passwd"))
    assert "refused" not in out2  # allow override wins; navigation itself fails w/o browser but not refused


def test_file_url_allowed_standalone(monkeypatch):
    from agents_browser.cdp import file_urls_allowed
    for k in ("AGENTS_PERSONA", "AGENTS_TURN_ID", "AGENTS_SESSION_ID", "AGENTS_WORKDIR_LOCK", "AGENTS_BROWSER_BLOCK_FILE_URL", "AGENTS_BROWSER_ALLOW_FILE_URL"):
        monkeypatch.delenv(k, raising=False)
    assert file_urls_allowed() is True
    monkeypatch.setenv("AGENTS_BROWSER_BLOCK_FILE_URL", "1")
    assert file_urls_allowed() is False


def test_artifacts_dir_multi_workspace_no_default(monkeypatch):
    """artifacts_dir must not raise ValueError on multi-workspace hosts without 'default'."""
    from agents_workspace import Host
    host = Host.from_env()
    host.create("alpha", label="alpha")
    host.create("beta", label="beta")
    monkeypatch.delenv("AGENTS_WORKSPACE", raising=False)
    monkeypatch.delenv("AGENTS_WORKSPACE_ROOT", raising=False)
    from agents_browser.cdp import artifacts_dir
    d = artifacts_dir("screenshots")
    assert d.is_dir()
    assert d.name == "screenshots"


def test_sync_agents_home_multi_workspace_no_default(monkeypatch):
    from agents_workspace import Host
    host = Host.from_env()
    host.create("alpha", label="alpha")
    host.create("beta", label="beta")
    monkeypatch.delenv("AGENTS_WORKSPACE", raising=False)
    from agents_browser.sync import _agents_home
    out = _agents_home()
    assert out.is_dir() or out.name in ("alpha", "beta")


def test_denied_output_path_refused_in_turn(monkeypatch, tmp_path):
    import pytest
    from agents_workspace import Host
    host = Host.from_env()
    ws = host.create("alpha", label="alpha")
    monkeypatch.setenv("AGENTS_WORKSPACE", "alpha")
    monkeypatch.setenv("AGENTS_WORKDIR_LOCK", "1")
    monkeypatch.delenv("AGENTS_PERSONA", raising=False)
    from agents_browser.cdp import check_output_path
    with pytest.raises(ValueError):
        check_output_path(host.secrets / "loot.txt")
    with pytest.raises(ValueError):
        check_output_path(host.keys / "id_ed25519")
    # outside allowed roots also refused under lock
    with pytest.raises(ValueError):
        check_output_path(Path("C:/Windows/Temp/evil.png") if os.name == "nt" else Path("/tmp/evil.png"))
    # inside workspace dir is fine
    check_output_path(ws.dir / "browser" / "screenshots" / "ok.png")


def test_denied_output_path_allowed_standalone(monkeypatch):
    from agents_workspace import Host
    host = Host.from_env()
    host.create("alpha", label="alpha")
    monkeypatch.setenv("AGENTS_WORKSPACE", "alpha")
    for k in ("AGENTS_WORKDIR_LOCK", "AGENTS_PERSONA"):
        monkeypatch.delenv(k, raising=False)
    from agents_browser.cdp import check_output_path
    check_output_path(host.secrets / "fine-standalone.txt")  # no raise outside turns


def test_record_stop_denied_path(monkeypatch):
    import asyncio
    from agents_workspace import Host
    host = Host.from_env()
    host.create("alpha", label="alpha")
    monkeypatch.setenv("AGENTS_WORKSPACE", "alpha")
    monkeypatch.setenv("AGENTS_PERSONA", "agent-x")
    from agents_browser.cdp import CDPClient
    c = CDPClient()
    c._recording_active = True
    c._recording_frames = ["/9j/4AAQSkZJRg=="]
    c._recording_listener = None
    out = asyncio.run(c.record_stop(path=str(host.secrets / "rec.mp4")))
    assert "refused" in out


def test_image_block_wire_contract():
    """Wave-24 (agents-browser#14): Image returns must serialize into base64
    MCP image blocks through whatever server backend is active — the contract
    screenshot-image returns rely on."""
    import base64
    from agents_browser.mcp_server import mcp, Image

    def fake_shot() -> "Image":
        return Image(data=b"\x89PNG-wave24", format="png")

    mcp.add_tool(fake_shot, name="wave24_fake_shot")
    if hasattr(mcp, "handle"):
        res = mcp.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "wave24_fake_shot", "arguments": {}},
        })
        block = res["result"]["content"][0]
        assert block["type"] == "image"
        assert block["mimeType"] == "image/png"
        assert base64.b64decode(block["data"]) == b"\x89PNG-wave24"
    else:
        pytest.skip("SDK path serializes Image internally — shim contract test only")


def test_artifact_envelope_metadata(tmp_path):
    import hashlib
    from agents_browser.artifacts import ARTIFACT_MARKER, artifact_kind, format_artifact_envelope

    payload_bytes = b"artifact-test"
    path = tmp_path / "shot.png"
    path.write_bytes(payload_bytes)

    line = format_artifact_envelope(path)
    assert line.startswith(ARTIFACT_MARKER + " ")
    payload = json.loads(line[len(ARTIFACT_MARKER) + 1:])
    assert payload["path"] == str(path.resolve())
    assert payload["name"] == "shot.png"
    assert payload["mime"] == "image/png"
    assert payload["kind"] == "image"
    assert payload["size"] == len(payload_bytes)
    assert payload["sha256"] == hashlib.sha256(payload_bytes).hexdigest()
    assert artifact_kind("video/mp4") == "video"
    assert artifact_kind("application/pdf") == "pdf"
    assert artifact_kind("application/octet-stream") == "file"


def _cli_payload(capsys):
    out = capsys.readouterr().out.strip().splitlines()
    assert out
    marker = out[-1]
    assert marker.startswith("__AGENTS_ARTIFACT__ ")
    assert not any("base64" in line.lower() for line in out)
    return json.loads(marker[len("__AGENTS_ARTIFACT__ "):]), out


def test_cli_screenshot_emits_artifact_envelope(monkeypatch, tmp_path, capsys):
    import base64
    import agents_browser.cdp as cdp_mod
    import agents_browser.updates as updates_mod
    from agents_browser.__main__ import main

    png_bytes = b"\x89PNG\r\n\x1a\nwave25"

    class FakeCDP:
        def __init__(self, *args, **kwargs):
            self._light_mode = False

        async def screenshot(self, full_page=False):
            return base64.b64encode(png_bytes).decode("ascii")

        async def close_ws(self):
            return None

    monkeypatch.setattr(cdp_mod, "CDPClient", FakeCDP)
    monkeypatch.setattr(updates_mod, "check_for_updates", lambda *a, **kw: None)
    target = tmp_path / "cli-shot.png"

    main(["screenshot", "--out", str(target)])
    payload, lines = _cli_payload(capsys)

    assert target.read_bytes() == png_bytes
    assert lines[0] == f"Screenshot saved: {target.resolve()}"
    assert payload["path"] == str(target.resolve())
    assert payload["mime"] == "image/png"
    assert payload["kind"] == "image"
    assert payload["size"] == len(png_bytes)
    assert len(payload["sha256"]) == 64


def test_cli_download_pdf_record_emit_artifact_envelopes(monkeypatch, tmp_path, capsys):
    import agents_browser.cdp as cdp_mod
    import agents_browser.updates as updates_mod
    from agents_browser.__main__ import main

    download_path = tmp_path / "file.txt"
    download_path.write_bytes(b"download")
    pdf_path = tmp_path / "doc.pdf"
    pdf_path.write_bytes(b"%PDF-wave25")
    record_path = tmp_path / "rec.mp4"
    record_path.write_bytes(b"mp4")

    class FakeCDP:
        def __init__(self, *args, **kwargs):
            self._light_mode = False

        async def download(self, ref_or_url="", dest_path=""):
            return (
                "Download completed successfully.\n"
                f"- File: {download_path.name}\n"
                f"- Path: {download_path.resolve()}\n"
                "- Size: 8 bytes\n"
                "- Source: https://example.test/file.txt"
            )

        async def extract_pdf(self, url_or_ref="", save_path="", max_pages=20):
            return (
                f"# PDF Extracted: {pdf_path.name}\n"
                f"- **Path**: {pdf_path.resolve()}\n"
                "- **Pages**: 1\n"
                "- **Size**: 11 bytes"
            )

        async def record(self, duration_sec=5.0, fps=15, path=""):
            return f"Screen recording saved: {record_path.resolve()} (12 frames, {record_path.stat().st_size} bytes)"

        async def close_ws(self):
            return None

    monkeypatch.setattr(cdp_mod, "CDPClient", FakeCDP)
    monkeypatch.setattr(updates_mod, "check_for_updates", lambda *a, **kw: None)

    main(["download", "https://example.test/file.txt"])
    payload, _lines = _cli_payload(capsys)
    assert payload["path"] == str(download_path.resolve())
    assert payload["mime"] == "text/plain"
    assert payload["kind"] == "file"
    assert payload["size"] == 8

    main(["extract-pdf"])
    payload, _lines = _cli_payload(capsys)
    assert payload["path"] == str(pdf_path.resolve())
    assert payload["mime"] == "application/pdf"
    assert payload["kind"] == "pdf"

    main(["record", "--duration", "0.1"])
    payload, _lines = _cli_payload(capsys)
    assert payload["path"] == str(record_path.resolve())
    assert payload["mime"] == "video/mp4"
    assert payload["kind"] == "video"


def test_mcp_browser_screenshot_returns_text_and_native_image(monkeypatch, tmp_path):
    import asyncio
    import base64
    from agents_browser import mcp_server

    png_bytes = b"\x89PNG\r\n\x1a\nnative"

    class FakeClient:
        async def screenshot(self, full_page=False):
            return base64.b64encode(png_bytes).decode("ascii")

    monkeypatch.setattr(mcp_server, "_client", FakeClient())
    target = tmp_path / "native-shot.png"
    result = asyncio.run(mcp_server.browser_screenshot(path=str(target)))

    assert isinstance(result, list)
    assert len(result) == 2
    text, image = result
    assert isinstance(text, str)
    assert text.startswith(f"Screenshot saved: {target}")
    assert "artifact:" in text
    assert '"kind":"image"' in text
    assert len(text) < 1500
    assert base64.b64encode(png_bytes).decode("ascii") not in text
    assert getattr(image, "data", None) == png_bytes
    assert target.read_bytes() == png_bytes


def test_mcp_browser_screenshot_wire_image_block(monkeypatch, tmp_path):
    import base64
    from agents_browser import mcp_server

    if not hasattr(mcp_server.mcp, "handle"):
        return

    png_bytes = b"\x89PNG\r\n\x1a\nwire"

    class FakeClient:
        async def screenshot(self, full_page=False):
            return base64.b64encode(png_bytes).decode("ascii")

    monkeypatch.setattr(mcp_server, "_client", FakeClient())
    monkeypatch.setattr(mcp_server, "_rules_delivered_in_process", True)
    target = tmp_path / "wire-shot.png"
    response = mcp_server.mcp.handle({
        "jsonrpc": "2.0",
        "id": 25,
        "method": "tools/call",
        "params": {"name": "browser_screenshot", "arguments": {"path": str(target)}},
    })

    blocks = response["result"]["content"]
    assert response["result"]["isError"] is False
    assert [block["type"] for block in blocks] == ["text", "image"]
    assert "Screenshot saved:" in blocks[0]["text"]
    assert len(blocks[0]["text"]) < 1800
    assert blocks[1]["mimeType"] == "image/png"
    assert base64.b64decode(blocks[1]["data"]) == png_bytes


def test_lite_empty_snapshot_retries_unblocked_exactly_once(monkeypatch, tmp_path):
    import asyncio
    from agents_browser.cdp import CDPClient

    empty = {"title": "T", "url": "https://example.test/", "headings": [], "interactive": [], "textSnippet": ""}
    filled = dict(empty, interactive=["[@1] Button: \"Go\""])

    class FakeSnapshotClient(CDPClient):
        def __init__(self, responses):
            super().__init__(user_data_dir=str(tmp_path / "host" / "browser" / "profiles" / "snapshot"))
            self._light_mode = True
            self._lite = True
            self.responses = list(responses)
            self.evaluate_count = 0
            self.reload_count = 0
            self.apply_count = 0

        async def auto_dismiss_consent(self):
            return None

        async def evaluate(self, script):
            self.evaluate_count += 1
            return self.responses.pop(0)

        async def call(self, method, params=None):
            if method == "Page.reload":
                self.reload_count += 1
            return {}

        async def _apply_blocked_urls(self):
            self.apply_count += 1

    client = FakeSnapshotClient([empty, filled])
    out = asyncio.run(client.snapshot())
    assert "[@1] Button" in out
    assert client.evaluate_count == 2
    assert client.reload_count == 1
    assert client._lite is False

    client_empty = FakeSnapshotClient([empty, dict(empty)])
    asyncio.run(client_empty.snapshot())
    assert client_empty.evaluate_count == 2
    assert client_empty.reload_count == 1
    assert client_empty._lite is True


def test_lite_fetch_intercepts_extensionless_media_by_resource_type(tmp_path):
    import asyncio
    from agents_browser.cdp import CDPClient

    class FakeCallClient(CDPClient):
        def __init__(self):
            super().__init__(user_data_dir=str(tmp_path / "host" / "browser" / "profiles" / "fetch"))
            self.calls = []

        async def call(self, method, params=None):
            self.calls.append((method, params or {}))
            return {}

    async def run():
        client = FakeCallClient()
        client._lite = True
        await client._apply_blocked_urls()

        enable = next(params for method, params in client.calls if method == "Fetch.enable")
        resource_types = {p.get("resourceType") for p in enable["patterns"]}
        assert resource_types == {"Image", "Font", "Media"}

        client._dispatch_event("Fetch.requestPaused", {"requestId": "media-1"})
        await asyncio.sleep(0)
        assert ("Fetch.failRequest", {"requestId": "media-1", "errorReason": "BlockedByClient"}) in client.calls

        client._lite = False
        await client._apply_blocked_urls()
        assert any(method == "Fetch.disable" for method, _params in client.calls)

    asyncio.run(run())


def test_mcp_browser_screenshot_omits_native_image_above_5mib(monkeypatch, tmp_path):
    import asyncio
    import base64
    from agents_browser import mcp_server

    png_bytes = b"\x89PNG\r\n\x1a\n" + (b"x" * (5 * 1024 * 1024))

    class FakeClient:
        async def screenshot(self, full_page=False):
            return base64.b64encode(png_bytes).decode("ascii")

    monkeypatch.setattr(mcp_server, "_client", FakeClient())
    target = tmp_path / "large-shot.png"
    result = asyncio.run(mcp_server.browser_screenshot(path=str(target)))
    assert isinstance(result, str)
    assert result.startswith(f"Screenshot saved: {target}")
    assert "artifact:" in result


def test_artifact_sha256_omitted_above_25mib(tmp_path):
    from agents_browser.artifacts import artifact_metadata

    path = tmp_path / "large.bin"
    with path.open("wb") as fh:
        fh.seek(26 * 1024 * 1024)
        fh.write(b"x")
    meta = artifact_metadata(path)
    assert meta["size"] > 25 * 1024 * 1024
    assert meta["sha256"] == ""
