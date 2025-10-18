#!/usr/bin/env python3
import json
import os
import sys
from typing import Any, Dict, List, Optional

# Load .env if present
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    pass


def _daytona_client(api_key: Optional[str], target: Optional[str], api_url: Optional[str]):
    try:
        from daytona import Daytona, DaytonaConfig  # type: ignore
    except Exception as e:
        print(json.dumps({"error": f"Daytona SDK not installed: {e}"}))
        sys.exit(2)

    if not api_key:
        print(json.dumps({"error": "Missing DAYTONA_API_KEY"}))
        sys.exit(2)

    cfg_kwargs: Dict[str, Any] = {"api_key": api_key}
    if target:
        cfg_kwargs["target"] = target
    if api_url:
        cfg_kwargs["api_url"] = api_url

    cfg = DaytonaConfig(**cfg_kwargs)
    return Daytona(cfg)


def _normalize_github_input(url: str, branch: Optional[str], path: Optional[str]) -> Dict[str, Optional[str]]:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    repo_url = url
    rel_path = path

    if len(parts) >= 5 and parts[2] == "blob":
        owner, repo, _, ref = parts[:4]
        rel = "/".join(parts[4:])
        repo_url = f"https://github.com/{owner}/{repo}"
        if not branch:
            branch = ref
        if not rel_path:
            rel_path = rel

    return {"repo_url": repo_url, "branch": branch, "rel_path": rel_path}


def _build_fetch_repo_snippet(url: str, branch: Optional[str]) -> str:
    u = json.dumps(url)
    b = json.dumps(branch) if branch else "None"
    lines = [
        "import os, sys, json, tarfile, io",
        "from urllib.parse import urlparse",
        "try:",
        "    import httpx",
        "except Exception:",
        "    import subprocess; subprocess.call([sys.executable, '-m', 'pip', 'install', '-q', 'httpx'])",
        "    import httpx",
        f"url = {u}",
        f"branch = {b}",
        "parsed = urlparse(url)",
        "parts = [p for p in parsed.path.strip('/').split('/') if p]",
        "if len(parts) < 2: raise SystemExit('Invalid GitHub URL: ' + url)",
        "owner, repo = parts[0], parts[1]",
        "ref = branch or 'main'",
        "tar_url = f'https://codeload.github.com/{owner}/{repo}/tar.gz/refs/heads/{ref}'",
        "r = httpx.get(tar_url, timeout=20)",
        "if r.status_code >= 400:",
        "    ref = 'master'",
        "    tar_url = f'https://codeload.github.com/{owner}/{repo}/tar.gz/refs/heads/{ref}'",
        "    r = httpx.get(tar_url, timeout=20)",
        "r.raise_for_status()",
        "raw = io.BytesIO(r.content)",
        "tf = tarfile.open(fileobj=raw, mode='r:gz')",
        "root = 'repo'",
        "os.makedirs(root, exist_ok=True)",
        "tf.extractall(root)",
        "names = tf.getnames()",
        "top = names[0].split('/')[0] if names else ''",
        "repo_path = os.path.join(root, top) if top else root",
    ]
    return "\n".join(lines)


def _build_review_snippet(url: str, branch: Optional[str]) -> str:
    lines = [
        _build_fetch_repo_snippet(url, branch),
        "import os, json",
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
        "    if any(x.endswith('requirements.txt') for x in lower):\n        req = open([f for f in files if f.lower().endswith('requirements.txt')][0], 'r', encoding='utf-8', errors='ignore').read()\n        if any(op in req for op in ['>=', '>', '<=']):\n            suggestions.append('Pin exact versions in requirements.txt (==) for reproducible builds.')",
        "    if not any('test' in f.lower() for f in files):\n        suggestions.append('Add tests (e.g., with pytest) and wire CI.')",
        "    if not any(x.endswith('ruff.toml') or 'flake8' in x or 'pyproject.toml' in x for x in lower):\n        suggestions.append('Add linting/formatting (ruff/black) and pre-commit hooks.')",
        "print(json.dumps({'repo_path': rp, 'file_count': len(files), 'python_files': len(py), 'suggestions': suggestions}))",
    ]
    return "\n".join(lines)


def _build_run_snippet(url: str, branch: Optional[str], cmd: str) -> str:
    c = json.dumps(cmd)
    lines = [
        _build_fetch_repo_snippet(url, branch),
        "import os, sys, json, subprocess",
        "rp = repo_path",
        "req = os.path.join(rp, 'requirements.txt')",
        "if os.path.exists(req): subprocess.call([sys.executable, '-m', 'pip', 'install', '-q', '-r', req])",
        f"cmd = {c}",
        "p = subprocess.run(cmd, shell=True, cwd=rp, capture_output=True, text=True, timeout=120)",
        "print(json.dumps({'exit_code': p.returncode, 'stdout': (p.stdout or '')[-10000:], 'stderr': (p.stderr or '')[-10000:]}))",
    ]
    return "\n".join(lines)


def _build_test_snippet(url: str, branch: Optional[str], rel_path: str, class_name: str, func_name: str, cases: Optional[List[Dict[str, Any]]]) -> str:
    if cases is None:
        cases = [
            {"nums": [1, 2, 3, 1], "expected": 4},
            {"nums": [2, 7, 9, 3, 1], "expected": 12},
            {"nums": [2, 1, 1, 2], "expected": 4},
            {"nums": [], "expected": 0},
            {"nums": [2], "expected": 2},
            {"nums": [2, 7, 9, 3, 1, 10], "expected": 21},
        ]
    p = json.dumps(rel_path)
    cls = json.dumps(class_name)
    fn = json.dumps(func_name)
    cs = json.dumps(cases)
    body_lines = [
        _build_fetch_repo_snippet(url, branch),
        "import os, json, importlib.util, traceback",
        f"rel_path = {p}",
        "file_path = os.path.join(repo_path, rel_path)",
        "spec = importlib.util.spec_from_file_location('module_under_test', file_path)",
        "mod = importlib.util.module_from_spec(spec)",
        "spec.loader.exec_module(mod)",
        f"cls_name = {cls}",
        f"fn_name = {fn}",
        "target_cls = getattr(mod, cls_name)",
        "target = getattr(target_cls(), fn_name)",
        f"test_cases = {cs}",
        "results = []",
        "passed = 0; failed = 0",
        "for i, case in enumerate(test_cases):",
        "    nums = case.get('nums')",
        "    expected = case.get('expected')",
        "    try:",
        "        got = target(nums)",
        "        ok = (got == expected)",
        "        passed += 1 if ok else 0",
        "        failed += 0 if ok else 1",
        "        results.append({'id': i, 'input': nums, 'expected': expected, 'got': got, 'pass': ok})",
        "    except Exception as e:",
        "        failed += 1",
        "        results.append({'id': i, 'input': nums, 'expected': expected, 'error': str(e), 'trace': traceback.format_exc(), 'pass': False})",
        "summary = {'total': len(test_cases), 'passed': passed, 'failed': failed}",
        "out = {'repo_path': repo_path, 'file': rel_path, 'summary': summary, 'results': results, 'test_code': TEST_CODE_SRC}",
        "print(json.dumps(out))",
    ]
    body = "\n".join(body_lines)
    return f"TEST_CODE_SRC = {json.dumps(body)}\n" + body


def _run_code_in_sandbox(client, code: str) -> Dict[str, Any]:
    sandbox = client.create()
    try:
        resp = sandbox.process.code_run(code)
    finally:
        try:
            sandbox.delete()
        except Exception:
            pass
    text = resp.result or ""
    last = None
    for line in text.splitlines()[::-1]:
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            last = s
            break
    if last:
        try:
            return json.loads(last)
        except Exception:
            pass
    return {"error": f"Sandbox error ({resp.exit_code})", "raw": text}


def main():
    # Read env
    action = os.getenv("DAYTONA_ACTION", "review").lower()
    repo_url = os.getenv("DAYTONA_REPO_URL")
    branch = os.getenv("DAYTONA_BRANCH")
    run_cmd = os.getenv("DAYTONA_RUN_CMD", "python -V")
    test_path = os.getenv("DAYTONA_TEST_PATH")
    test_class = os.getenv("DAYTONA_TEST_CLASS", "Solution")
    test_func = os.getenv("DAYTONA_TEST_FUNC", "rob")
    test_cases = os.getenv("DAYTONA_TEST_CASES")

    api_key = os.getenv("DAYTONA_API_KEY")
    target = os.getenv("DAYTONA_TARGET")
    api_url = os.getenv("DAYTONA_API_URL")

    if not repo_url:
        print(json.dumps({"error": "Set DAYTONA_REPO_URL to a GitHub repo or file URL"}))
        sys.exit(2)

    # Normalize from file URL if needed
    norm = _normalize_github_input(repo_url, branch, test_path)
    repo = norm["repo_url"] or repo_url
    branch = norm["branch"]
    test_path = norm["rel_path"] if action == "test" else test_path

    client = _daytona_client(api_key, target, api_url)

    if action == "review":
        code = _build_review_snippet(repo, branch)
        out = _run_code_in_sandbox(client, code)
        print(json.dumps(out, indent=2))
        return

    if action == "run":
        code = _build_run_snippet(repo, branch, run_cmd)
        out = _run_code_in_sandbox(client, code)
        print(json.dumps(out, indent=2))
        return

    if action == "test":
        cases = None
        if test_cases:
            try:
                cases = json.loads(test_cases)
            except Exception:
                print(json.dumps({"error": "Invalid DAYTONA_TEST_CASES JSON"}))
                sys.exit(2)
        if not test_path:
            print(json.dumps({"error": "Provide DAYTONA_TEST_PATH or use a GitHub file URL"}))
            sys.exit(2)
        code = _build_test_snippet(repo, branch, test_path, test_class, test_func, cases)
        out = _run_code_in_sandbox(client, code)
        print(json.dumps(out, indent=2))
        return

    print(json.dumps({"error": f"Unknown DAYTONA_ACTION: {action}"}))
    sys.exit(2)


if __name__ == "__main__":
    main()
