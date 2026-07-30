#!/usr/bin/env bash
# Fetch a release, verify its checksum, and install the guardrails in one step.
set -euo pipefail

PACKAGE="agent-workspace-guardrails"
# Public mirror: tried first and needs no token, so this is the default path.
GITHUB_REPO="playlinks-corp/agent-workspace-guardrails"
GITHUB_CLONE="https://github.com/${GITHUB_REPO}.git"
# A private mirror is opt-in through the environment, so no internal host is
# baked into a public file. Set all three to use one.
GITLAB_HOST="${AGENT_GUARDRAILS_GITLAB_HOST:-}"
GITLAB_PROJECT_ID="${AGENT_GUARDRAILS_GITLAB_PROJECT_ID:-}"
GITLAB_PATH="${AGENT_GUARDRAILS_GITLAB_PATH:-}"
GITLAB_SSH=""
if [ -n "$GITLAB_HOST" ] && [ -n "$GITLAB_PATH" ]; then
  GITLAB_SSH="git@${GITLAB_HOST}:${GITLAB_PATH}.git"
fi

version=""
project="$PWD"
source_choice="auto"
local_tarball=""
keep_workdir=0
installer_flags=()

die() {
  printf 'install.sh: %s\n' "$1" >&2
  exit 1
}

note() {
  printf 'install.sh: %s\n' "$1"
}

usage() {
  cat <<'USAGE'
Usage: install.sh [options] [-- installer flags]

Options:
  --version <version>   release to install (default: latest available)
  --project <dir>       repository to install into (default: current directory)
  --source auto|gitlab|github|<git-url>
                        provenance recorded in the lock (default: auto)
  --from <tarball>      install from a local release tarball instead of fetching
  --keep                keep the temporary download directory
  -h, --help            show this help

Remaining arguments go to the installer, for example --adopt-compatible,
--no-claude-native, or --codex-native.

Environment:
  AGENT_GUARDRAILS_TOKEN, GITLAB_TOKEN, CI_JOB_TOKEN
                        token used for a private GitLab package registry
  AGENT_GUARDRAILS_GITLAB_HOST, AGENT_GUARDRAILS_GITLAB_PATH,
  AGENT_GUARDRAILS_GITLAB_PROJECT_ID
                        point --source gitlab at a private mirror; without
                        them only the public GitHub source is used
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --version) [ "$#" -ge 2 ] || die "--version needs a value"; version="$2"; shift 2 ;;
    --version=*) version="${1#*=}"; shift ;;
    --project) [ "$#" -ge 2 ] || die "--project needs a value"; project="$2"; shift 2 ;;
    --project=*) project="${1#*=}"; shift ;;
    --source) [ "$#" -ge 2 ] || die "--source needs a value"; source_choice="$2"; shift 2 ;;
    --source=*) source_choice="${1#*=}"; shift ;;
    --from) [ "$#" -ge 2 ] || die "--from needs a value"; local_tarball="$2"; shift 2 ;;
    --from=*) local_tarball="${1#*=}"; shift ;;
    --keep) keep_workdir=1; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; installer_flags+=("$@"); break ;;
    *) installer_flags+=("$1"); shift ;;
  esac
done

find_python() {
  local candidate
  for candidate in python3 python3.14 python3.13 python3.12 python3.11 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
      "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' \
        >/dev/null 2>&1; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

PYTHON="$(find_python)" ||
  die "python3 3.11 or newer is required; install it and re-run"

sha256_of() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  elif command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    "$PYTHON" -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
  fi
}

verify_checksum() {
  local file="$1" manifest="$2" expected actual
  expected="$("$PYTHON" - "$manifest" "$(basename "$file")" <<'PY'
import sys
manifest, name = sys.argv[1], sys.argv[2]
for line in open(manifest, encoding="utf-8"):
    parts = line.split()
    if len(parts) == 2 and parts[1].lstrip("*") == name:
        print(parts[0])
        break
PY
)"
  [ -n "$expected" ] || die "checksum manifest has no entry for $(basename "$file")"
  actual="$(sha256_of "$file")"
  [ "$expected" = "$actual" ] ||
    die "checksum mismatch for $(basename "$file"): expected $expected, got $actual"
  note "checksum OK $(basename "$file")"
}

gitlab_token() {
  printf '%s' "${AGENT_GUARDRAILS_TOKEN:-${GITLAB_TOKEN:-${CI_JOB_TOKEN:-}}}"
}

registry_configured() {
  [ -n "$GITLAB_HOST" ] && [ -n "$GITLAB_PROJECT_ID" ]
}

registry_url() {
  printf 'https://%s/api/v4/projects/%s/packages/generic/%s/%s/%s' \
    "$GITLAB_HOST" "$GITLAB_PROJECT_ID" "$PACKAGE" "$1" "$2"
}

registry_fetch() {
  local url="$1" target="$2" token
  registry_configured || return 1
  token="$(gitlab_token)"
  [ -n "$token" ] || return 1
  curl --fail --silent --show-error --location \
    --header "PRIVATE-TOKEN: $token" \
    --output "$target" "$url" 2>/dev/null ||
    curl --fail --silent --show-error --location \
      --header "JOB-TOKEN: $token" \
      --output "$target" "$url" 2>/dev/null
}

registry_latest_version() {
  local token url
  registry_configured || return 1
  token="$(gitlab_token)"
  [ -n "$token" ] || return 1
  url="https://${GITLAB_HOST}/api/v4/projects/${GITLAB_PROJECT_ID}/packages"
  url="${url}?package_type=generic&package_name=${PACKAGE}&order_by=version&sort=desc&per_page=1"
  curl --fail --silent --location --header "PRIVATE-TOKEN: $token" "$url" 2>/dev/null |
    "$PYTHON" -c 'import json,sys
try:
    packages = json.load(sys.stdin)
except ValueError:
    raise SystemExit(1)
if not packages:
    raise SystemExit(1)
print(packages[0]["version"])'
}

github_latest_version() {
  [ -n "$GITHUB_REPO" ] || return 1
  curl --fail --silent --location \
    "https://api.github.com/repos/${GITHUB_REPO}/releases/latest" 2>/dev/null |
    "$PYTHON" -c 'import json,sys
try:
    release = json.load(sys.stdin)
except ValueError:
    raise SystemExit(1)
tag = release.get("tag_name") or ""
if not tag:
    raise SystemExit(1)
print(tag.lstrip("v"))'
}

remote_tag_latest_version() {
  git ls-remote --tags --refs "${GITLAB_SSH:-$GITHUB_CLONE}" 2>/dev/null |
    awk '{print $2}' | sed 's#refs/tags/v##' |
    grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1
}

glab_available() {
  [ -n "$GITLAB_PATH" ] && command -v glab >/dev/null 2>&1
}

workdir=""
cleanup() {
  if [ -n "$workdir" ] && [ "$keep_workdir" -eq 0 ]; then
    rm -rf "$workdir"
  elif [ -n "$workdir" ]; then
    note "kept $workdir"
  fi
}
trap cleanup EXIT

workdir="$(mktemp -d "${TMPDIR:-/tmp}/agent-guardrails-install.XXXXXX")"
tarball=""
resolved_source=""

resolve_source() {
  case "$source_choice" in
    auto)
      case "$1" in
        gitlab|registry|glab)
          printf '%s' "${GITLAB_SSH:-$GITHUB_CLONE}"
          ;;
        *) printf '%s' "$GITHUB_CLONE" ;;
      esac
      ;;
    gitlab)
      [ -n "$GITLAB_SSH" ] ||
        die "--source gitlab needs AGENT_GUARDRAILS_GITLAB_HOST and _PATH"
      printf '%s' "$GITLAB_SSH"
      ;;
    github)
      [ -n "$GITHUB_REPO" ] || die "--source github is not available in this release"
      printf '%s' "https://github.com/${GITHUB_REPO}.git"
      ;;
    *) printf '%s' "$source_choice" ;;
  esac
}

if [ -n "$local_tarball" ]; then
  [ -f "$local_tarball" ] || die "no such tarball: $local_tarball"
  tarball="$workdir/$(basename "$local_tarball")"
  cp "$local_tarball" "$tarball"
  manifest="${local_tarball%.tar.gz}.sha256"
  if [ -f "$manifest" ]; then
    verify_checksum "$tarball" "$manifest"
  else
    note "no checksum manifest beside $local_tarball; skipping verification"
  fi
  if [ -z "$version" ]; then
    version="$(basename "$local_tarball")"
    version="${version#"$PACKAGE-"}"
    version="${version%.tar.gz}"
  fi
  resolved_source="$(resolve_source local)"
  note "using local tarball $local_tarball"
else
  fetched_from=""
  if [ -z "$version" ]; then
    note "resolving the latest version"
    version="$(github_latest_version || true)"
    [ -n "$version" ] || version="$(registry_latest_version || true)"
    if [ -z "$version" ] && glab_available; then
      version="$(glab release list -R "$GITLAB_PATH" 2>/dev/null |
        awk '{print $2}' | sed 's/^v//' |
        grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1 || true)"
    fi
    [ -n "$version" ] || version="$(remote_tag_latest_version || true)"
    [ -n "$version" ] ||
      die "cannot resolve the latest version; pass --version explicitly"
    note "latest version is $version"
  fi
  version="${version#v}"
  tarball="$workdir/${PACKAGE}-${version}.tar.gz"
  manifest="$workdir/${PACKAGE}-${version}.sha256"

  if [ -n "$GITHUB_REPO" ]; then
    base="https://github.com/${GITHUB_REPO}/releases/download/v${version}"
    if curl --fail --silent --show-error --location \
      --output "$tarball" "${base}/${PACKAGE}-${version}.tar.gz" 2>/dev/null; then
      fetched_from="github"
      curl --fail --silent --location \
        --output "$manifest" "${base}/${PACKAGE}-${version}.sha256" 2>/dev/null || true
    fi
  fi

  if [ -z "$fetched_from" ] &&
    registry_fetch "$(registry_url "$version" "${PACKAGE}-${version}.tar.gz")" "$tarball"; then
    fetched_from="registry"
    registry_fetch "$(registry_url "$version" "${PACKAGE}-${version}.sha256")" "$manifest" || true
  fi

  if [ -z "$fetched_from" ] && glab_available; then
    if (cd "$workdir" && glab release download "v${version}" \
      -R "$GITLAB_PATH" >/dev/null 2>&1) && [ -f "$tarball" ]; then
      fetched_from="glab"
    fi
  fi

  if [ -z "$fetched_from" ]; then
    note "falling back to a git clone of v${version}"
    rm -f "$tarball"
    cloned=""
    for remote in "$GITHUB_CLONE" ${GITLAB_SSH:+"$GITLAB_SSH"}; do
      if git clone --quiet --depth 1 --branch "v${version}" \
        "$remote" "$workdir/checkout" 2>/dev/null; then
        cloned="$remote"
        break
      fi
      rm -rf "$workdir/checkout"
    done
    [ -n "$cloned" ] ||
      die "every fetch strategy failed for v${version}; see --help for tokens"
    note "cloned from ${cloned}"
    fetched_from="clone"
  fi

  if [ "$fetched_from" != "clone" ]; then
    [ -s "$tarball" ] || die "downloaded archive is empty"
    if [ -s "$manifest" ]; then
      verify_checksum "$tarball" "$manifest"
    else
      note "no checksum published for v${version}; skipping verification"
    fi
  fi
  note "fetched v${version} from ${fetched_from}"
  resolved_source="$(resolve_source "$fetched_from")"
fi

if [ -d "$workdir/checkout" ]; then
  distribution="$workdir/checkout"
else
  tar -xzf "$tarball" -C "$workdir"
  distribution="$workdir/${PACKAGE}-${version}"
  [ -d "$distribution" ] ||
    distribution="$(find "$workdir" -maxdepth 1 -type d -name "${PACKAGE}-*" | head -1)"
fi
[ -f "$distribution/installer/guardrails.py" ] ||
  die "release archive is missing installer/guardrails.py"

note "installing into $project"
"$PYTHON" "$distribution/installer/guardrails.py" install \
  --project "$project" \
  --source "$resolved_source" \
  "${installer_flags[@]+"${installer_flags[@]}"}"

project_root="$(git -C "$project" rev-parse --show-toplevel)"
"$PYTHON" "$project_root/.agents/guardrails/bin/guardrails" verify --project "$project_root"
