# AGENTS.md — AI Dev Director

## HanginIs 패밀리 UI 규약

이 앱은 HanginIs 앱 패밀리의 공통 UI 문법을 따르되, 앱 고유의 개성은 유지한다.

- **앱 정체성 (보존 대상)**
  - 공식 앱 이름: `AI Dev Director` (영문 공식명. 창 제목·앱 메뉴·정보 창·웹 `<title>`에 그대로 쓴다). 번들 식별자 `is.hanginis.ai-dev-director`는 바꾸지 않는다.
  - 유형: `상주형·대시보드` (WKWebView 콘솔 + 로컬 Python 서버)
  - 표면 프리셋 / 테마: `stage`, **다크 전용**(결정 6 A안). `<html data-surface="stage">`만 쓰고 `data-theme="light"`·라이트 전환 버튼·`⌥⌘T` 메뉴를 만들지 않는다. OS가 라이트여도 Swift 셸(`NSApp.appearance = .darkAqua`)과 웹 콘솔 모두 다크로 시작한다.
  - 포인트 색: 앱 단일 포인트 색 없음. **3 AI 시그니처 네온**은 그대로 둔다: Claude `#ff8a5c` · Codex `#3df2c0` · Antigravity `#6aa5ff` (`--claude`/`--codex`/`--agy`). 시맨틱 상태색 `--hi-status-*`는 덮어쓰지 않는다.
  - 살릴 고유 화면/컨트롤: WebGL TRINITY 3단 글래스 스테이지(`console/trinity.js`), 5단계 파이프라인(계획→구현→테스트→검수→판단), 다시보기, AI별 토큰 작업량 패널, 작업실(원본 대시보드 iframe).
- **토큰 · 테마**
  - 중립 배경·표면·글자·경계선·간격·모서리·상태색은 `console/hanginis-tokens.css`(원본: `HanginIs/shared/ui/hanginis-tokens.css`, `sync-tokens.sh`로만 동기화, 직접 수정 금지)의 `--hi-*` 토큰을 쓰고, 컴포넌트 CSS에 새 hex 중립색을 하드코딩하지 않는다.
  - 네온·WebGL 연출 색(`trinity.js`의 셰이더 색, 스테이지 캔버스 `--stage-canvas`, 네온 글로우)은 토큰으로 바꾸지 않는다.
  - 원본 대시보드(`dashboard_server.py`, 8080 고정본)는 수정하지 않는다. 작업실·`/classic`에서는 `console.css`와 `classic_page()`가 토큰을 덧씌운다.
- **언어 · 버튼 명칭**
  - UI 기본 언어는 한국어(안내/오류는 간결한 해요체, 버튼은 명사/동사형). 고유명사(`Claude`, `Codex`, `Antigravity`, `HEAD`, `BUILDER`, `REVIEWER`, `TRINITY`, `TRIAD`)·파일 확장자만 영어를 쓴다.
  - 공용 버튼 명칭을 지킨다: `폴더 열기…`, `작업 취소`, `작업 비우기`, `설정 초기화…`, `정보`, `닫기`, `취소`.
- **클리어 두 기능**
  - `작업 비우기`(`⇧⌘⌫`): 입력 중인 지시문·대화 기록 펼침·역할 메뉴·다시보기·작업량 탭 선택·오류 배너를 처음 상태로. 파이프라인(미션·TRIAD 연구)이 실행 중이거나 비울 것이 없으면 비활성. 보내지 않은 지시문이 있을 때만 확인 창. 토스트 `작업을 비웠습니다`(3.0초). 프로젝트 파일·미션 기록·다시보기 기록·작업본은 지우지 않는다.
  - `설정 초기화…`(단축키 없음): 앱 메뉴와 하단 상태 바 `정보` 옆에만 둔다(주 실행 버튼 `보내기` 근처 금지). 항상 확인 창에 되돌아갈 항목을 보여 준다. 대상은 `core/ui_settings.py`의 allowlist(역할 배정, Antigravity 스위치, 작업실 보기 모드, 창 크기·위치)만. 지금 작업, 프로젝트 폴더, 미션·실행 기록(`data/director.db`, `runs/`), 다시보기 데이터, 작업본, `config*.yaml`, 비밀값(`data/solomon-bridge.token`, 각 AI CLI 로그인 정보)은 건드리지 않는다. 토스트 `설정을 기본값으로 되돌렸습니다`(3.0초).
- **상태 · 오류 · 피드백**
  - 작업 상태는 4종(`idle` 회색, `busy` 앰버, `ok` 초록, `error` 빨강)으로 하단 34px 상태 바에 텍스트와 함께 표시한다.
  - 오류·검증 실패는 인라인 배너(`#shell-error`, `role="alert"`)로 표시하고 토스트로만 사라지게 두지 않는다. 문구는 `무엇이 → 왜 → 어떻게` 순(`HanginIs.showError`), 기술 상세는 `자세히 보기`에 둔다.
  - 토스트는 가벼운 완료 확인에만 쓰며 지속 시간은 성공 `3.0초`, 주의 `4.5초`.
- **단축키 · 수치 · 하단 바**
  - 프로젝트 폴더 열기 `⌘O`, 콘솔 다시 연결 `⌘R`, 보내기(주 실행) `↩`/`⌘↩`, 닫기 `Esc`, 작업 비우기 `⇧⌘⌫`, 창 닫기 `⌘W`, 종료 `⌘Q`. 테마 전환 단축키는 없다.
  - 토큰 수·시간·카운터에는 `tabular-nums`를 적용한다.
  - 하단 상태 바(높이 `34px`)에 상태·버전·`설정 초기화…`·`정보`를 두고, `정보` 창은 표준 크레딧(`Created by HanginIs, 2026.`)과 원본 포크 표기(DAVZD ai-dev-director, MIT)를 함께 보여 준다.
- **변경 금지**
  - 파이프라인 실행·AI 호출 로직(`core/`, `agents/`, `director.py`의 미션·역할·검증 흐름)은 UI 작업에서 바꾸지 않는다. UI 테스트에서도 실제 AI CLI나 외부 서비스를 부르지 않는다.
