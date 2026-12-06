# Hosting TraceCheck

This repository is the public host. The scoring implementation is a separate private package. The tuned scoring file is a Render Secret File and is not in git.

Render deploys this repository from `main`. Before that deploy, the service must be able to install the private package and read the existing secret file. If either is missing, a process started with `TRACECHECK_REQUIRE_SCORING=1` exits and the new release does not replace a healthy one.

## Private package

Create a private GitHub repository for the scoring package (recommended name: `TGS-checker/tracecheck-scoring`). Do not put that package in `tracecheck-data`. That repository holds data snapshots, the knowledge base, and a copy of the tuned config. A deploy key for the engine should not also read those files.

Give Render a read-only deploy key for the scoring repository:

1. On the private scoring repository, add a deploy key with read access and no write access. Use a key with no passphrase.
2. In the Render service, add a Secret File named `scoring_deploy_key` whose contents are that private key. Render mounts secret files at `/etc/secrets/<filename>` at runtime. The key is not copied into an image layer.
3. Set environment variables on the service (names only; do not commit secret values):

| Variable | Purpose |
|---|---|
| `TRACECHECK_REQUIRE_SCORING` | `1` on the hosted service, so a boot without the package fails. |
| `TRACECHECK_SCORING_REPO` | SSH URL of the private package. Default in the image is `git@github.com:TGS-checker/tracecheck-scoring.git`. |
| `TRACECHECK_SCORING_REF` | Branch or tag. Default `main`. |
| `TRACECHECK_SCORING_DEPLOY_KEY` | Optional. Default `/etc/secrets/scoring_deploy_key`. |
| `TRACECHECK_SCORING_SUBDIR` | Optional. Set only if the package is not the repository root. The startup clone then uses a sparse checkout of this directory and does not fetch other paths. |
| `TRACECHECK_SCORING_PATH` | Optional. A local directory to `pip install` instead of cloning. For a machine that already has the package. |
| `TRACECHECK_SCORING_GITHUB_TOKEN` | Optional alternative to the deploy key: a read-only token. The startup script uses it as an HTTP header and does not write it into the image. Prefer the deploy key. |

The existing tuned-config Secret File stays as it is. Keep `TRACECHECK_SCORING_CONFIG_PATH` pointed at that mount. Do not put the file in git, in the image, or in the scoring repository.

On each boot the container clones the private package (or installs `TRACECHECK_SCORING_PATH`), installs it, deletes the checkout and any copied key, then starts `server.py`. The installed package remains in the container so the process can import it. The tuned config is read at startup from the secret file, not from the git clone.

`GET /health` reports `scoring_version` `0.6.1` and `scoring_config`. On the hosted service that value is `private`.

## Local host without scoring

```bash
pip install -r requirements.txt
python server.py --http
```

Rails checks, `/health`, `/try` (the page), and the MCP and A2A endpoints run. A valid rails call returns `reason: scoring_unavailable` and is not scored.

## Local host with scoring

Install the private package in the same environment (`pip install -e /path/to/tracecheck-scoring`), then start `server.py`. To use the tuned file locally, set `TRACECHECK_SCORING_CONFIG_PATH` to a path outside this repository. Do not commit that file.

## Data directory

The host appends one private log line per check (codes and counts only; see the data policy) to `calls.jsonl` in its data directory. The directory comes from `TRACECHECK_DATA_DIR`.

- The Docker image sets `TRACECHECK_DATA_DIR=/data`. The hosted service uses that image variable. You do not need to set it in the dashboard unless you want a different directory.
- When the variable is unset (a local `python server.py` start), the host uses `~/.tracecheck/`.
- Tests point the same variable at a directory next to themselves so they do not touch the default.

If you want the file to survive a container replacement, mount a persistent volume at `/data` (or point the variable at that volume). The process also writes the same line to its process log stream.

## What this deploy does not do

Removing the scoring files from the current tree does not remove them from older commits. Those commits stay MIT-licensed and public. Replacing the public history, or publishing a new repository without that history, is a separate step and is not part of this deploy.
