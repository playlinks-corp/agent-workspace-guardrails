# Changelog

Semantic Versioning을 따른다.

## Unreleased

## 0.3.1 — 2026-12-29

번들에는 새 버전이 나왔다고 알려 주는 장치가 없었다. hook, lint, `verify`는 lock과
설치된 파일이 일치하는지만 보므로, 누가 말해 주지 않으면 프로젝트는 이전 버전에
머문다. 이 릴리스는 새 버전이 있음을 알리고, 올릴지는 그 프로젝트에서 판단하게
한다.

### 추가

- **새 버전 알림** (`payload/managed/version_notice.py`). 이 기기의 installer가
  설치한 가장 높은 버전과 lock `source`의 최신 `vX.Y.Z` tag 중 높은 쪽이 고정된
  버전보다 높으면 세 곳에서 알린다: 세션 시작(`startup`, `clear`)의 한 줄, lint
  경고 W15, `maintain.py --check`의 한 행. 아무것도 막지 않고 스스로 업데이트하지
  않는다.
- **`source` 조회**. `https://` 주소만, 하루 한 번, hook이 기다리지 않는 별도
  프로세스가 `git ls-remote`로 조회한다. 그래서 알림은 한 세션 늦을 수 있다. SSH
  주소에는 접속하지 않는다.
- **`guardrails verify --latest`**. 그 자리에서 조회한 뒤 평소의 `verify`를 실행한다.
  종료 코드 1은 `verify` 오류이며 버전이 뒤처졌다는 뜻이 아니다.
- **끄는 방법**. lock에 `skipVersion`을 적으면 그 버전까지 조용하고,
  `AGENT_GUARDRAILS_NO_UPDATE_CHECK`나 `CI` 환경변수를 설정하면 기능 전체가 꺼진다.
- skill에 "Reviewing a newer version" 절을 추가했다. 사용법과 제한은 사용자 가이드
  9.1~9.4에 있다.

### 바뀌지 않은 것

- 알릴 새 버전이 없으면 hook 출력은 0.3.0과 같다. 예산 기준과 알림 여유분 600자도
  그대로이며, 예산 알림과 함께 넣을 자리가 없으면 새 버전 줄을 뺀다.
- hook 정의와 Antigravity hook은 바꾸지 않았다. Antigravity 세션은 이 알림을 받지
  않는다.

### 업데이트 후 할 일

- 평소와 같은 옵션으로 `update`를 실행하고 `verify`로 확인한다. 추가 설정은 없다.
- 0.3.0 이하에는 이 기능이 없으므로 이번 업데이트는 직접 해야 한다.

### 검증

- `tests/test_version_notice.py`를 추가했다. 캐시 상태별 알림, 조회 실패, SSH 주소,
  끄는 방법, 0.3.0 hook과의 출력 비교, hook이 조회를 기다리지 않는 것을 확인한다.
- Windows에서는 실행하지 않았다. 별도 프로세스의 조회와 콘솔 창 숨김은 확인되지
  않은 상태다.
- Codex CLI 0.180.0은 hook을 백그라운드 프로세스에서 실행하므로, `codex` 명령에 준
  환경변수(끄는 변수, `XDG_CACHE_HOME`)가 hook에 전달되지 않는다. `skipVersion`은
  적용된다(사용자 가이드 9.3, 9.4).

## 0.3.0 — 2026-12-29

`.agents/` 기록은 쓰게 하는 규칙만 있고 줄이는 장치가 없어 계속 늘어난다. 특히
session-start 주입이 10,000자를 넘으면 Claude Code는 rules index 대신 짧은
미리보기만 전달하는데, 이를 알려 주는 검사가 없었다. 이 릴리스는 기록에 예산을
두고, 넘으면 알리고, 기계적인 정리를 명령 하나로 만든다.

### 추가

- **기록 예산 검사** (`payload/managed/record_budget.py`, `lint.py`). 주입 길이가
  9,400자를 넘으면 오류(E10)로 commit을 막는다. Claude Code 한도 10,000자에서
  알림용 여유분 600자를 뺀 값이다. 나머지는 경고다: 주입 길이 7,400자 초과(W9),
  주입 토큰 추정 4,800 초과(W10), 30일 넘은 닫힌 플랜과 handoff 합계 10개
  이상(W11), `plans/INDEX.md` 10,000자 초과(W12), 없는 파일을 가리키는 기록
  경로(W13), 30일 넘게 commit이 없는 진행 중 플랜(W14).
- **`maintain.py`** (`.agents/guardrails/maintain.py`). `--check`는 측정값을 표로
  출력하고, `--apply`는 오래된 닫힌 플랜과 handoff를 `archive/`로 옮기고 색인 행과
  경로를 고친 뒤 lint를 실행한다. 지우거나 문장을 고치거나 commit하지 않으며,
  15분 안에 바뀐 파일은 건너뛴다.
- **세션 시작 알림** (`payload/managed/hooks/session-start.py`). `startup`과
  `clear`에서 예산을 넘었을 때만 두 줄, `compact` 뒤에는 앞서 읽은 규칙과 플랜을
  다시 읽으라는 한 줄을 붙인다. 그 밖의 출력은 0.2.3과 같다. hook은 파일을 옮기지
  않으며 hook 정의도 바꾸지 않았다. Antigravity는 자체 hook을 쓰므로 알림을 받지
  않는다.
- skill에 "Records maintenance" 절을 추가했다. 판단이 필요한 정리의 순서와 기존
  프로젝트의 설정 방법을 담는다.

### 변경

- **`handoffs/LATEST.md`가 플랜을 가리킬 수 있다** (lint E3, `agents-block.md`,
  `rules/portable-strict.md`). 플랜의 `## Status`가 이미 결과를 담고 있으면
  handoff를 쓰지 않고 `Plan: <이름>.md`와 `Updated: YYYY-MM-DD`를 적는다. 기존
  `File:` 형식은 그대로 유효하고, 둘 다 있으면 `File:`을 읽는다.

### 스켈레톤 (create-only — 기존 소비자의 사본은 유지된다)

- `plans/INDEX.md`가 진행 중과 닫힘 두 섹션으로 나뉘고 섹션마다 표지를 갖는다.
  `plans/README.md`, `handoffs/README.md`, `memory/INDEX.md`의 설명도 맞췄다.

### 수정

- **checkout에서 설치하면 `__pycache__` 파일까지 managed 파일로 설치되던 문제**
  (`installer/guardrails.py`). Python을 실행한 적이 있는 checkout의 캐시가 함께
  복사되고 hash까지 기록됐다. 이제 `__pycache__`와 `.pyc`는 배포하지 않는다. 이전
  설치가 기록한 캐시는 update 때 drift로 보지 않고 제거한다.
- **Antigravity에서 규칙과 hook이 적용되지 않던 문제** (`rules/portable-strict.md`,
  `hooks.json`, `hooks/antigravity-pre-invocation.py`). 현재 `agy plugin validate`는
  `trigger`가 없는 규칙을 오류로, plugin 폴더 기준으로 찾을 수 없는 hook 명령을
  경고로 보고한다. 규칙에 `trigger: always_on`을 넣고 명령을 plugin 폴더 기준 상대
  경로로 바꿨다. validator와 테스트로만 확인했고 실제 세션에서는 확인하지 않았다.

### 업데이트 후 할 일

1. 평소와 같은 옵션으로 `update`를 실행하고 `verify`로 확인한다.
2. 기존 `plans/INDEX.md`에 표지 두 줄을 넣는다. 표 하나에 상태 열을 둔 색인은
   진행 중과 닫힘 섹션으로 먼저 나눈다(사용자 가이드 8.5). 표지가 없으면 플랜은
   보관되지 않고 W12와 W14를 건너뛴다.
3. `python3 .agents/guardrails/maintain.py --check`로 현재 값을 본다. **주입이
   9,400자를 넘는 프로젝트는 업데이트 직후부터 commit이 막히므로**
   `memory/INDEX.md`나 `handoffs/LATEST.md`를 먼저 줄인다.
4. 색인을 고친 지 15분이 지난 뒤 `--apply`를 실행하고, 이동(staged)과 경로
   수정(unstaged)을 함께 검토해 commit한다.
5. Codex에서는 `/hooks`에서 hook이 여전히 신뢰 상태인지 확인한다. 정의는 그대로지만
   script 내용만 바뀔 때의 동작은 확인하지 못했다.

### 검증

- `tests/test_record_budget.py`와 `tests/test_session_start.py`를 추가했다. 기준값,
  `--apply`의 이동과 경로 수정과 재실행, `source`별 hook 출력, 0.2.3 hook과의 출력
  비교를 확인한다. `tests/test_installer.py`에는 캐시 제외와 기존 캐시 제거 케이스를
  더했다.

## 0.2.3 — 2026-09-03

Claude Opus 5 / Fable 5 프롬프팅 가이드와 Claude Code 메모리 문서를 기준으로
관리 규칙을 리뷰한 결과를 반영한다. 낡은 패턴은 없었고, 부족한 것은 규칙이
실제로 세션에 도달하는 경로와 규칙의 이유였다.

### 수정

- **어댑터가 `AGENTS.md`를 import한다** (`installer/guardrails.py`
  `install_adapters`). Claude Code는 `CLAUDE.md`만 읽고 `AGENTS.md`는 스스로
  읽지 않는데, 0.2.x 어댑터는 "Read `AGENTS.md`" 문장만 갖고 있어 에이전트가
  그 문장을 따를 때만 규칙이 도달했다. 새 어댑터는 `@AGENTS.md` 한 줄로
  import하고(HTML 주석은 컨텍스트에서 제거되며, Gemini CLI도 `@./AGENTS.md`를
  확장한다), import를 확장하지 않는 도구를 위한 fallback 문장을 남긴다.
  `CLAUDE.md` 145 B, `GEMINI.md` 147 B로 기존 상한(200 B / 500 B) 안이다.

  **레거시 관리 어댑터는 update 때 재작성**된다. 내용이 이전 릴리스의 관리
  텍스트(`LEGACY_ADAPTERS`)와 정확히 같을 때만 — 생성기 소유 텍스트라 프로젝트
  내용이 없으므로 안전하다. **프로젝트가 직접 쓴 어댑터는 그대로 보존**한다
  (`compatible-existing`, 기존 크기 게이트 유지). 두 번째 install은 zero
  diff다.

- **lint 경고 W8** (`payload/managed/lint.py` `check_adapters`). `CLAUDE.md`가
  일반 파일인데 `@AGENTS.md` / `@./AGENTS.md` 줄이 없으면 Claude Code에 규칙이
  도달하지 않는다고 경고하고 import 또는 symlink를 권한다. symlink이거나
  import가 있으면 조용하다. 커스텀 어댑터는 프로젝트 소유이므로 오류가 아니라
  경고다. E7(크기 상한)은 그대로다.

### 규칙 텍스트

- `payload/agents-block.md`와 `rules/portable-strict.md`를 다시 썼다. 각 규칙에
  **이유**를 붙였고(왜 `AGENTS.md`가 정본인지, 왜 인덱스를 같은 변경에서
  갱신하는지, 왜 세션 노트를 만드는지), startup hook이 인덱스와 handoff를
  주입한다는 사실과 받지 못했을 때의 동작을 명시했다.
- **플랜 트리거를 구체화**했다. "span … a session"은 모호해 과도한 플랜
  게이트를 유발했다. 이제 사용자가 플랜을 요청할 때, 작업이 둘 이상의
  repository/layer에 걸칠 때, 되돌리기 어려운 단계(infra apply, data
  migration, deploy)가 있을 때만 durable plan을 쓰고, 단일 범위의 일반 변경은
  플랜이 필요 없다고 적었다.
- **산출물 길이 보정**: 플랜과 handoff는 다음 세션이 재개하는 데 필요한 만큼만
  쓰고 filler 섹션이나 요약 반복을 피하라고 명시했다.

### 스켈레톤 (create-only — 기존 소비자의 사본은 유지된다)

- `.agents/memory/constraints.md`가 공유 규칙을 반복하는 골격이 아니라,
  프로젝트 고유 제약(브랜치·리모트, 환경, 컨벤션)을 이유와 함께 적는 템플릿이
  됐다. 공유 규칙은 `AGENTS.md`에 이미 있으므로 훅이 강제할 수 없는 것만
  기록한다. `memory/INDEX.md`의 해당 줄도 같은 뜻으로 바꿨다.

### 문서

- README, user guide, architecture, skill의 어댑터 서술을 "`AGENTS.md`를
  import한다"로 맞췄다. 이 저장소 자체의 `CLAUDE.md`/`GEMINI.md`도 같은 형태로
  바꿨다.

### 검증

- `tests/test_installer.py`에 세 케이스 추가: 새 설치의 어댑터 내용·크기·zero
  diff, 0.2.2 관리 어댑터의 update 재작성(`managed` 기록), 커스텀 어댑터 보존
  (`compatible-existing`) + W8 경고. 기존 테스트는 변경 없이 통과한다.
- 릴리스 전 검증: `python3 -B -m unittest discover -s tests -v`,
  `scripts/validate.py`, `scripts/package_release.py --check`,
  `bash -n scripts/install.sh`, `compileall`, `claude plugin validate --strict`
  (plugin과 marketplace root).

## 0.2.2 — 2026-08-01

### 수정

- **multi-repo 모드에서 sibling repo 커밋이 전부 실패하던 문제** (`payload/
  managed/git-hooks/pre-commit`). 훅이 구조 lint를 `git rev-parse
  --show-toplevel` 기준으로 실행했는데, sibling repo에서 커밋하면 그 값이
  **sibling 루트**라 `.agents/guardrails/lint.py`가 없어
  `python3: can't open file …` 로 커밋이 중단됐다. 네이티브 훅
  (`.agents/hooks/pre-commit`)에 있던 존재 가드가 managed 포팅 때 누락된 것이
  원인이다. lint는 `.agents/`를 소유한 워크스페이스의 속성이므로 파일이 있을
  때만 실행하도록 되돌렸다. 시크릿 스캔은 이전에도, 지금도 모든 repo에서
  실행된다.

  네이티브 훅을 유지하는 `--adopt-compatible` 소비자에서는 드러나지 않던
  결함이라, 순수 managed + multi-repo 첫 소비자
  (`b2b/back-office/workspace`)에서 처음 노출됐다.

  회귀 테스트: `tests/test_parity.py::RealCommitParity::
  test_clean_commit_in_a_governed_sibling_repo_succeeds` — 수정을 되돌리면
  실패하는 것을 실측 확인했다.

- **같은 원인으로 sibling repo에서 Codex 커밋이 차단되던 문제** (`payload/
  managed/git-hooks/commit-msg`). 위와 동일한 뿌리인데 고치는 방향은 반대다.
  훅이 Codex trailer helper 경로를 `git rev-parse --show-toplevel` 기준으로
  잡아서, sibling에서 커밋하면 없는 파일을 실행하려다
  `commit-msg: active Codex model/effort could not be resolved.` 로 끝났다 —
  실제 원인(파일 없음)과 다른 진단이다.

  여기서는 lint처럼 건너뛸 수 없다. 건너뛰면 정작 에이전트가 커밋하는 repo에서
  커밋 attribution 강제가 조용히 사라진다. 그래서 네이티브 훅과
  `install-githooks.sh`가 하는 방식대로 helper를 **훅 자신의 위치**(`$0`)
  기준으로 해석하도록 바꿨다. 소유 프로젝트는 `core.hooksPath=.githooks`
  (상대), sibling은 `install-githooks.sh`가 넣는 절대 경로인데 양쪽 모두에서
  올바르게 해석된다. helper가 실제로 없으면 이제 그 사실을 정확히 보고하고
  복구 명령까지 안내한 뒤 fail-closed로 막는다.

  회귀 테스트: `tests/test_parity.py::RealCommitParity::
  test_codex_trailer_is_still_enforced_in_a_governed_sibling_repo` — 되돌리면
  실패하는 것을 실측 확인했다. 이 테스트는 sibling에서 trailer 불일치가 여전히
  **차단**되는지까지 확인하므로, 강제가 사라지는 회귀도 함께 잡는다.

- **릴리스 포인터가 문서에 남아 이전 버전을 가리키던 문제**
  (`scripts/release_pointers.py` 신설). `set_version.py`는 docstring이
  "every release-version surface"라고 적혀 있었지만 실제로는 `VERSION`과 플러그인
  manifest 3개만 갱신했고, `validate.py`의 version sync 검사도 같은 4개만 봤다.
  그래서 `README.md`는 `Current release: v0.2.1`, `docs/user-guide.md`는
  `git clone --branch v0.2.1`을 그대로 안내하고 있었다 — 버그 수정 릴리스를
  읽는 사람을 **그 버그가 있는 릴리스**로 보내는 상태였다. 일부 포인터
  (`user-guide` checksum·설치 경로, `maintainer-release` checksum)는 0.2.0부터
  밀려 있었으므로 한 번의 실수가 아니라 두 릴리스에 걸쳐 누적된 것이다.

  다운로드·체크아웃 가능한 실체를 가리키는 패턴만 대상으로 하고,
  `install.sh --version 0.2.0`처럼 플래그 사용법을 보여주는 예시는 건드리지
  않는다. `set_version.py`가 고치고 `validate.py`가 검사하며, 둘이 어긋날 수
  없도록 패턴 정의를 한 모듈에서 공유한다.

### 문서

- `docs/marketplaces.md`: Claude 마켓플레이스 레지스트리가 이름 키 전역이라
  공개 source 등록이 같은 이름의 project-local 등록을 덮어쓴다는 점과, 그
  경우에도 project scope 설치물은 그대로이며 installer 재실행으로 복구된다는
  점을 명기. 이름 분리는 하지 않기로 확정했다.

## 0.2.1 — 2026-07-30

첫 공개 릴리스. Claude Code, Codex, Antigravity에 동일한 엄격한 작업 규칙을
**하나의 Git repository에만** 설치한다. 전역 설정을 건드리지 않고, 프로젝트가
추적하는 파일과 Git hooks로 동작을 재현한다.

### 설치 표면

- Claude Code: 배포본에 포함된 project-local marketplace + native plugin
  (project scope). 원격 인증이나 네트워크에 의존하지 않는다.
- Codex: `.agents/skills/` + `.codex/hooks.json` (project scope). native
  plugin은 user scope로만 활성화되므로 `--codex-native`에서만 설치한다.
- Antigravity: `.agents/plugins/agent-workspace-guardrails/` workspace plugin.
  SessionStart event가 없어 첫 `PreInvocation`에 주입한다.
- Git: `.githooks/` + `core.hooksPath`.

### 규칙

- `AGENTS.md` 단일 source of truth와 얇은 vendor adapter (CLAUDE.md ≤200 B).
- index 기반 progressive disclosure memory. INDEX를 양방향으로 검사한다.
- 승인된 durable plan(`## Status` 필수)과 상태 index.
- active session note와 handoff lifecycle. `LATEST.md`는 존재하는 handoff 중
  가장 최근 **날짜**를 가리켜야 한다(같은 날 handoff 사이 순서는 강제하지 않음).
- staged secret-pattern 8종 차단 + 문서화된 placeholder용
  `pragma: allowlist secret`.
- 실제 활성 model/effort를 사용하는 commit trailer 검증. 회귀 스위트
  (`tests/commit-trailer.py`)가 배포본에 포함되고 lint가 실행한다.
- managed 파일 drift와 unmanaged collision 차단.
- Codex SessionStart matcher를 substring이 아니라 파싱해 검사한다. `startup`만
  받는 matcher는 resume/clear/compact 세션에서 규칙을 조용히 누락시킨다.
- project가 자체 `.agents/hooks/session-start.sh`를 유지하면 bundle hook은
  침묵한다 — 채택한 프로젝트에서 rules index가 세션당 정확히 1회 주입된다.

### 여러 repo 관할

`--workspace-mode multi-repo`는 project와 `.git`을 가진 직계 자식 전부를 같은
`.githooks`에 넣는다. repo 목록은 하드코딩하지 않고 `list-repos.sh`가
발견하므로 새로 clone한 sibling이 자동으로 관할에 들어온다. 하드코딩 목록은
새 repo를 조용히 관할 밖에 남긴다.

- 모드는 lock/state에 기록되고 이후 `update`가 승계한다. project가 스스로
  모드를 바꾸지 않는다.
- 미보호 sibling은 lint 하드 실패 + session 시작 경고다. 경고로만 두면 그
  repo의 commit이 검사를 우회한다.
- 이미 다른 `core.hooksPath`가 설정된 sibling은 자동 교체하지 않고 중단한다.
  교체는 `install-githooks.sh`라는 명시적 행위로만 일어난다.
- hook 경로는 문자열이 아니라 대상으로 비교한다. shell helper는 논리 경로를,
  Python은 물리 경로를 보고하므로 symlink를 지난 project는 문자열 비교로는
  복구 script를 몇 번 돌려도 검사를 통과할 수 없다.

### 설치 자산

- `install.sh` / `install.ps1`: 받기 → checksum 검증 → 설치 → `verify`.
  획득 순서는 `--from` → GitHub release → (설정된 경우) 사내 registry → `glab`
  → git clone. GitHub release 자산은 **인증 없이** 받을 수 있으므로 공개 설치에
  토큰이 필요 없다.
- self-extracting `.pyz`: 배포본 전체를 담아 Python만 있으면 실행된다. 압축
  없이 저장하므로 zlib 버전과 무관하게 바이트가 같다.
- `.sha256`은 네 자산 전부를 담는 멀티라인 manifest다.
- 사내 mirror 좌표는 `AGENT_GUARDRAILS_GITLAB_HOST`/`_PATH`/`_PROJECT_ID`/
  `_API` 환경변수로 받는다. 없으면 공개 경로만 쓴다.
- release page 업로드는 브라우저 세션에서만 접근 가능해 기계 다운로드가 404가
  된다. 자산은 package registry / GitHub release 자산으로 발행하고 release는
  그 URL을 link한다. 발행 script가 올린 자산을 다시 내려받아 바이트 비교한다.

### 검증

- `python3 -m unittest discover -s tests`: 설치 계약, 릴리스 자산, 패리티.
- `scripts/validate.py`: 구조, version 동기화, 설치 script 정적 검사, 사내
  좌표 재유입 차단.
- `tests/test_parity.py`: scratch consumer에서 실제 `git commit`, secret
  pattern 8종, 모든 drift 케이스를 실행한다.
- `scripts/verify_parity.py`: 손으로 쓴 `.agents` 계층과 같은 mutation을 양쪽에
  통과시켜 판정 차이를 리포트한다.

### 알려진 제약

- `install.ps1`은 Windows 실기 검증을 하지 않았다. 정적 검사(파라미터, LF,
  checksum, bash probe)만 통과한 상태다.
- CI `release` job은 runner가 tag-gated이면 실행되지 않는다. 그런 환경에서는
  `publish_release.py`를 로컬에서 돌리는 것이 정본이다.
- Antigravity는 자체 호스팅 마켓플레이스를 지원하지 않는다. workspace plugin
  방식이 정본이다.
- Claude/Codex 마켓플레이스 이름은 전역 단일 namespace다. 같은 이름으로 다른
  source를 등록하면 기존 등록을 덮어쓴다 — `docs/marketplaces.md` 참조.
