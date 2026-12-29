# 사용자 가이드

## 1. 무엇이 설치되는가

설치기는 현재 repository 안에 다음 항목을 추적 가능한 파일로 만든다.

- `.agents/guardrails/`: 버전이 고정된 hook, lint, 검증 CLI, 기록 정리 명령
  (`maintain.py`)
- `.agents/guardrails/claude-marketplace/`: Claude project-local marketplace
- `.agents/plugins/agent-workspace-guardrails/`: Antigravity workspace plugin
- `.agents/skills/manage-workspace-guardrails/`: Codex project skill
- `.codex/hooks.json`: Codex SessionStart context adapter
- `.claude/settings.json`: Claude native plugin의 project-scope 활성화
- `.githooks/`: commit trailer, staged-secret, structure gate
- `CLAUDE.md`, `GEMINI.md`: `AGENTS.md`를 `@AGENTS.md`로 import하는 얇은
  adapter. Claude Code는 `CLAUDE.md`만 읽고 `AGENTS.md`는 읽지 않으므로 import가
  없으면 규칙이 세션에 도달하지 않는다. 없을 때 생성하고, 이전 릴리스가 쓴
  관리 adapter는 update 때 새 내용으로 재작성하며, 프로젝트가 직접 쓴 adapter는
  보존한다(import가 없으면 lint 경고).
- `agent-guardrails.lock.json`: 설치 버전과 surface scope

기존 `AGENTS.md`, memory, decisions, plans, handoffs는 프로젝트 소유다.
설치기는 없는 skeleton만 만들고 기존 내용을 교체하지 않는다.

## 2. 요구 사항

- Git
- Python 3.11 이상
- Claude native project plugin을 사용할 경우 Claude Code CLI
- 릴리스 checkout을 받을 때 private GitLab을 읽을 수 있는 SSH 또는 Git
  인증
- Windows에서는 Git hooks를 실행할 Git for Windows/Git Bash

Codex와 Antigravity CLI는 project-local artifact 설치 자체에는 필요하지
않다. native validator를 실행할 때만 필요하다.

## 3. 원샷 설치 (권장)

`install.sh` / `install.ps1`이 release asset을 받아 checksum을 검증하고
설치와 `verify`까지 수행한다. 두 script와 `.pyz`는 모든 release에
asset으로 올라간다.

| 환경 | 명령 |
|---|---|
| macOS / Linux | `bash install.sh --project .` |
| Windows | `powershell -ExecutionPolicy Bypass -File install.ps1 -Project .` |
| Python만 있는 호스트 | `python3 agent-workspace-guardrails-<ver>.pyz install --project .` |
| 이미 받은 tarball | `bash install.sh --from <tarball> --project .` |

`--version`을 생략하면 최신 release를 찾는다. asset은 GitLab generic
package registry에 있으므로 토큰이 필요하다.

```bash
export AGENT_GUARDRAILS_TOKEN=<read_package_registry 토큰>
bash install.sh --project . --version 0.2.0
```

토큰 발급: 프로젝트 Settings → Repository → Deploy tokens에서
`read_package_registry` scope만 준다. 사내 PAT(`read_api`)도 동작한다.
토큰이 없으면 script는 `glab`을 시도하고, 그다음 SSH clone으로 폴백하므로
SSH 접근만 있어도 설치된다.

`.pyz`는 배포본 전체를 담은 self-extracting archive다. 압축 없이
저장하므로 어느 환경에서 빌드해도 바이트가 같다.

Windows에서는 설치되는 Git hooks가 bash를 필요로 한다. `install.ps1`은
Git for Windows의 `sh.exe`를 찾아보고 없으면 경고한다. **Windows 실기
검증은 아직 하지 않았다** — 현재는 정적 검사만 통과한 상태다.

## 4. 수동 설치

### 4.1 릴리스 확보

항상 `main`이 아니라 검토한 SemVer tag를 받는다.

```bash
git clone --branch v0.3.1 --depth 1 \
  https://github.com/playlinks-corp/agent-workspace-guardrails.git \
  /tmp/agent-workspace-guardrails-v0.3.1
```

사내 mirror 에서 받으려면 그 URL 을 쓰고 `--source` 로 provenance 를 맞춘다.

checksum release asset을 받았다면 먼저 확인한다.

```bash
cd /tmp
shasum -a 256 -c agent-workspace-guardrails-0.3.1.sha256
```

### 4.2 대상 프로젝트에 설치

대상 repository root에서 실행한다.

```bash
python3 /tmp/agent-workspace-guardrails-v0.3.1/installer/guardrails.py \
  install --project .
```

기본 동작은 다음과 같다.

- 배포본에 포함된 local Claude marketplace를 project scope로 등록한다.
- Claude plugin을 project scope로 설치하고 기존 설치는 release version으로
  업데이트한다.
- Codex는 project-local skill/hook만 설치한다.
- Antigravity plugin은 workspace 경로에 복사한다.
- Git `core.hooksPath`를 `.githooks`로 설정한다.

### 4.3 기존 hook이 있는 프로젝트

설치기는 알 수 없는 hook을 덮어쓰지 않고 중단한다. 기존
`.githooks/commit-msg`, `.githooks/pre-commit`, `core.hooksPath`를 직접
검토해서 동일한 trailer/secret/lint 계약임을 확인한 경우에만 실행한다.

```bash
python3 /path/to/installer/guardrails.py install \
  --project . \
  --adopt-compatible
```

이 옵션도 호환 marker가 없는 hook은 채택하지 않는다.
`core.hooksPath`가 별도 중앙 디렉터리를 가리키는 경우에도 그 디렉터리의
`commit-msg`와 `pre-commit`이 같은 계약을 구현할 때만 경로를 보존한다.

### 4.4 선택 옵션

Claude CLI가 아직 없는 환경:

```bash
python3 /path/to/installer/guardrails.py install \
  --project . \
  --no-claude-native
```

Codex native plugin도 활성화:

```bash
python3 /path/to/installer/guardrails.py install \
  --project . \
  --codex-native
```

`--codex-native`는 Codex의 현재 제품 동작상 user-scoped plugin state와
cache를 만든다. 여러 프로젝트에서 자동 활성화될 수 있으므로 명시적
동의가 있을 때만 사용한다. 기본 project adapter에는 필요하지 않다.

## 5. 여러 repo가 나란히 있는 workspace

metadata repo 하나가 sibling checkout 여러 개를 옆에 두는 구조라면
`--workspace-mode multi-repo`를 쓴다. project 자신과 `.git`을 가진 직계
자식 디렉터리 전부가 같은 `.githooks`를 통과하게 된다.

```bash
python3 /path/to/installer/guardrails.py install \
  --project . \
  --workspace-mode multi-repo
```

- repo 목록은 하드코딩하지 않고 `.agents/guardrails/hooks/list-repos.sh`가
  발견한다. 새 sibling을 clone하면 아래 script만 다시 돌리면 된다.
- `core.hooksPath`가 비어 있는 sibling은 설치기가 설정한다. **다른 값이
  설정된 sibling은 에러로 중단한다** — 그 경로가 또 다른 enforcement
  계층일 수 있어서 자동으로 덮어쓰지 않는다.
- multi-repo 모드에서 보호되지 않은 sibling은 lint 하드 실패이자 session
  시작 경고다. 경고로만 두면 그 repo의 commit이 trailer/secret 검사를
  조용히 우회한다.

```bash
bash .agents/guardrails/hooks/install-githooks.sh
```

이 script는 명시적 복구 도구이므로 다른 값이 설정된 sibling도 교체하고
무엇을 교체했는지 출력한다.

모드는 lock과 managed state에 기록되고 이후 `update`가 그대로 승계한다.
project가 스스로 모드를 바꾸지는 않는다. single-repo 모드에서 sibling이
발견되면 lint가 경고만 한다.

## 6. 설치 검토와 commit

```bash
python3 .agents/guardrails/bin/guardrails verify --project .
git diff -- AGENTS.md .gitignore .codex .claude .agents agent-guardrails.lock.json
git status --short
```

검토할 핵심은 다음과 같다.

- 프로젝트 규칙이 보존되었는가
- `agent-guardrails.lock.json`의 version/source/scope가 의도와 같은가
- 기존 vendor 설정이 유지되었는가
- `.githooks`와 `core.hooksPath`가 연결되었는가

검토 후 프로젝트의 정상 review/commit 절차로 tracked 설치 결과를
commit한다. Codex commit은 직전에 아래 출력을 생성하고 그대로 마지막
줄에 사용한다.

```bash
.agents/guardrails/hooks/codex-commit-trailer.sh
```

## 7. 평상시 사용

각 agent는 repository root에서 시작하고 workspace trust/hook review를
승인한다.

- Claude: 새 session 또는 `/reload-plugins` 후 project plugin을 사용한다.
- Codex: `.agents/skills`를 자동 발견하고 `.codex/hooks.json`의 변경된
  hook definition을 한 번 검토한다.
- Antigravity: workspace를 다시 열거나 customization을 reload해
  `.agents/plugins/` plugin을 발견하게 한다.

agent가 시작되면 rules index와 latest handoff가 context에 주입된다.
새로운 task는 필요한 memory/decision만 추가로 읽는다.

## 8. 기록 예산과 정리

`.agents/`의 플랜과 handoff는 쌓이기만 하고, 색인은 세션마다 context에
들어간다. 번들은 그 크기를 재서 기준을 넘으면 알리고, 기계적으로 할 수 있는
정리는 명령 하나로 처리한다.

### 8.1 검사와 기준

lint(commit 때 `pre-commit`이 실행)와 `maintain.py --check`가 같은 값을 잰다.
기준값은 번들 상수이며 프로젝트별 설정은 없다.

| 검사 | 기준 | lint 결과 |
|---|---|---|
| session-start 주입 길이 | 7,400자 초과 | 경고 W9 |
| session-start 주입 길이 | 9,400자 초과 | **오류 E10, commit 차단** |
| 주입 토큰 추정 | 4,800 초과(Codex hook 한도 6000의 80%) | 경고 W10 |
| 보관 대상(닫힌 플랜 + handoff) | 합계 10개 이상 | 경고 W11 |
| `plans/INDEX.md` 길이 | 10,000자 초과 | 경고 W12 |
| 없는 파일을 가리키는 기록 경로 | 1개 이상 | 경고 W13 |
| 30일 넘게 commit이 없는 진행 중 플랜 | 플랜마다 | 경고 W14 |

- 주입 길이의 한도는 8,000자와 10,000자다. hook이 덧붙일 수 있는 알림의 최대
  길이 600자를 미리 더해서 비교하므로 실제 기준이 7,400자와 9,400자가 된다.
  `--check` 표에는 `7600 (+600 reserved)`, `8000 / 10000`처럼 표시된다.
- 토큰 수는 ASCII 4자 또는 그 밖의 문자 1자를 1토큰으로 센 추정이라 경고만
  한다.
- 보관 대상은 30일이 넘은 기록이다. 플랜은 닫힌 섹션에 있으면서 그 파일의
  마지막 commit이, handoff는 파일 이름의 날짜가 기준이다. `LATEST.md`가
  가리키는 기록과 한 번도 commit되지 않은 플랜은 제외한다.
- W13은 `.agents/` 안의 문서에서 `plans/`, `handoffs/`, `decisions/`,
  `memory/`의 파일을 가리키는 경로를 본다. `archive/`, `sessions/`,
  `templates/` 안의 문서는 보고하지 않는다. 다만 `archive/` 안의 문서도 경로
  수정은 받는다.
- 플랜 색인에 표지(8.5)가 없으면 W12와 W14는 건너뛰고 플랜은 보관 대상이 되지
  않는다. handoff는 표지와 관계없이 센다.
- 프로젝트가 자체 `.agents/hooks/session-start.sh`를 쓰면 번들 hook이 침묵하므로
  주입 길이와 토큰 검사를 건너뛴다.

### 8.2 세션 시작 알림

Claude Code와 Codex의 SessionStart hook은 세션이 시작된 방식(`source`)에 따라
주입 끝에 줄을 덧붙인다.

| `source` | 덧붙는 내용 |
|---|---|
| `startup`, `clear` | 보관 대상, 주입 길이, 플랜 색인 길이 중 기준을 넘은 것이 있을 때만 두 줄 |
| `compact` | 예산과 관계없이 한 줄 |
| 그 밖(`resume` 등) | 없음 |

기준을 넘었을 때의 두 줄은 다음 형태다. 첫 줄에는 넘은 항목만, 둘째 줄에는 그
항목에 해당하는 지시만 들어간다. 아래는 셋 다 넘은 예다.

```text
- Over budget: records to archive (over 30 days old): 12 (3 plans, 9 handoffs), limit 10; session-start injection, characters: 7600 (+600 reserved), limit 8000 / 10000; plans/INDEX.md, characters: 11000, limit 10000.
- Before this session first writes .agents records, run `python3 .agents/guardrails/maintain.py --apply` and include its result in the same change. Shorten .agents/memory/INDEX.md or .agents/handoffs/LATEST.md. Shorten .agents/plans/INDEX.md.
```

compact 뒤의 한 줄은 다음과 같다.

```text
- This session was compacted: rule files and plan sections read earlier are no longer in context. Re-read .agents/memory/constraints.md before plan work or a commit, and the ## Status of the plan you are continuing.
```

- `startup`과 `clear`에는 예산과 별개로 새 버전 알림 한 줄이 더 붙을 수 있다(9.1).
- hook은 알리기만 하고 파일을 옮기지 않는다. 토큰 추정, 없는 경로, 멈춘 플랜은
  lint만 알린다.
- 주입이 이미 10,000자를 넘었다면 Claude Code는 전문 대신 파일 경로와 앞부분
  미리보기만 전달한다. 알림은 끝에 있어 미리보기에 들어가지 않으므로, 이 상태는
  세션에서 보이지 않고 lint의 E10이 알린다.
- Antigravity는 자체 hook(`PreInvocation`)을 사용하므로 이 알림을 받지 않는다.
  lint와 `maintain.py`는 똑같이 쓸 수 있다.
- 프로젝트가 자체 `.agents/hooks/session-start.sh`를 쓰면 이 알림도 없다. 자체
  pre-commit을 유지해 번들 lint를 실행하지 않는 프로젝트라면 commit 때의 경고도
  없으므로 `maintain.py --check`를 직접 실행한다.

### 8.3 `maintain.py`

```bash
python3 .agents/guardrails/maintain.py --check   # 기본값. 표만 출력한다
python3 .agents/guardrails/maintain.py --apply   # 보관하고 경로를 고친다
```

`--apply`가 하는 일:

1. 보관 대상을 `plans/archive/`, `handoffs/archive/`로 옮긴다.
2. 옮긴 플랜의 색인 행을 `plans/archive/INDEX.md`로 내린다. 월별 제목
   (`## YYYY-MM`)은 플랜 파일 이름의 날짜를 따른다.
3. 이 repo의 `*.md`에서 보관된 기록을 가리키는 경로와 상대 링크를 고친다. git이
   무시하는 파일과 번들의 managed 파일은 건드리지 않는다.
4. lint를 실행하고 그 결과를 종료 코드로 돌려준다.

파일을 지우거나 문장을 고치거나 commit하지 않는다. 추적 중인 파일은 `git mv`로
옮기므로 **이동은 staged 상태가 되지만 경로 수정과 색인 변경은 staged가 아니다.**
diff를 검토하고 함께 stage해서 한 commit에 넣는다.

동시에 열린 세션과 부딪히지 않도록 15분 안에 바뀐 파일은 건너뛰고 목록을
출력한다. `plans/INDEX.md`나 `plans/archive/INDEX.md`가 방금 바뀌었다면 플랜은
하나도 옮기지 않는다. 파일 수정 시각으로 판단하므로 방금 clone한 repo에서도
건너뛴다. 15분 뒤에 다시 실행하면 나머지가 처리된다.

닫을지, 지울지, 합칠지처럼 판단이 필요한 정리는 자동으로 하지 않는다. agent에게
기록 정리를 요청하면 `manage-workspace-guardrails` skill의 "Records maintenance"
순서를 따른다.

### 8.4 `handoffs/LATEST.md`의 두 형식

handoff를 가리키는 형식:

```text
File: 2026-01-15-example.md
```

플랜의 `## Status`가 이미 결과를 담고 있으면 handoff를 쓰지 않고 플랜을
가리킨다. 결과가 바뀔 때마다 `Updated`도 고친다.

```text
Plan: 2026-01-10-example.md
Updated: 2026-01-15
```

`File:`의 대상은 `handoffs/`에, `Plan:`의 대상은 `plans/` 바로 아래에 있어야
한다. 가리키는 날짜(`File:`은 파일 이름, `Plan:`은 `Updated`)보다 새 날짜의
handoff가 있으면 오류다. 둘 다 있으면 `File:`만 읽고 `Plan:`은 무시하며, 둘 다
없으면 오류다. 이 오류들은 commit을 막는다.

프로젝트가 자체 lint나 session-start hook을 함께 쓴다면 `Plan:` 형식을 쓰기 전에
그쪽도 이 형식을 읽는지 확인한다. `File:`만 읽는 검사는 commit을 막을 수 있다.

### 8.5 기존 프로젝트에 표지 추가

새로 설치한 프로젝트의 `plans/INDEX.md`에는 표지가 들어 있다. 기존 색인은
프로젝트 소유라 update가 고치지 않으므로 한 번 직접 추가한다.

1. 색인이 상태 열을 가진 표 하나라면 진행 중 섹션과 닫힌 섹션으로 먼저 나눈다.
   표 머리행은 양쪽에 둔다.
2. 각 `## ` 제목 바로 아래에 표지를 넣는다. 제목의 문구와 언어는 자유다. 섹션은
   다음 `## ` 제목까지다.

   ```markdown
   ## 진행 중
   <!-- guardrails:plans:active -->

   ## 완료
   <!-- guardrails:plans:closed -->
   ```

3. 플랜마다 표 행이나 목록 항목을 하나씩 둔다. 플랜은 링크(`[제목](이름.md)`)나
   백틱 파일 이름(`` `이름.md` ``)으로 적으며, 행은 거기서 처음 나오는 플랜의
   것으로 본다.
4. `maintain.py --check`로 확인하고, 색인을 고친 지 15분이 지난 뒤 `--apply`를
   실행한다. 표지를 넣기 전에 `--apply`를 먼저 실행하지 않는다. 표지가 없으면
   handoff만 옮겨지는데, 이때 경로가 고쳐진 플랜은 그 결과를 commit한 날부터 다시
   30일을 세므로 보관이 늦어진다.

## 9. 버전 업데이트

새 태그를 별도 checkout에서 검토한 뒤 기존 install 명령 대신
`update`를 실행한다.

```bash
git -C /tmp/agent-workspace-guardrails fetch --tags
git -C /tmp/agent-workspace-guardrails checkout v0.2.0
python3 /tmp/agent-workspace-guardrails/installer/guardrails.py \
  update --project .
python3 .agents/guardrails/bin/guardrails verify --project .
```

기존 설치에 `--adopt-compatible`, `--no-claude-native`, `--codex-native`를
사용했다면 update에도 같은 의도를 명시한다. managed 파일을 직접
수정했다면 update는 중단한다. 변경을 프로젝트 규칙 또는 배포
저장소의 canonical source로 옮긴 뒤 다시 실행한다.

업데이트는 lock version이 바뀌고 diff가 생긴다. review와 project
commit 없이는 다른 사용자의 clone에 적용되지 않는다.

### 9.1 새 버전 알림

0.3.1부터 번들은 고정된 버전보다 새 버전이 있으면 세 곳에서 알린다. 어느 것도
작업을 막지 않으며, 업데이트는 항상 사람이나 agent가 직접 실행한다.

| 위치 | 형태 |
|---|---|
| 세션 시작(`source`가 `startup`, `clear`) | 주입 끝에 한 줄 |
| lint(commit 때 `pre-commit`이 실행) | 경고 W15 |
| `maintain.py --check` | `guardrails version` 행 |

```text
- Guardrails 0.4.0 is available; this project pins 0.3.1. Review its CHANGELOG entry and update when it fits this repository, or record skipVersion in agent-guardrails.lock.json to dismiss it. Leave it while another session's uncommitted records are in the tree.
```

이 줄을 받은 agent는 CHANGELOG를 읽고 이 repository에 맞으면 업데이트한다. 다른
세션의 커밋되지 않은 기록이 작업 트리에 있으면 그대로 두고, 이 버전을 쓰지 않기로
했다면 `skipVersion`(9.3)을 적는다. 자세한 순서는 `manage-workspace-guardrails`
skill의 "Reviewing a newer version"에 있다.

### 9.2 새 버전을 아는 방법

다음 둘 중 높은 쪽을 최신으로 본다.

- 이 기기의 installer가 설치한 가장 높은 버전. install이나 update의 마지막
  `verify`가 통과했을 때만 올라간다.
- lock `source`의 가장 높은 `vX.Y.Z` tag.

`source`는 `https://` 주소일 때만 조회한다. 세션 시작 hook이 별도 프로세스를 띄우고
기다리지 않으므로, 조회 결과는 다음 세션부터 보일 수 있다. 조회에 성공하면 24시간
동안 다시 조회하지 않고, 실패하면 1시간 뒤부터 다시 시도한다. SSH 주소는 하드웨어
키 터치를 요구할 수 있어 접속하지 않는다. 그런 프로젝트는 같은 기기에 설치된
버전으로만 새 버전을 안다.

기다리지 않고 바로 조회하려면 다음을 실행한다.

```bash
python3 .agents/guardrails/bin/guardrails verify --latest --project .
```

조회 결과를 출력하고 평소의 `verify`도 실행한다. 종료 코드 1은 `verify` 오류를
뜻한다. 새 버전이 있거나 조회에 실패한 것은 종료 코드에 영향을 주지 않는다.

조회 결과와 설치 기록은 사용자 캐시 폴더의 파일 하나에 두며 프로젝트 안에는 만들지
않는다. 위치는 `$XDG_CACHE_HOME/agent-workspace-guardrails/versions.json`(기본
`~/.cache/…`)이고 Windows에서는 `%LOCALAPPDATA%` 아래다. 지워도 안전하다. 세션 hook이
쓰는 위치는 hook을 실행하는 프로세스의 환경을 따르므로 셸에서 쓰는 위치와 다를 수
있다(9.4).

### 9.3 알림 끄기

특정 버전을 건너뛰려면 `agent-guardrails.lock.json`에 직접 적는다. 추적 파일이므로
commit하면 팀 전체에 적용된다.

```json
"skipVersion": "0.4.0"
```

- 그 버전까지의 모든 알림이 꺼지고, 더 높은 버전이 나오면 다시 알린다.
- 앞의 `v`는 있어도 되고 없어도 된다. `X.Y.Z` 형식이 아닌 값은 무시한다.
- update는 이 값이 설치한 버전보다 높을 때만 남긴다.

기능 전체를 끄려면 환경변수 `AGENT_GUARDRAILS_NO_UPDATE_CHECK`를 비어 있지 않고
`0`도 아닌 값으로 둔다. `CI`가 비어 있지 않아도 꺼진다. 이때는 조회, 세션 알림,
W15가 모두 없고 installer도 설치한 버전을 기록하지 않는다. `--check`의 행은 확인하지
않았다고 표시한다.

환경변수는 그 값을 가진 프로세스에만 적용된다. hook을 백그라운드 프로세스에서
실행하는 호스트(9.4)에서는 다음과 같다.

- 명령 하나에만 변수를 주거나 나중에 `export`하면 그 셸의 W15와 `--check` 행만
  꺼진다. 세션 알림과 hook이 시작하는 조회는 그대로다.
- 모두 끄려면 호스트의 백그라운드 프로세스를 종료하고 변수를 설정한 환경에서 다시
  시작한다.
- `skipVersion`은 파일에 있으므로 어디서나 적용된다. 다만 알림만 끄며 하루 한 번의
  조회는 계속한다.

### 9.4 알림이 보이지 않는 경우

- 예산 알림(8.2)과 새 버전 줄은 여유분 600자를 함께 쓴다. 예산 알림을 넣고 남은
  자리가 부족하면 새 버전 줄은 통째로 빠진다. W15와 `--check`에는 그대로 나온다.
- 프로젝트가 자체 `.agents/hooks/session-start.sh`를 쓰면 세션 알림이 없고 조회도
  시작되지 않는다. 이때 W15와 `--check`는 이 기기에서 한 설치, `verify --latest`,
  또는 `source`가 같은 다른 프로젝트의 조회로만 새 버전을 안다.
- Antigravity hook은 이 알림을 내지 않고 조회도 시작하지 않는다.
- 세션이 끝나도 남는 백그라운드 프로세스에서 hook을 실행하는 호스트가 있다(Codex CLI
  0.180.0에서 확인). 이때 hook은 지금 실행한 명령의 환경이 아니라 그 프로세스가
  시작될 때의 환경을 받는다. 그래서 셸에서 `XDG_CACHE_HOME`을 바꿨다면 hook은 다른
  캐시 폴더(보통 기본 위치)를 쓴다. hook은 installer가 기록한 버전을 보지 못하고,
  lint는 hook의 조회 결과를 보지 못한다. 끄는 환경변수도 같은 제한을 받는다(9.3).

## 10. 제거 전 영향 확인

자동 삭제 대신 non-mutating preview를 제공한다.

```bash
python3 .agents/guardrails/bin/guardrails \
  uninstall-preview --project .
```

출력에는 제거할 managed 파일, merge해야 할 block/settings, native
plugin cleanup 명령이 표시된다. 실제 제거는 diff를 review할 수 있는
별도 변경으로 수행한다. 프로젝트 밖에 있는 버전 캐시(9.2)는 표시되지 않으며,
필요하면 직접 지운다.

## 11. 문제 해결

### `unmanaged file collision`

설치기가 소유권을 증명할 수 없는 같은 경로가 있다. 파일을 옮기거나,
portable 기능과 합치고, 검토된 Git hook만 `--adopt-compatible`로
채택한다.

### `managed file was edited`

consumer의 generated copy가 release hash와 다르다. 로컬 변경을
`AGENTS.md`의 project-owned 영역으로 옮기거나 배포 저장소에서
개선·release한다.

### Claude plugin이 보이지 않음

`.claude/settings.json`에
`agent-workspace-guardrails@playlinks-agent-guardrails`가 enabled인지
확인하고 workspace trust 후 새 session을 연다. marketplace 등록 문제는
`.agents/guardrails/claude-marketplace/.claude-plugin/marketplace.json`
존재 여부와 `extraKnownMarketplaces`의 path가
`./.agents/guardrails/claude-marketplace`인지 먼저 확인한다. 이 상대
경로는 각 clone의 project root에서 해석된다. native 명령 중 설치가
중단된 경우 lock의 Claude mode가 `pending-native-project`로 남으므로
같은 릴리스의 `update`를 다시 실행하면 된다.

### Codex hook이 실행되지 않음

`.codex/hooks.json`을 확인하고 변경된 hook definition review를 승인한
뒤 새 session을 연다. 설치 검증이 통과해도 사용자가 hook trust를
거절하면 runtime 주입은 실행되지 않는다.

### commit이 막힘

오류에 표시된 예상 trailer를 사용한다. Codex에서는 helper를 다시
실행해 현재 turn의 model/effort를 가져온다. secret gate는 실제 secret을
제거하는 것이 원칙이며, 문서화된 안전한 placeholder만 같은 줄에
`pragma: allowlist secret`을 사용할 수 있다.
