"""설정 초기화… (HanginIs family UI): put the console's saved preferences back to their defaults.

An explicit allowlist. Only preference files the console itself writes are removed, so the defaults in
config.yaml / config.local.yaml apply again. Never touched: the current work, the selected project, mission and
run records (data/director.db, runs/), replay data, worktrees, config*.yaml (the user's own files), and secrets
(data/solomon-bridge.token, each AI CLI's login). The pipeline and AI-call logic are not involved.
"""
from core import env_utils, role_settings

# What the confirmation dialog lists, in this order. `scope` says who resets it: the server (files below),
# the web console (localStorage keys) or the macOS shell (window frame).
RESET_ITEMS = (
    {'key': 'roles', 'scope': 'server', 'label': 'AI 역할 배정 (HEAD · BUILDER · REVIEWER)',
     'default': 'config.yaml 기본 배정'},
    {'key': 'antigravity', 'scope': 'server', 'label': 'Antigravity 스위치',
     'default': '설정 파일 값 (기본: 꺼짐)'},
    {'key': 'workshop-mode', 'scope': 'web', 'label': '작업실 보기 모드 (일반 / TRIAD)',
     'default': '일반'},
    {'key': 'window', 'scope': 'app', 'label': '앱 창 크기 · 위치',
     'default': '화면 가운데 기본 크기'},
)
WEB_STORAGE_KEYS = ('director-dashboard-mode', 'hanginis:theme')

KEPT = ('지금 작업 (입력 중인 지시문 · 다시보기)', '선택한 프로젝트 폴더', '미션 · 실행 기록과 다시보기 데이터',
        '작업본 (.director_worktrees)', 'config.yaml · config.local.yaml', '연결 토큰 · 각 AI 로그인 정보')


def reset_files():
    """The preference files the reset removes (absent ones are skipped)."""
    return (role_settings.PATH, env_utils.ANTIGRAVITY_SWITCH)


def reset_settings(load_config):
    """Remove the saved role choice and the Antigravity switch; return what applies now.

    `load_config` is director.load_config (passed in so tests and the server use the same loader)."""
    removed = []
    with role_settings.LOCK:
        for path in reset_files():
            if path.exists():
                path.unlink()
                removed.append(path.name)
    return {'removed': removed, 'roles': role_settings.current(load_config()),
            'antigravity': role_settings.three_ai()}
