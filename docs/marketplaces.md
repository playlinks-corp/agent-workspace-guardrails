# 마켓플레이스 등록과 설치

## 0. 무엇이 어디까지 되는가

| Vendor | 자체 호스팅 마켓플레이스 | 등록 명령 | 활성 scope |
|---|---|---|---|
| Claude Code | 가능 (public GitHub repo) | `claude plugin marketplace add playlinks-corp/agent-workspace-guardrails` | user (기본) / project / local |
| Codex | 가능 (`owner/repo[@ref]`) | `codex plugin marketplace add playlinks-corp/agent-workspace-guardrails --ref v0.2.2` | user only |
| Antigravity | **불가** | — | user 또는 workspace |

전제 조건은 세 가지다.

1. repo 가 **public** 이어야 한다. 두 CLI 모두 `owner/repo` shorthand 를
   익명 clone 으로 처리하므로, private repo 는 헤드리스 git 인증 문제에
   부딪힌다.
2. repo **루트**에 매니페스트가 있어야 한다. Claude 는
   `.claude-plugin/marketplace.json`, Codex 는
   `.agents/plugins/marketplace.json` 을 읽는다. 둘 다 이 repo 루트에 있다.
3. 매니페스트의 plugin `source` 가 repo 안의 상대 경로여야 한다
   (`./plugins/agent-workspace-guardrails`).

Antigravity 는 Google 호스팅 마켓플레이스만 지원하고 `agy plugin link` 도
Google 환경 전용이라 자체 마켓플레이스를 만들 수 없다. workspace plugin
방식이 정본이다.

## 1. 이 번들에서 "플러그인 설치"와 "가드레일 설치"는 다르다

superpowers 같은 순수 플러그인과 달리 이 번들의 **본체는 repo 가 추적하는
설치물**이다. 마켓플레이스에서 plugin 을 설치하면 Claude 표면만 (그것도
개인 user scope 로) 활성화된다. 팀이 공유하는 것은 여전히 project scope
설치물(`.agents/guardrails/`, `.githooks/`, lock)이다.

| 하는 일 | 얻는 것 | 범위 |
|---|---|---|
| `/plugin install` | Claude 세션에 규칙 주입 + 스킬 | 나 혼자 |
| 스킬로 installer 실행 | repo 추적 설치물 전체 + Git hooks | 팀 전체 (commit 후) |

그래서 권장 흐름은 plugin 설치 **후** 스킬에 "이 리포에 가드레일을 설치해"
라고 시키는 것이다. 스킬이 마켓플레이스 클론 안의 installer 를 찾아 실행한다.

## 1-1. ⚠ 마켓플레이스 이름은 전역 단일 namespace

Claude 의 마켓플레이스 레지스트리(`~/.claude/plugins/known_marketplaces.json`)는
프로젝트별이 아니라 **이름 키 전역**이다. 이 번들은 같은 이름
`playlinks-agent-guardrails` 을 두 종류 source 로 등록한다.

- installer 가 각 consumer 에 복사하는 project-local marketplace
  (`.agents/guardrails/claude-marketplace/`) — 팀 공유 모델
- 공개 GitHub repo — 아직 설치가 없는 repo 에서 설치를 시작하는 경로

**공개 source 를 등록하면 같은 이름의 project-local 등록을 덮어쓴다.**
의도된 설계다(이름을 분리하지 않기로 결정). 분리하면
`agent-workspace-guardrails@<name>` 참조가 installer, 각 consumer 의
`.claude/settings.json`, 번들 매니페스트로 갈라지고 같은 플러그인을 가리키는
이름이 둘이 된다.

영향과 복구:

- 덮어써도 **project scope 설치물(추적 파일 + Git hooks)은 그대로다.** Claude 가
  플러그인을 어느 source 에서 resolve 하는지만 바뀐다.
- 원래대로 돌리려면 해당 프로젝트에서 installer 를 다시 실행하면 된다
  (project-local marketplace 를 재등록한다).

## 2. Claude Code

```bash
claude plugin marketplace add playlinks-corp/agent-workspace-guardrails
claude plugin install agent-workspace-guardrails@playlinks-agent-guardrails
```

`marketplace add` 는 repo **전체**를
`~/.claude/plugins/marketplaces/playlinks-agent-guardrails` 로 clone 한다.
installer 와 payload 가 그 안에 함께 들어오므로, 스킬은 별도 다운로드 없이
그 경로의 `installer/guardrails.py` 를 실행할 수 있다.

project scope 로 선언하려면 `--scope project` 를 준다. 단, 이 번들을 정상
설치하면 installer 가 이미 **배포본에 포함된 project-local marketplace** 를
project scope 로 등록하므로, 그 경우 GitHub 마켓플레이스를 따로 등록할 필요는
없다. GitHub 등록은 "아직 설치되지 않은 repo 에 설치를 시작하는" 경로다.

제거:

```bash
claude plugin uninstall agent-workspace-guardrails@playlinks-agent-guardrails
claude plugin marketplace remove playlinks-agent-guardrails
```

## 3. Codex

```bash
codex plugin marketplace add playlinks-corp/agent-workspace-guardrails --ref v0.2.2
codex plugin add agent-workspace-guardrails@playlinks-agent-guardrails
```

`--ref` 로 태그를 고정한다. Codex 의 native plugin 활성화는 **user scope
뿐이라서 여러 프로젝트에 자동 적용된다.** 그래서 기본 설치 경로에서는
제외하고(`--codex-native` 로만 활성화), 여기서는 등록 방법만 문서화한다.
Codex 의 project 표면(`.agents/skills/` + `.codex/hooks.json`)은 마켓플레이스
없이도 설치물만으로 동작한다.

제거:

```bash
codex plugin remove agent-workspace-guardrails@playlinks-agent-guardrails
codex plugin marketplace remove playlinks-agent-guardrails
```

## 4. Antigravity

자체 마켓플레이스가 불가능하므로 두 경로만 있다.

```bash
# workspace 설치물 사용 (정본) — installer 가 이미 복사한다
ls .agents/plugins/agent-workspace-guardrails

# user 레벨로 쓰고 싶을 때: checkout 에서 직접 설치
agy plugin install <checkout>/plugins/agent-workspace-guardrails
```

Claude 플러그인을 가져오는 경로도 있다.

```bash
agy plugin import claude
```

Antigravity 에는 SessionStart 이벤트가 없어서 첫 `PreInvocation` 에
`ephemeralMessage` 로 주입한다. workspace 를 다시 열거나 customization 을
reload 해야 발견된다.

## 5. 사내 GitLab 을 마켓플레이스로 쓸 수 있나

`claude plugin marketplace add <gitlab-ssh-url>` 자체는 형식상 허용되지만,
CLI 가 비대화형으로 clone 하므로 SSH 키가 에이전트에 이미 로드돼 있어야 하고
하드웨어 키 터치가 필요한 환경에서는 실패한다. 그래서 이 번들은
**설치물에 project-local marketplace 를 포함**하는 방식으로 사내 경로의
인증 의존성을 아예 제거했다. 마켓플레이스 등록 경로는 GitHub public 트랙을
쓴다.
