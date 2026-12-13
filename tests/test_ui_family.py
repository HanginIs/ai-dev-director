"""HanginIs family UI (2026-11-29): dark-only stage tokens, status bar, 작업 비우기 / 설정 초기화…, About, menus.

No AI CLI or outside service is called: the reset runs against files in tmp_path and an in-process server."""
import http.client
import json
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONSOLE = ROOT / 'console'
SHARED_TOKENS = ROOT.parents[1] / 'src' / 'HanginIs' / 'shared' / 'ui' / 'hanginis-tokens.css'


def text(name):
    return (CONSOLE / name).read_text(encoding='utf-8')


def test_tokens_are_a_byte_copy_of_the_shared_file():
    local = (CONSOLE / 'hanginis-tokens.css').read_bytes()
    assert b'[data-surface="stage"]' in local and b'--hi-status-ok' in local
    for candidate in (SHARED_TOKENS, Path('/Users/hanginis/Work/src/HanginIs/shared/ui/hanginis-tokens.css')):
        if candidate.exists():
            assert candidate.read_bytes() == local
            return
    pytest.skip('shared HanginIs token source not on this machine')


def test_console_is_dark_only_stage():
    html = text('index.html')
    assert '<html lang="ko" data-surface="stage">' in html and 'data-theme' not in html
    assert html.index('/hanginis-tokens.css') < html.index('/stage.css')
    assert html.index('/family.js') < html.index('/stage.js')         # window.HanginIs exists before the stage runs
    family = text('family.js')
    assert "root.dataset.surface='stage';root.removeAttribute('data-theme')" in family
    for name in ('index.html', 'stage.css', 'console.css', 'family.js', 'stage.js', 'console.js'):
        body = text(name)
        assert 'data-theme="light"' not in body and "theme','light'" not in body, name
        assert '⌥⌘T' not in body and '테마' not in body, name           # no light switch, no theme menu


def test_ai_neons_and_webgl_colours_are_kept():
    css = text('stage.css')
    assert '--claude:#ff8a5c;--codex:#3df2c0;--agy:#6aa5ff;' in css
    assert '--stage-canvas:#04060c' in css
    js = text('stage.js')
    assert "css:'#ff8a5c'" in js and "css:'#3df2c0'" in js and "css:'#6aa5ff'" in js


def test_stage_and_workshop_neutrals_use_hi_tokens():
    css = text('stage.css')
    root = css[css.index(':root{'):css.index('}', css.index(':root{'))]
    for token in ('--text:var(--hi-ink)', '--muted:var(--hi-ink-muted)', '--faint:var(--hi-ink-subtle)',
                  '--ok:var(--hi-status-ok)', '--bad:var(--hi-status-error)', '--warn:var(--hi-status-warn)',
                  '--line:var(--hi-line)', '--body:var(--hi-font-sans)'):
        assert token in root, token
    console = text('console.css')
    assert '--bg:var(--hi-bg);--panel:var(--hi-surface);' in console
    assert not re.findall(r'#[0-9a-fA-F]{3,8}\b', console)                # every neutral of the workshop is a token
    # what is left in the stage CSS is the show: neon glows, the LIVE chip, the WebGL backdrop, text shadows
    left = set(re.findall(r'#[0-9a-fA-F]{3,8}\b', css))
    assert left <= {'#fff', '#000', '#04060c', '#ff8a5c', '#3df2c0', '#6aa5ff', '#9fb4d8', '#ffd9a8', '#dbe9ff',
                    '#6aa5ff99', '#6aa5ff2b', '#ff5d6c88', '#ff3b4f22', '#ff4558', '#ff455888', '#ff455800'}, left


def test_one_filled_primary_button_per_view():
    css = text('stage.css')
    assert '.delivery-actions button:first-child{background:transparent;' in css   # 보내기 stays the only filled one


def test_status_bar_about_and_dialogs_are_present():
    html = text('index.html')
    for marker in ('id="statusbar" class="hi-statusbar"', 'id="status-dot" class="hi-status-dot"', 'role="status"',
                   'id="btn-reset-settings"', '>설정 초기화…<', 'id="btn-about"', '>정보<', 'id="btn-clear"',
                   '>작업 비우기<', '>작업 취소<', 'id="clear-dialog"', 'id="reset-dialog"', 'id="about-dialog"',
                   'Created by HanginIs, 2026.', 'Built with Codex, Claude Code and Antigravity, with assistance from ChatGPT and Claude.',
                   'class="hi-alert hi-alert-error" role="alert"', '<title>AI Dev Director</title>'):
        assert marker in html, marker
    # 설정 초기화… sits with 정보 in the status bar, far from the primary 보내기 in the composer
    bar = html[html.index('id="statusbar"'):html.index('</footer>', html.index('id="statusbar"'))]
    assert 'btn-reset-settings' in bar and 'chat-send' not in bar
    assert '프로젝트 파일, 미션 · 실행 기록, 다시보기 기록, 작업본, 저장된 설정은 지우지 않습니다.' in html


def test_version_shown_matches_the_app_bundle():
    script = (ROOT / 'script' / 'build_and_run.sh').read_text(encoding='utf-8')
    version = re.search(r"'CFBundleShortVersionString':'([^']+)'", script).group(1)
    html = text('index.html')
    assert 'v' + version + '<' in html and '버전 ' + version + '<' in html
    assert "'CFBundleIdentifier':'is.hanginis.ai-dev-director'" in script            # bundle id never changes
    assert "'CFBundleName':'AI Dev Director'" in script and "'CFBundleDisplayName':'AI Dev Director'" in script


def test_family_feedback_rules():
    js = text('family.js')
    assert "kind==='warn'?4500:3000" in js                                           # toast 3.0 s / 4.5 s
    assert "toast('작업을 비웠습니다')" in js and "toast('설정을 기본값으로 되돌렸습니다')" in js
    assert '자세히 보기' in js                                                       # 3-part banner keeps the detail
    called = set(re.findall(r"fetch\('(/[a-z/_]+)", js))
    assert called == {'/ops/roles', '/ops/settings/reset'}                            # the only write is the reset
    assert js.count("method:'POST'") == 1
    # 작업 비우기: off while a pipeline runs or when nothing can be cleared; asks only with an unsent instruction
    assert 'function canClear(){return !running()&&hasClearable();}' in js
    assert "if(draft()){openDialog('clear-dialog');return true;}" in js


def test_reset_dialog_lists_exactly_the_allowlist():
    from core.ui_settings import RESET_ITEMS
    html = text('index.html')
    keys = re.findall(r'<li data-key="([a-z-]+)"', html[html.index('id="reset-items"'):])
    assert keys == [item['key'] for item in RESET_ITEMS]
    for item in RESET_ITEMS:
        assert item['label'] in html


def _seed(tmp_path, monkeypatch):
    from core import env_utils, role_settings
    data = tmp_path / 'data'; data.mkdir()
    roles = data / 'role_settings.json'; roles.write_text('{"head":"claude","builder":"openai","reviewer":"antigravity"}', encoding='utf-8')
    switch = data / 'antigravity.json'; switch.write_text('{"enabled": true}', encoding='utf-8')
    kept = [data / 'director.db', data / 'solomon-bridge.token', tmp_path / 'config.local.yaml', data / 'missions' / 'm.json']
    kept[-1].parent.mkdir()
    for path in kept:
        path.write_text('keep', encoding='utf-8')
    monkeypatch.setattr(role_settings, 'PATH', roles)
    monkeypatch.setattr(env_utils, 'ANTIGRAVITY_SWITCH', switch)
    return roles, switch, kept


def _config():
    return {'head': {'provider': 'openai'}, 'builder': {'provider': 'openai'}, 'reviewer': {'provider': 'claude'}}


def test_reset_removes_only_the_saved_preferences(tmp_path, monkeypatch):
    from core.ui_settings import reset_settings
    roles, switch, kept = _seed(tmp_path, monkeypatch)
    out = reset_settings(_config)
    assert sorted(out['removed']) == ['antigravity.json', 'role_settings.json']
    assert not roles.exists() and not switch.exists()
    assert all(path.read_text(encoding='utf-8') == 'keep' for path in kept)           # records, config, connection key
    assert out['roles'] == {'head': 'openai', 'builder': 'openai', 'reviewer': 'claude'}
    assert reset_settings(_config)['removed'] == []                                   # a second reset is harmless


@pytest.fixture
def http_server():
    from dashboard_server import DashboardServer
    from companion_server import CompanionHandler
    server = DashboardServer(('127.0.0.1', 0), CompanionHandler)
    server.bridge_token = 'test-token'
    server.bridge = SimpleNamespace(submit=lambda p: {'status': 'submitted'}, list=lambda: [])
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    yield server
    server.shutdown(); server.server_close(); thread.join(timeout=2)


def request(server, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    response = conn.getresponse(); data = response.read(); code = response.status
    csp = response.getheader('Content-Security-Policy')
    conn.close(); return code, data, csp


def test_reset_endpoint_needs_the_session_and_keeps_everything_else(http_server, tmp_path, monkeypatch):
    roles, switch, kept = _seed(tmp_path, monkeypatch)
    assert request(http_server, 'POST', '/ops/settings/reset', '{}', {'Content-Type': 'application/json'})[0] == 403
    assert roles.exists() and switch.exists()
    auth = {'Content-Type': 'application/json', 'X-Solomon-Bridge': 'test-token'}
    assert request(http_server, 'POST', '/ops/settings/reset', 'x=1', dict(auth, **{'Content-Type': 'text/plain'}))[0] == 400
    code, body, _ = request(http_server, 'POST', '/ops/settings/reset', '{}', auth)
    out = json.loads(body)
    assert code == 200 and out['message'] == '설정을 기본값으로 되돌렸습니다'
    assert not roles.exists() and not switch.exists()
    assert all(path.read_text(encoding='utf-8') == 'keep' for path in kept)


def test_family_files_are_served_with_the_strict_csp(http_server):
    for path, marker in (('/hanginis-tokens.css', '--hi-bg'), ('/family.js', 'HanginIsFamily')):
        code, body, csp = request(http_server, 'GET', path)
        assert code == 200 and marker.encode() in body and "default-src 'self'" in csp, path


def test_classic_page_gets_the_stage_tokens():
    from companion_server import classic_page
    page = classic_page('<!DOCTYPE html>\n<html>\n<head><style>:root{--bg:#121317}</style></head><body><div id="hdr"></div></body></html>')
    assert '<html lang="ko" data-surface="stage">' in page
    assert page.index('<style>:root{--bg:#121317}') < page.index('href="/hanginis-tokens.css"') < page.index('</head>')
    assert '--bg:var(--hi-bg)' in page and 'id="back-to-stage"' in page


def test_macos_shell_is_dark_only_with_standard_menus():
    app = (ROOT / 'macos' / 'Sources' / 'DirectorApp' / 'main.swift').read_text(encoding='utf-8')
    assert 'NSApp.appearance = NSAppearance(named: .darkAqua)' in app
    assert 'window.backgroundColor = DirectorApp.stageBackground' in app
    assert 'withTitle: "설정 초기화…", action: #selector(resetSettings), keyEquivalent: ""' in app      # no shortcut
    assert 'withTitle: "작업 비우기", action: #selector(clearWorkspace), keyEquivalent: String(UnicodeScalar(NSBackspaceCharacter)!)' in app
    assert 'clear.keyEquivalentModifierMask = [.command, .shift]' in app                            # ⇧⌘⌫
    assert 'withTitle: "프로젝트 폴더 열기…", action: #selector(selectProject), keyEquivalent: "o"' in app
    assert 'withTitle: "콘솔 다시 연결", action: #selector(reconnect), keyEquivalent: "r"' in app
    assert '.aqua' not in app and '테마' not in app                                                  # never light
    assert 'Created by HanginIs, 2026.' in app


def test_menu_shortcuts_are_unique():
    app = (ROOT / 'macos' / 'Sources' / 'DirectorApp' / 'main.swift').read_text(encoding='utf-8')
    keys = re.findall(r'keyEquivalent: "([^"]+)"', app)
    assert len(keys) == len(set(keys)), keys


def test_native_startup_cover_precedes_first_window_and_waits_for_webkit_paint():
    app = (ROOT / 'macos' / 'Sources' / 'DirectorApp' / 'main.swift').read_text(encoding='utf-8')
    assert app.index('addSubview(web)') < app.index('addSubview(loadingCover)') < app.index('window.makeKeyAndOrderFront')
    assert 'loadingCover.layer?.backgroundColor = DirectorApp.stageBackground.cgColor' in app
    assert 'loadingCover.autoresizingMask = [.width, .height]' in app
    assert 'loadingCover.addSubview(status)' in app
    reconnect = app.split('@objc func reconnect()', 1)[1].split('func bridgeToken()', 1)[0]
    assert reconnect.index('loadingCover.isHidden = false') < reconnect.index('probe(')
    finish = app.split('didFinish navigation:', 1)[1].split('didFailProvisionalNavigation', 1)[0]
    assert finish.count('requestAnimationFrame(') == 2 and 'setTimeout(' in finish
    assert finish.index('requestAnimationFrame(') < finish.index('self.openingNavigation === navigation')
    assert finish.index('self.openingNavigation === navigation') < finish.index('loadingCover.isHidden = true')
    assert app.count('loadingCover.isHidden = true') == 1
