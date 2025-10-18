# Daytona Repo Tools UI

Browser-based UI and API to review, run, and test GitHub repositories via a Daytona Sandbox. Keys are read from a `.env` file.

## Setup

1) Create a venv and install deps

```
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

2) Create `.env`

```
cp .env.example .env
```

Fill values as needed:
- `DAYTONA_API_KEY` (required)
- Optional: `DAYTONA_TARGET`, `DAYTONA_API_URL`

## Run the UI server

Start FastAPI + static UI from repo root:

```
PYTHONPATH=src uvicorn daytona_ui.api:app --host 0.0.0.0 --port 8001
```

Open in your browser:

```
http://localhost:8001/
```

Actions available in the UI:
- Run: Execute a command in the repo directory (installs requirements.txt if present)
- Test: Import a file, call a class.method with cases, and return summary, results, and the exact test code run

Notes:
- You can paste a repo URL (https://github.com/owner/repo) or a GitHub file URL (https://github.com/owner/repo/blob/branch/path.py). File URLs auto-fill branch and path for tests.
- Sandboxes are auto-deleted after each operation to avoid quota buildup.

## Daytona

This repo includes `daytona.yml` with a task to run the UI in a dev workspace.

```
daytona dev create .
# then start the task named ui-server
```

## Headless (env-driven) autorun (optional)

Run without UI using env vars and a single script (run/test only):

Run a command in repo:
```
export DAYTONA_API_KEY=... \
       DAYTONA_ACTION=run \
       DAYTONA_REPO_URL=https://github.com/owner/repo \
       DAYTONA_RUN_CMD='python -V'
python scripts/daytona_autorun.py
```

Run tests for a file URL:
```
export DAYTONA_API_KEY=... \
       DAYTONA_ACTION=test \
       DAYTONA_REPO_URL=https://github.com/cnkyrpsgl/leetcode/blob/master/solutions/python3/198.py
python scripts/daytona_autorun.py | jq
```
