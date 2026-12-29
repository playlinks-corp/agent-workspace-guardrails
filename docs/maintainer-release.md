# 개선하고 새 버전을 배포하는 방법

이 저장소는 가드레일을 적용한 상위 workspace의 sibling checkout으로
개발한다. 그 workspace의 규칙과 Git hooks가 이 저장소에도 적용되므로,
아래에서 "상위 workspace"는 이 checkout의 부모 디렉터리를 뜻한다.

발행 대상은 두 곳이다. 사내 GitLab(정본, 릴리즈 자산)과 GitHub public
mirror(`playlinks-corp/agent-workspace-guardrails` — 마켓플레이스 등록과
토큰 없는 설치 경로).

## 1. 변경 시작

1. 상위 workspace `AGENTS.md`, rules index, 이 저장소 `AGENTS.md`를 읽는다.
2. 상위 `.agents/sessions/active/`에 수정할 파일을 적은 session note를
   만든다.
3. 여러 phase 또는 호환성 migration이면 상위 `.agents/plans/`에
   durable plan을 만들고 사용자 승인을 받는다.
4. 새 branch에서 시작하고 unrelated dirty work를 보존한다.

portable 동작은 distribution source에서 수정한다.

- 공통 규칙: `payload/agents-block.md`
- create-only lifecycle skeleton: `payload/skeleton/`
- managed hooks/lint: `payload/managed/`
- vendor plugin/skill: `plugins/agent-workspace-guardrails/`
- install/merge/ownership: `installer/guardrails.py`

consumer의 `.agents/guardrails/` 복사본을 직접 수정하지 않는다.

## 2. 구현과 호환성 검증

기본 검증:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
python3 scripts/validate.py
python3 scripts/package_release.py --check
bash -n scripts/install.sh
PYTHONPYCACHEPREFIX=/tmp/agent-guardrails-pycache \
  python3 -m compileall -q installer payload plugins scripts tests
```

`tests/test_parity.py`는 scratch consumer에서 실제 `git commit`, secret
pattern 8종, native negative suite의 모든 drift를 재현한다.
`tests/test_release_assets.py`는 `.pyz` 결정성과 `install.sh --from` e2e를
확인한다. 둘 다 위 `discover`에 포함된다.

Windows는 로컬에 PowerShell host가 없어 `install.ps1`이 정적 검사만
통과한 상태다(`scripts/validate.py`가 파라미터·LF·checksum·bash probe를
검사). 실기 검증은 아직 미완이며 release note에 그대로 남긴다.
Windows에서 사람이 확인할 항목:

- `install.ps1`의 설치와 `verify`, Git for Windows의 bash로 실행되는 Git hooks
- 세션 시작 뒤 별도 프로세스의 버전 조회가 끝나
  `%LOCALAPPDATA%\agent-workspace-guardrails\versions.json`에 결과가 남는지,
  그동안 콘솔 창이 보이지 않는지

creator와 native validator:

```bash
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
  plugins/agent-workspace-guardrails/skills/manage-workspace-guardrails

python3 ~/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py \
  plugins/agent-workspace-guardrails

claude plugin validate --strict plugins/agent-workspace-guardrails
claude plugin validate --strict .
agy plugin validate plugins/agent-workspace-guardrails
codex plugin marketplace list --json
```

native CLI가 없는 CI는 `scripts/validate.py`가 구조와 version sync를
검사한다. 릴리스 담당자의 local validation에서는 native validator를
모두 실행한다.

임시 repository integration test는 다음 contract를 유지해야 한다.

- clean install
- 두 번째 install의 zero diff
- project-owned 규칙 보존
- unmanaged collision 차단
- managed drift 차단
- Claude `--scope project`
- Claude project-local marketplace와 private-remote 인증 비의존성
- native CLI 실패 후 managed state를 이용한 안전한 재시도
- Codex native의 명시 opt-in
- Antigravity workspace path
- dynamic Codex trailer exact match
- staged fake-secret 차단
- uninstall preview의 무변경

## 3. 현재 Workspace에서 Dogfood

릴리스 후보가 통과하면 상위 workspace에 update한다.

```bash
cd <상위 workspace>
python3 agent-workspace-guardrails/installer/guardrails.py \
  update --project . --adopt-compatible
python3 .agents/guardrails/bin/guardrails verify --project .
git diff
```

상위 workspace는 이 bundle의 원형이 된 호환 hook을 이미 가지고 있어
`--adopt-compatible`이 필요하다. project-specific rules는 그대로 남고
lock, managed payload, vendor workspace plugin/skill만 배포 버전에 맞춰진
다.

발행 전 버전을 설치해도 이 기기에서 설치된 가장 높은 버전으로 기록된다. 그러면 같은
기기에서 0.3.1 이상을 쓰는 다른 프로젝트가 `source`에서 아직 받을 수 없는 버전을
안내받는다. 이를 원하지 않으면 위 `update`를
`AGENT_GUARDRAILS_NO_UPDATE_CHECK=1`과 함께 실행한다. 이미 기록됐다면 캐시
파일(사용자 가이드 9.2)을 지운다.

새 session에서 세 agent를 smoke test한다.

- Claude: project plugin enabled, index context 수신
- Codex: project skill 발견, SessionStart review 후 context 수신
- Antigravity: workspace plugin 발견, 첫 PreInvocation context 수신

Codex hook은 대화형 UI에서 hook review를 마친 뒤 확인한다. `codex exec`는 hook을
실행하지 않는다. 임시 프로젝트에서 별도 캐시로 시험할 때는 그 프로젝트의 hook
명령을 감싸 hook이 `XDG_CACHE_HOME`을 직접 설정하게 한다. `codex` 명령에 준 변수는
hook에 전달되지 않을 수 있어(사용자 가이드 9.4), 감싸지 않으면 시험이 실제 사용자
캐시에 쓴다.

multi-repository workspace라면 모드를 명시하고, 의도적으로 하나를 깨서
검사가 실제로 막는지 확인한 뒤 복구한다.

```bash
python3 agent-workspace-guardrails/installer/guardrails.py \
  update --project . --adopt-compatible --workspace-mode multi-repo

git -C <sibling> config --unset core.hooksPath
python3 .agents/guardrails/lint.py --project .   # 하드 실패해야 한다
bash .agents/guardrails/hooks/install-githooks.sh
python3 .agents/guardrails/lint.py --project .   # 다시 통과해야 한다
```

native 계층이 아직 있는 workspace라면 차등 리포트를 만들어 handoff에
첨부한다. `DIFFERS`가 남으면 릴리스하지 않는다(의도된 차이는 리포트에서
`INFO`로 표시된다).

```bash
python3 scripts/verify_parity.py --native-root .. \
  --markdown /tmp/parity-report.md --json /tmp/parity-report.json
```

Dogfood에서 발견한 수정은 다시 distribution source에 반영하고 전체
검증을 처음부터 반복한다.

Claude dogfood는 project-local marketplace가 실제 등록되었는지도
확인한다.

```bash
claude plugin marketplace list
claude plugin list --json
```

설치 시점에 GitLab 인증을 잠시 제거해도 local marketplace 등록은
영향받지 않아야 한다. 실패를 재현하거나 native CLI를 의도적으로
중단한 경우 lock의 `pending-native-project`와 managed state를 확인한
뒤 같은 `update`로 복구한다.

## 4. Version 결정과 bump

Semantic Versioning을 적용한다.

- PATCH: 동작을 보존하는 installer/hook/문서/호환성 수정
- MINOR: backward-compatible portable rule, adapter, command 추가
- MAJOR: 설치 ownership, 경로, scope, lock schema의 호환 불가 변경

모든 manifest와 marketplace version은 script로 동기화한다.

```bash
python3 scripts/set_version.py 0.2.0
```

`CHANGELOG.md`에 사용자 영향, migration, 검증을 기록한다. version만
bump하고 코드가 없는 release나, 코드를 바꾸고 version을 유지하는
release를 만들지 않는다. Claude는 explicit plugin version을 cache
key로 사용한다.

## 5. Commit, push, tag

전체 검증과 dogfood가 끝난 source를 commit한다. Codex가 작성한
commit이면 바로 직전에 상위 workspace helper를 실행한다.

```bash
../.agents/hooks/codex-commit-trailer.sh
```

출력을 commit message 마지막 줄에 exact하게 넣는다. merge 후 `main`이
clean하고 GitLab과 동일한지 확인한다.

```bash
git status --short --branch
git push origin main
git tag -a v0.2.0 -m "agent-workspace-guardrails v0.2.0"
git push origin v0.2.0
```

tag는 `VERSION`과 반드시 일치해야 한다. tag pipeline의 `package` job도
이를 검사하고 deterministic archive를 artifact로 남긴다.

## 6. Release asset 생성과 GitLab release

clean tagged worktree에서 생성한다. tar.gz, `.pyz`, `install.sh`,
`install.ps1`, 그리고 네 파일을 모두 담은 `.sha256`이 나온다.

```bash
python3 scripts/package_release.py
cd dist
shasum -a 256 -c agent-workspace-guardrails-0.3.1.sha256
cd ..
```

`glab release create`로 자산을 올리지 않는다. **release page 업로드는
브라우저 세션에서만 접근 가능해서 기계 다운로드가 전부 404가 된다**
(v0.1.7까지 그랬다). 자산은 generic package registry에 올리고 release는
그 URL을 link하며, `publish_release.py`가 둘을 한 번에 수행한다.

```bash
export AGENT_GUARDRAILS_GITLAB_API="https://<사내 GitLab>/api/v4"
export AGENT_GUARDRAILS_GITLAB_PROJECT_ID="<project id>"
python3 scripts/publish_release.py
```

사내 좌표는 공개 파일에 넣지 않으므로 환경변수로 준다(없으면 명령이
중단된다). 토큰은 `AGENT_GUARDRAILS_TOKEN`/`GITLAB_TOKEN`에서 읽고, 없으면
인증된 `glab`을 그대로 쓴다. 업로드 후 각 자산을 다시 내려받아 dist 사본과
바이트 비교하므로, 명령이 성공하면 404 회귀는 없다.

`.gitlab-ci.yml`에도 같은 script를 호출하는 `release` job이 있다. 다만
runner가 tag-gated이고 job에 태그가 없으면 아무 runner도 잡지 못해
`stuck_or_timeout_failure`로 끝난다. 그런 환경에서는 위 로컬 발행이
정본이고, untagged runner가 배정되면 CI job이 그대로 동작한다.

release page와 다운로드 가능성을 확인한다. 이 다운로드가 404 회귀 테스트다.

```bash
glab release view v0.2.0
cd /tmp/asset-check
GITLAB_HOST=<사내 GitLab host> glab release download v0.3.1 -R <group/project>
shasum -a 256 -c agent-workspace-guardrails-0.3.1.sha256
```

`GITLAB_HOST`를 빼먹지 않는다. repository 밖에서 실행하면 glab이 host를
`gitlab.com`으로 잡고 **자산 문제와 구별할 수 없는 404**를 낸다. 실제
v0.1.7에 이 명령을 제대로 실행하면 tar.gz는 404, `.sha256`은 0 바이트로
받아지므로 registry 전환 전후를 이렇게 구분할 수 있다.

## 6-1. GitHub public mirror와 GitHub release

마켓플레이스 등록과 토큰 없는 설치는 GitHub public mirror
(`playlinks-corp/agent-workspace-guardrails`)를 통해 이뤄진다. mirror는
브랜치와 태그만 복제하고 **release는 복제하지 않으므로** 별도로 만든다.

```bash
git remote add github git@github.com:playlinks-corp/agent-workspace-guardrails.git
git push github main
git push github v0.3.1
```

GitHub release 생성은 REST API를 쓰므로 SSH가 아니라 토큰이 필요하다
(`GH_TOKEN`, scope: `public_repo`).

```bash
GH_TOKEN=<token> python3 scripts/publish_github_release.py
```

같은 dist 자산을 올리고, 올린 자산을 다시 내려받아 바이트 비교한다.
GitHub release 자산은 **인증 없이** 받을 수 있으므로 공개 설치 경로는
토큰이 필요 없다. 확인:

```bash
curl -fsSL -o /tmp/check.tar.gz \
  https://github.com/playlinks-corp/agent-workspace-guardrails/releases/download/v0.3.1/agent-workspace-guardrails-0.3.1.tar.gz
```

`.gitlab-ci.yml`의 `github-release` job도 같은 script를 호출한다. 이
프로젝트 러너 사정으로 실행되지 않으므로(§6) 로컬 실행이 정본이다.

## 7. Consumer 업데이트와 완료 기록

lock의 `source`가 https인 0.3.1 이상 consumer는 그 저장소에 tag가 올라가면 따로
알리지 않아도 하루 안에 새 버전 알림을 본다(조건은 사용자 가이드 9.2와 9.4).
0.3.1 미만에는 이 기능이 없으므로 한 번은 직접 update해야 한다.

대표 consumer에서 새 tag로 `update`하고 zero-diff 재실행까지 확인한다.
상위 workspace의 durable plan을 Done으로 바꾸고 handoff와
`handoffs/LATEST.md`를 갱신한다. 배포 저장소 commit SHA, tag, release
URL, archive SHA-256, validator 결과를 handoff에 기록한다. 마지막으로
active session note를 삭제하고 상위 workspace adoption 변경을 commit,
push한다.

## 8. Hotfix와 rollback

release asset이나 tag를 덮어쓰지 않는다. 문제를 수정한 새 PATCH
version을 배포한다. consumer rollback은 이전 tag checkout에서
`update`를 실행해 lock과 managed files를 함께 되돌리는 방식으로
검증한다. project-owned memory/plans/handoffs는 rollback 대상이 아니다.
rollback한 consumer에는 되돌린 버전이 새 버전으로 다시 안내되므로, 그 버전을 lock의
`skipVersion`에 적는다.
