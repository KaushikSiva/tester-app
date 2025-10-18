#!/usr/bin/env python3
import os
import sys
import json
import shlex
from typing import Optional

import typer


app = typer.Typer(add_completion=False)

# Load .env if present
try:  # best-effort
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    pass


def _build_fetch_repo_snippet(url: str, branch: Optional[str]) -> str:
    # Python code executed inside a Daytona Sandbox. It:
    # - downloads a GitHub tarball for the repo URL
    # - extracts into ./repo
    # - returns the path
    u = json.dumps(url)
    b = json.dumps(branch) if branch else "None"
    lines = [
        "import os, sys, json, tarfile, io",
        "import re",
        "from urllib.parse import urlparse",
        "try:",
        "    import httpx",
        "except Exception:",
        "    import subprocess; subprocess.call([sys.executable, '-m', 'pip', 'install', '-q', 'httpx'])",
        "    import httpx",
        f"url = {u}",
        f"branch = {b}",
        "# Parse owner/repo",
        "parsed = urlparse(url)",
        "parts = [p for p in parsed.path.strip('/').split('/') if p]",
        "if len(parts) < 2:",
        "    raise SystemExit('URL does not look like a GitHub repo: ' + url)",
        "owner, repo = parts[0], parts[1]",
        "ref = branch or 'main'",
        "tar_url = f'https://codeload.github.com/{owner}/{repo}/tar.gz/refs/heads/{ref}'",
        "# Fallback to master if main fails",
        "try:",
        "    r = httpx.get(tar_url, timeout=20)",
        "    if r.status_code >= 400:",
        "        ref = 'master'",
        "        tar_url = f'https://codeload.github.com/{owner}/{repo}/tar.gz/refs/heads/{ref}'",
        "        r = httpx.get(tar_url, timeout=20)",
        "    r.raise_for_status()",
        "except Exception as e:",
        "    raise SystemExit(f'Failed to download tarball: {e}')",
        "raw = io.BytesIO(r.content)",
        "tf = tarfile.open(fileobj=raw, mode='r:gz')",
        "root = 'repo'",
        "os.makedirs(root, exist_ok=True)",
        "tf.extractall(root)",
        "# Determine extracted top dir",
        "names = tf.getnames()",
        "top = names[0].split('/')[0] if names else ''",
        "repo_path = os.path.join(root, top) if top else root",
    ]
    return "\n".join(lines)


def _build_review_snippet(url: str, branch: Optional[str]) -> str:
    # Fetch repo, scan files, produce suggestions
    u = json.dumps(url)
    b = json.dumps(branch) if branch else "None"
    lines = [
        _build_fetch_repo_snippet(url, branch),
        "# Simple heuristics for Python projects",
        "import os, sys, json, re",
        "def read(p):\n    try:\n        return open(p, 'r', encoding='utf-8', errors='ignore').read()\n    except Exception:\n        return ''",
        "def exists(p):\n    return os.path.exists(p)",
        "info = json.loads(open(0).read()) if False else None  # placeholder",
    ]
    # After fetch, we don't actually pipe; just reconstruct info within same snippet
    lines += [
        "# 'repo_path' available from previous block",
        "rp = repo_path",
        "files = []",
        "for root, _, fnames in os.walk(rp):\n    for f in fnames:\n        files.append(os.path.join(root, f))",
        "lower = [f.lower() for f in files]",
        "suggestions = []",
        "if not any(x.endswith('/readme.md') or x.endswith('readme.md') for x in lower):\n    suggestions.append('Add a README.md with setup and usage instructions.')",
        "if not any('license' in x for x in lower):\n    suggestions.append('Add a LICENSE to clarify usage.')",
        "py = [f for f in files if f.endswith('.py')]",
        "if py:",
        "    if not any(x.endswith('requirements.txt') for x in lower) and not any(x.endswith('pyproject.toml') for x in lower):\n        suggestions.append('Provide dependencies via requirements.txt or pyproject.toml.')",
        "    if any(x.endswith('requirements.txt') for x in lower):\n        req = read([f for f in files if f.lower().endswith('requirements.txt')][0])\n        if any(op in req for op in ['>=', '>', '<=']):\n            suggestions.append('Pin exact versions in requirements.txt (==) for reproducible builds.')",
        "    if not any('test' in f.lower() for f in files):\n        suggestions.append('Add tests (e.g., with pytest) and wire CI.')",
        "    if not any(x.endswith('ruff.toml') or 'flake8' in x or 'pyproject.toml' in x for x in lower):\n        suggestions.append('Add linting/formatting (ruff/black) and pre-commit hooks.')",
        "result = {\n    'repo_path': rp,\n    'ref': ref,\n    'owner': owner,\n    'repo': repo,\n    'file_count': len(files),\n    'python_files': len(py),\n    'suggestions': suggestions\n}",
        "print(json.dumps(result))",
        "sys.exit(0)",
    ]
    return "\n".join(lines)


def _build_run_snippet(url: str, branch: Optional[str], cmd: str) -> str:
    # Fetch repo, optionally install python deps, run provided command via shell
    u = json.dumps(url)
    b = json.dumps(branch) if branch else "None"
    c = json.dumps(cmd)
    lines = [
        _build_fetch_repo_snippet(url, branch),
        "import os, sys, json, subprocess, shlex",
        "rp = repo_path",
        "# Try python deps if present",
        "req = os.path.join(rp, 'requirements.txt')",
        "if os.path.exists(req):\n    subprocess.call([sys.executable, '-m', 'pip', 'install', '-q', '-r', req])",
        f"cmd = {c}",
        "proc = subprocess.run(cmd, shell=True, cwd=rp, capture_output=True, text=True, timeout=60)",
        "out = (proc.stdout or '')[-10000:]",
        "err = (proc.stderr or '')[-10000:]",
        "print(json.dumps({'exit_code': proc.returncode, 'stdout': out, 'stderr': err}))",
    ]
    return "\n".join(lines)


def _build_test_snippet(
    url: str,
    branch: Optional[str],
    rel_path: str,
    class_name: str = "Solution",
    func_name: str = "rob",
    cases: Optional[list] = None,
) -> str:
    # Fetch repo, dynamically import the target file, run unit-like tests, print JSON summary
    if cases is None:
        cases = [
            {"nums": [1, 2, 3, 1], "expected": 4},
            {"nums": [2, 7, 9, 3, 1], "expected": 12},
            {"nums": [2, 1, 1, 2], "expected": 4},
            {"nums": [], "expected": 0},
            {"nums": [2], "expected": 2},
            {"nums": [2, 7, 9, 3, 1, 10], "expected": 21},
        ]
    import json as _json
    p = _json.dumps(rel_path)
    cls = _json.dumps(class_name)
    fn = _json.dumps(func_name)
    cs = _json.dumps(cases)
    # Body that will run inside Sandbox
    body_lines = [
        _build_fetch_repo_snippet(url, branch),
        "import os, json, importlib.util, traceback",
        f"rel_path = {p}",
        "file_path = os.path.join(repo_path, rel_path)",
        "spec = importlib.util.spec_from_file_location('module_under_test', file_path)",
        "mod = importlib.util.module_from_spec(spec)",
        "spec.loader.exec_module(mod)  # type: ignore[attr-defined]",
        f"cls_name = {cls}",
        f"fn_name = {fn}",
        "target_cls = getattr(mod, cls_name)",
        "target = getattr(target_cls(), fn_name)",
        f"test_cases = {cs}",
        "results = []",
        "passed = 0",
        "failed = 0",
        "for i, case in enumerate(test_cases):",
        "    nums = case.get('nums')",
        "    expected = case.get('expected')",
        "    try:",
        "        got = target(nums)",
        "        ok = (got == expected)",
        "        if ok: passed += 1",
        "        else: failed += 1",
        "        results.append({'id': i, 'input': nums, 'expected': expected, 'got': got, 'pass': ok})",
        "    except Exception as e:",
        "        failed += 1",
        "        results.append({'id': i, 'input': nums, 'expected': expected, 'error': str(e), 'trace': traceback.format_exc(), 'pass': False})",
        "summary = {'total': len(test_cases), 'passed': passed, 'failed': failed}",
        "out = {'repo_path': repo_path, 'file': rel_path, 'summary': summary, 'results': results, 'test_code': TEST_CODE_SRC}",
        "print(json.dumps(out))",
    ]
    body = "\n".join(body_lines)
    # Wrap with a variable that contains the exact source being executed
    return f"TEST_CODE_SRC = { _json.dumps(body) }\n" + body


def _daytona_client(api_key: Optional[str], target: Optional[str], api_url: Optional[str]):
    try:
        from daytona import Daytona, DaytonaConfig
    except Exception:
        typer.echo("Daytona SDK not installed. Install with: pip install daytona")
        raise typer.Exit(2)
    key = api_key or os.getenv('DAYTONA_API_KEY')
    if not key:
        typer.echo("Missing Daytona API key. Set --api-key or DAYTONA_API_KEY env var.")
        raise typer.Exit(2)
    cfg_kwargs = {"api_key": key}
    if target or os.getenv('DAYTONA_TARGET'):
        cfg_kwargs["target"] = target or os.getenv('DAYTONA_TARGET')
    if api_url or os.getenv('DAYTONA_API_URL'):
        cfg_kwargs["api_url"] = api_url or os.getenv('DAYTONA_API_URL')
    cfg = DaytonaConfig(**cfg_kwargs)
    return Daytona(cfg)


@app.command()
def review(
    url: str = typer.Argument(..., help="GitHub repo URL, e.g., https://github.com/owner/repo"),
    branch: Optional[str] = typer.Option(None, help="Branch name (default: main then master)"),
    api_key: Optional[str] = typer.Option(None, help="Daytona API key; defaults to env DAYTONA_API_KEY"),
    target: Optional[str] = typer.Option(None, help="Daytona target/profile with egress"),
    api_url: Optional[str] = typer.Option(None, help="Override Daytona API URL"),
):
    client = _daytona_client(api_key, target, api_url)
    sandbox = client.create()
    try:
        code = _build_review_snippet(url, branch)
        resp = sandbox.process.code_run(code)
    finally:
        try:
            # Best-effort cleanup to avoid hitting org disk limits
            sandbox.delete()  # type: ignore[attr-defined]
        except Exception:
            pass
    # Try to parse the last JSON object printed regardless of exit code
    text = resp.result or ""
    last = None
    for line in text.splitlines()[::-1]:
        line = line.strip()
        if line.startswith('{') and line.endswith('}'):
            last = line
            break
    if last is not None:
        try:
            data = json.loads(last)
            typer.echo(json.dumps(data, indent=2))
            return
        except Exception:
            pass
    # Fallback: report sandbox error
    typer.echo(f"Sandbox error: {resp.exit_code} {resp.result}")
    raise typer.Exit(resp.exit_code or 1)


@app.command()
def run(
    url: str = typer.Argument(..., help="GitHub repo URL, e.g., https://github.com/owner/repo"),
    cmd: str = typer.Option("python -V", help="Command to run inside repo working dir"),
    branch: Optional[str] = typer.Option(None, help="Branch name (default: main then master)"),
    api_key: Optional[str] = typer.Option(None, help="Daytona API key; defaults to env DAYTONA_API_KEY"),
    target: Optional[str] = typer.Option(None, help="Daytona target/profile with egress"),
    api_url: Optional[str] = typer.Option(None, help="Override Daytona API URL"),
):
    client = _daytona_client(api_key, target, api_url)
    sandbox = client.create()
    try:
        code = _build_run_snippet(url, branch, cmd)
        resp = sandbox.process.code_run(code)
    finally:
        try:
            sandbox.delete()  # type: ignore[attr-defined]
        except Exception:
            pass
    text = resp.result or ""
    last = None
    for line in text.splitlines()[::-1]:
        line = line.strip()
        if line.startswith('{') and line.endswith('}'):
            last = line
            break
    if last is not None:
        try:
            data = json.loads(last)
            typer.echo(json.dumps(data, indent=2))
            return
        except Exception:
            pass
    typer.echo(f"Sandbox error: {resp.exit_code} {resp.result}")
    raise typer.Exit(resp.exit_code or 1)


@app.command()
def test(
    url: str = typer.Argument(..., help="GitHub repo URL, e.g., https://github.com/owner/repo"),
    path: str = typer.Option(..., help="Relative path to Python file inside repo, e.g., solutions/python3/198.py"),
    branch: Optional[str] = typer.Option(None, help="Branch name (default: main then master)"),
    class_name: str = typer.Option("Solution", help="Class name containing the function"),
    func_name: str = typer.Option("rob", help="Function/method name to test"),
    api_key: Optional[str] = typer.Option(None, help="Daytona API key; defaults to env DAYTONA_API_KEY"),
    target: Optional[str] = typer.Option(None, help="Daytona target/profile with egress"),
    api_url: Optional[str] = typer.Option(None, help="Override Daytona API URL"),
    cases: Optional[str] = typer.Option(None, help="JSON list of cases: [{\"nums\":[...],\"expected\":N}, ...]"),
):
    client = _daytona_client(api_key, target, api_url)
    sandbox = client.create()
    try:
        cases_list = None
        if cases:
            try:
                cases_list = json.loads(cases)
            except Exception:
                raise typer.Exit("Invalid --cases JSON")
        code = _build_test_snippet(url, branch, path, class_name, func_name, cases_list)
        resp = sandbox.process.code_run(code)
    finally:
        try:
            sandbox.delete()  # type: ignore[attr-defined]
        except Exception:
            pass

    text = resp.result or ""
    last = None
    for line in text.splitlines()[::-1]:
        line = line.strip()
        if line.startswith('{') and line.endswith('}'):
            last = line
            break
    if last is not None:
        try:
            data = json.loads(last)
            typer.echo(json.dumps(data, indent=2))
            return
        except Exception:
            pass
    typer.echo(f"Sandbox error: {resp.exit_code} {resp.result}")
    raise typer.Exit(resp.exit_code or 1)


if __name__ == "__main__":
    app()
