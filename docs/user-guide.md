# 사용자 가이드

## 1. 무엇이 설치되는가

설치기는 현재 repository 안에 다음 항목을 추적 가능한 파일로 만든다.

- `.agents/guardrails/`: 버전이 고정된 hook, lint, 검증 CLI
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
git clone --branch v0.2.3 --depth 1 \
  https://github.com/playlinks-corp/agent-workspace-guardrails.git \
  /tmp/agent-workspace-guardrails-v0.2.3
```

사내 mirror 에서 받으려면 그 URL 을 쓰고 `--source` 로 provenance 를 맞춘다.

checksum release asset을 받았다면 먼저 확인한다.

```bash
cd /tmp
shasum -a 256 -c agent-workspace-guardrails-0.2.3.sha256
```

### 4.2 대상 프로젝트에 설치

대상 repository root에서 실행한다.

```bash
python3 /tmp/agent-workspace-guardrails-v0.2.3/installer/guardrails.py \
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

## 8. 버전 업데이트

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

## 9. 제거 전 영향 확인

자동 삭제 대신 non-mutating preview를 제공한다.

```bash
python3 .agents/guardrails/bin/guardrails \
  uninstall-preview --project .
```

출력에는 제거할 managed 파일, merge해야 할 block/settings, native
plugin cleanup 명령이 표시된다. 실제 제거는 diff를 review할 수 있는
별도 변경으로 수행한다.

## 10. 문제 해결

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
