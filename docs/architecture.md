# 구조와 Ownership

## 목표

하나의 portable policy를 세 vendor의 서로 다른 plugin/hook scope에 맞게
배포하면서 다음 불변식을 지킨다.

- 기본 활성 범위는 현재 project/workspace다.
- vendor adapter는 얇고 canonical policy는 한 곳에서 수정한다.
- project-owned 기록은 installer가 덮어쓰지 않는다.
- 영속화 경계인 Git commit에서 vendor 공통 검증을 수행한다.
- 설치 버전과 managed file hash를 review 가능한 tracked 파일로 남긴다.

## Source와 설치 산출물

| Distribution source | Consumer target | Ownership |
|---|---|---|
| `payload/agents-block.md` | `AGENTS.md` delimited block | managed block |
| installer adapters | `CLAUDE.md`, `GEMINI.md` (`@AGENTS.md` import) | managed or compatible-existing |
| `payload/skeleton/` | `.agents/memory`, plans, handoffs, templates | create-only/project |
| `payload/managed/` | `.agents/guardrails/` | fully managed |
| `plugins/agent-workspace-guardrails/` | `.agents/plugins/...` | fully managed |
| plugin skill | `.agents/skills/manage-workspace-guardrails/` | fully managed |
| installer Codex merge | `.codex/hooks.json` | managed entry |
| bundled Claude marketplace | `.agents/guardrails/claude-marketplace/` | fully managed |
| native Claude CLI | `.claude/settings.json` | project-scoped vendor merge |
| managed Git hooks | `.githooks/` | managed or reviewed-compatible |
| installer state | `.agents/guardrails/managed-files.json` | generated |
| version lock | `agent-guardrails.lock.json` | generated/reviewed |

`managed-files.json`의 SHA-256과 다른 파일은 update 전에 drift로
차단된다. skeleton은 최초 생성 뒤 project-owned가 되어 release
업데이트에서 교체하지 않는다.

adapter는 `AGENTS.md`를 import하는 한 줄(`@AGENTS.md`)이 본체다. Claude Code는
`CLAUDE.md`만 읽고 `AGENTS.md`를 스스로 읽지 않으므로, "읽어라"는 문장만으로는
규칙이 세션에 도달하지 않는다. installer는 adapter가 없으면 만들고, 내용이
이전 릴리스의 관리 텍스트와 정확히 같으면 새 텍스트로 재작성하고(생성기
소유라 프로젝트 내용이 없다), 그 외의 기존 파일은 크기 상한만 검사한 뒤
`compatible-existing`으로 보존한다.

## Vendor adapter

### Claude Code

배포본의 plugin과 marketplace manifest를
`.agents/guardrails/claude-marketplace/`에 복사한 뒤 Claude가 제공하는
`marketplace add <local-path> --scope project`와
`plugin install --scope project`를 사용한다. 따라서 native 등록은
비공개 원격 저장소의 인증 상태에 의존하지 않는다. 활성 선언은
`.claude/settings.json`에 저장되어 repository와 함께 공유된다. Claude가
cache를 사용자 홈에 복사하는 것은 runtime 구현 세부사항이며, 다른
project를 자동 활성화하는 user-scope 설정은 만들지 않는다.

Claude CLI는 local marketplace를 추가할 때 현재 기기의 절대 경로를
settings에 기록한다. installer는 native 명령 직후 이를
`./.agents/guardrails/claude-marketplace`로 정규화해 다른 clone에서도
project root 기준으로 해석되도록 한다. 이미 설치된 plugin은
`plugin update --scope project`도 실행해 versioned cache가 lock version과
같아지도록 한다.

managed file state와 `pending-native-project` lock은 native CLI를 실행하기
전에 기록한다. CLI가 중단되어도 다음 `update`가 설치 파일을 unmanaged
collision으로 오인하지 않고 같은 작업을 안전하게 재시도한다.

plugin의 `hooks/hooks.json`은 SessionStart에 index context를 주입한다.
기존 workspace가 이미 호환 SessionStart hook을 갖고 있으면 plugin
script는 중복 출력을 억제한다.

### Codex

Codex native plugin 활성화는 project scope를 제공하지 않으므로 기본은
repository surface만 사용한다.

- `.agents/skills/manage-workspace-guardrails`
- `.codex/hooks.json`
- `.agents/guardrails/hooks/session-start.py`

Codex native plugin/marketplace 설치는 `--codex-native`에서만 수행한다.

### Antigravity

Antigravity 공식 workspace discovery 경로인
`.agents/plugins/agent-workspace-guardrails/`에 plugin을 복사한다.
Antigravity에는 SessionStart event가 없으므로 첫 `PreInvocation`에
`ephemeralMessage`로 index와 handoff를 주입한다. `rules/`의 portable
policy도 workspace plugin component로 발견된다.

## Workspace mode

`workspaceMode`는 lock과 managed state에 기록되고, 설치기가 이 project 옆의
repo까지 관할하는지를 결정한다.

| 모드 | 관할 | 미보호 sibling |
|---|---|---|
| `single-repo` (기본) | project 자신 | lint 경고 |
| `multi-repo` | project + `.git`을 가진 직계 자식 전부 | lint 하드 실패 + session 경고 |

repo 목록은 `payload/managed/hooks/list-repos.sh`가 발견한다. installer의
`discover_repos()`, lint의 `discovered_repos()`, session hook이 모두 같은
의미론(직계 자식만, `.git`은 파일일 수도 있으므로 존재만 확인)을 따르므로
새로 clone한 sibling이 어떤 하드코딩 목록에도 등록되지 않고 관할에 들어온다.
하드코딩 목록을 쓰면 새 repo가 조용히 관할 밖에 남는다.

미보호 sibling을 경고가 아니라 하드 실패로 두는 이유는 그 상태가 곧 그
repo의 commit이 trailer/secret 검사를 우회한다는 뜻이기 때문이다. 반대로
설치기는 이미 다른 값이 설정된 `core.hooksPath`를 자동으로 교체하지 않는다
— 그 경로가 또 다른 enforcement 계층일 수 있어서, 교체는
`install-githooks.sh`라는 명시적 행위로만 일어난다.

모드 전환은 명시적 `--workspace-mode`로만 가능하고, 없으면 이전 state를
승계한다. hook 경로 비교는 문자열이 아니라 대상으로 한다. shell helper는
논리 경로를, Python은 물리 경로를 보고하므로 symlink를 지난 project는
문자열 비교로는 영원히 검사를 통과하지 못한다.

## Git persistence gate

agent runtime hook은 사용자가 trust를 거절하거나 vendor 기능을 끄면
우회될 수 있다. 저장소에 남는 결과의 불변식은 `.githooks`가 담당한다.

- `commit-msg`: 최종 `Co-Authored-By` 형식과 agent session 누락을 검사
- Codex session: active rollout의 마지막 `turn_context`에서 model/effort를
  읽어 exact match 검사
- `pre-commit`: staged blob의 secret pattern과 `.agents` structure 검사

human commit은 trailer가 없어도 warning만 출력한다.

## 기록 예산

기록을 쓰게 하는 규칙만 있고 줄이는 장치가 없으면 플랜, handoff, 색인은 계속
늘어난다. 번들은 자신이 주입하는 양과 agent가 읽게 만드는 기록의 양에 예산을
둔다. 사용법과 기준값은 사용자 가이드 8절에 있다.

### 측정은 한 곳에서

`payload/managed/record_budget.py`가 모든 값을 재고 lint, `maintain.py`,
session-start hook이 이를 함께 쓴다. 기준이 세 곳에 있으면 hook이 정리하라고 한
것을 lint가 문제없다고 하는 식으로 어긋난다. 이 모듈은 프로젝트에 아무것도 쓰지
않는다.

| 사용처 | 역할 |
|---|---|
| session-start hook | 세션이 바로 조치할 수 있는 초과만 알림 |
| `lint.py` | commit 때 전부 검사, 주입 길이 초과만 차단 |
| `maintain.py` | 표로 출력(`--check`), 기계적인 정리(`--apply`) |

주입 길이는 managed hook을 `resume`으로 실제 실행해서 잰다. `resume` 출력에는
알림이 붙지 않으므로 hook과 측정이 서로를 끝없이 호출하지 않는다. 대신 알림의
최대 길이를 여유분으로 더해, 알림 때문에 한도를 넘는 일을 막는다.

### hook은 알리기만 한다

hook이 세션 시작에 파일을 옮기면 같은 checkout에서 일하는 다른 세션과 부딪히고,
사용자가 요청하지 않은 diff가 생긴다. 그래서 이동은 agent나 사람이
`maintain.py --apply`를 실행할 때만 일어난다. 이 명령도 기계적인 것만 처리한다.
플랜이 끝났는지, 두 기록이 충돌하는지는 판단이라 skill의 체크리스트로 남긴다.

알림은 부가 기능이므로 실패해도 색인 주입을 막지 않는다. stdin 읽기와 측정에는
hook timeout(10초)보다 짧은 시간 제한이 있고, 오류나 시간 초과가 나면 알림 없이
기존 context를 그대로 출력한다.

### 발동 기준이 context 사용률이 아닌 이유

hook은 세션의 context가 얼마나 찼는지 알 수 없고, 그 관리는 각 agent의
compaction이 맡는다. compaction은 한 세션을 이어 가기 위한 요약이고, `.agents/`
기록은 세션과 agent 사이에 남는 파일이다. 번들이 책임질 수 있는 것은 자신이
주입하는 양과 읽게 만드는 양이므로 그것을 기준으로 삼는다. 별도 예약 실행은 없고
세션 시작과 commit이 점검 주기가 된다.

### compaction 전후의 agent별 동작

2026-12-24에 조회한 각 vendor의 공개 문서 기준이다. 실제 동작을 측정한 결과가
아니며 vendor가 바꿀 수 있다.

| | Claude Code | Codex |
|---|---|---|
| compaction 뒤 | SessionStart hook을 `source: compact`로 다시 실행 | 같음 |
| hook context 한도 | 10,000자. 넘으면 파일 경로와 앞 2,000자 미리보기만 전달 | 토큰 기준. handler별 `additionalContextLimit`, 번들은 6000 |
| compaction hook의 context 주입 | 불가. `PreCompact` stdout은 요약 지침이 된다 | 불가. stdout을 무시한다 |
| hook 정의 변경 | 확인하지 않음 | 다시 신뢰해야 실행된다 |

- compaction용 hook으로는 context를 넣을 수 없으므로, 다시 읽으라는 안내는
  `compact`로 재실행되는 SessionStart가 맡는다.
- 10,000자를 넘으면 세션은 rules index 대부분을 받지 못하므로, 예산 검사 중 이
  항목만 commit을 막는다. Codex 쪽은 토큰 수가 추정이라 경고만 한다.
- Codex의 재신뢰를 피하려고 hook 정의(matcher, timeout, 한도)는 바꾸지 않고
  script만 바꿨다.

확인하지 못한 것:

- Codex가 정의는 그대로이고 script 내용만 바뀐 경우에도 재신뢰를 요구하는지.
- 번들의 토큰 추정이 Codex의 실제 계산과 얼마나 다른지.
- Antigravity의 compaction 동작과 주입 한도. 번들의 Antigravity hook은 첫
  호출에만 주입하고 예산 알림은 내지 않는다.

## 새 버전 알림

판단 기준은 `payload/managed/version_notice.py` 한 곳에 있고 session-start hook,
lint, `maintain.py`, installer가 이를 함께 쓴다. 사용법과 제한은 사용자 가이드
9.1~9.4에 있다.

- **자동으로 업데이트하지 않는다.** update는 managed 파일 여러 개를 바꾸므로 진행
  중인 branch나 다른 세션의 커밋되지 않은 기록과 섞인다. 맞는 때인지는 그
  프로젝트의 세션이 판단한다.
- **세션 시작은 네트워크를 기다리지 않는다.** hook은 캐시만 읽고, 캐시가 오래됐으면
  조회 프로세스를 분리해서 띄운다. 알림이 한 세션 늦을 수 있는 대신 오프라인이거나
  원격이 느려도 세션 시작이 늦어지지 않는다. lint와 `maintain.py`는 캐시만 읽고
  조회를 시작하지 않는다.
- **조회는 사용자에게 아무것도 묻지 않는다.** `https` 외의 프로토콜을 막고 인증
  입력을 끈다. 사용자의 git 설정이 https 주소를 SSH로 바꾸게 되어 있어도 SSH로
  접속하지 않는다.
- **원격의 문자열은 context에 들어가지 않는다.** tag 이름은 `vX.Y.Z` 형식일 때만
  받아 숫자로 해석하고, 알림에는 그 숫자만 쓴다.
- **캐시는 프로젝트 밖에 둔다.** 기기마다 다른 상태라 추적 파일이 될 수 없고, 한
  기기의 프로젝트들이 조회 결과와 설치 기록을 함께 쓴다. 반대로 `skipVersion`은
  팀의 결정이므로 추적되는 lock에 둔다.
- **예산 알림이 먼저다.** 두 알림은 여유분 600자와 시간 제한을 함께 쓰고 예산 알림을
  먼저 계산한다. 자리가 모자라면 새 버전 줄을 통째로 뺀다. 여유분을 늘리면 주입
  길이의 실제 기준이 낮아져, 0.3.0에서 통과하던 프로젝트의 commit이 막힐 수 있다.

## 충돌 전략

| 상황 | 동작 |
|---|---|
| managed hash 일치 | update |
| managed hash 불일치 | 중단 |
| 없는 skeleton | 생성 |
| 기존 project record | 보존 |
| 지원되는 JSON 설정 | entry merge |
| 호환 기존 SessionStart | 보존 |
| 알 수 없는 같은 경로 | 중단 |
| 검토된 호환 Git hooks | `--adopt-compatible`로 보존 |
| 검토된 호환 중앙 `core.hooksPath` | 경로와 hook을 그대로 보존 |
| project 자체 SessionStart hook | bundle hook이 침묵(주입 1회 보장) |
| sibling의 다른 `core.hooksPath` | 중단, `install-githooks.sh` 안내 |
| 일부 session source만 받는 Codex matcher | 중단 |

자동 uninstall을 제공하지 않는 이유도 동일하다. project-owned 기록과
vendor settings merge를 파괴적으로 되돌리는 대신 preview를 만들고
일반 code review 변경으로 제거한다.
