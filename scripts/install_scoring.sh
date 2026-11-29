#!/bin/sh
# Install the private scoring package at container start, then exec the server.
# The deploy key and the tuned config are runtime mounts. They are not copied into image layers.
set -eu

if command -v python >/dev/null 2>&1; then
  PY=python
else
  PY=python3
fi
if command -v pip >/dev/null 2>&1; then
  PIP=pip
else
  PIP="$PY -m pip"
fi

install_from_git() {
  repo="${TRACECHECK_SCORING_REPO:-git@github.com:TGS-checker/tracecheck-scoring.git}"
  ref="${TRACECHECK_SCORING_REF:-main}"
  subdir="${TRACECHECK_SCORING_SUBDIR:-}"
  dest=/tmp/tracecheck-scoring-src
  rm -rf "$dest"
  mkdir -p /root/.ssh
  chmod 700 /root/.ssh

  if [ -n "${TRACECHECK_SCORING_GITHUB_TOKEN:-}" ]; then
    case "$repo" in
      git@github.com:*) repo="https://github.com/${repo#git@github.com:}" ;;
    esac
    if [ -n "$subdir" ]; then
      git -c "http.extraheader=AUTHORIZATION: bearer ${TRACECHECK_SCORING_GITHUB_TOKEN}" \
        clone --depth 1 --branch "$ref" --filter=blob:none --sparse "$repo" "$dest"
      git -C "$dest" sparse-checkout set "$subdir"
      $PIP install --no-cache-dir "$dest/$subdir"
    else
      git -c "http.extraheader=AUTHORIZATION: bearer ${TRACECHECK_SCORING_GITHUB_TOKEN}" \
        clone --depth 1 --branch "$ref" "$repo" "$dest"
      $PIP install --no-cache-dir "$dest"
    fi
    unset TRACECHECK_SCORING_GITHUB_TOKEN
  else
    key="${TRACECHECK_SCORING_DEPLOY_KEY:-/etc/secrets/scoring_deploy_key}"
    if [ ! -f "$key" ]; then
      echo "scoring deploy key not found" >&2
      return 1
    fi
    cp "$key" /root/.ssh/id_ed25519
    chmod 600 /root/.ssh/id_ed25519
    ssh-keyscan -t ed25519,rsa github.com >> /root/.ssh/known_hosts 2>/dev/null || true
    export GIT_SSH_COMMAND="ssh -i /root/.ssh/id_ed25519 -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
    if [ -n "$subdir" ]; then
      git clone --depth 1 --branch "$ref" --filter=blob:none --sparse "$repo" "$dest"
      git -C "$dest" sparse-checkout set "$subdir"
      $PIP install --no-cache-dir "$dest/$subdir"
    else
      git clone --depth 1 --branch "$ref" "$repo" "$dest"
      $PIP install --no-cache-dir "$dest"
    fi
  fi
  rm -rf "$dest" /root/.ssh
}

if [ -n "${TRACECHECK_SCORING_PATH:-}" ]; then
  $PIP install --no-cache-dir "$TRACECHECK_SCORING_PATH"
elif [ -n "${TRACECHECK_SCORING_GITHUB_TOKEN:-}" ] || [ -f "${TRACECHECK_SCORING_DEPLOY_KEY:-/etc/secrets/scoring_deploy_key}" ]; then
  install_from_git
fi

if [ "${TRACECHECK_REQUIRE_SCORING:-}" = "1" ]; then
  $PY -c "import tracecheck_scoring" || {
    echo "tracecheck scoring package is required but was not installed" >&2
    exit 1
  }
fi

exec "$@"
