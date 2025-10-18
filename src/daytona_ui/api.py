import os
import json
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Load .env
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    pass


app = FastAPI(title="Daytona Repo UI", version="0.1.0")


def _daytona_client(api_key: Optional[str], target: Optional[str], api_url: Optional[str]):
    try:
        from daytona import Daytona, DaytonaConfig  # type: ignore
    except Exception as e:  # pragma: no cover
        raise HTTPException(status_code=500, detail=f"Daytona SDK not installed: {e}")

    key = api_key or os.getenv("DAYTONA_API_KEY")
    if not key:
        raise HTTPException(status_code=400, detail="Missing Daytona API key. Provide api_key or set DAYTONA_API_KEY env var.")

    cfg_kwargs: Dict[str, Any] = {"api_key": key}
    tgt = target or os.getenv("DAYTONA_TARGET")
    if tgt:
        cfg_kwargs["target"] = tgt
    api = api_url or os.getenv("DAYTONA_API_URL")
    if api:
        cfg_kwargs["api_url"] = api

    from daytona import DaytonaConfig  # type: ignore
    cfg = DaytonaConfig(**cfg_kwargs)
    from daytona import Daytona  # type: ignore
    return Daytona(cfg)


def _normalize_github_input(url: str, branch: Optional[str], path: Optional[str] = None) -> Dict[str, Optional[str]]:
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
    # 'cases' may be None. In that situation, we will infer cases heuristically
    # based on function name, file path, and parameter names.
    p = json.dumps(rel_path)
    cls = json.dumps(class_name)
    fn = json.dumps(func_name)
    # ensure Python-side None instead of JSON null when no cases provided
    cs = "None" if cases is None else json.dumps(cases)
    body_lines = [
        _build_fetch_repo_snippet(url, branch),
        "import os, json, importlib.util, traceback, inspect",
        f"rel_path = {p}",
        "file_path = os.path.join(repo_path, rel_path)",
        "spec = importlib.util.spec_from_file_location('module_under_test', file_path)",
        "mod = importlib.util.module_from_spec(spec)",
        "spec.loader.exec_module(mod)",
        f"cls_name = {cls}",
        f"fn_name = {fn}",
        "target_cls = getattr(mod, cls_name)",
        "# Resolve target function with fallbacks if attribute is missing",
        "try:",
        "    target = getattr(target_cls(), fn_name)",
        "except AttributeError:",
        "    # Heuristic: map common LeetCode filenames to function names",
        "    if rel_path.endswith('/186.py') or rel_path.endswith('186.py'):",
        "        fn_name = 'reverseWords'",
        "    else:",
        "        # Fallback to the first public callable on Solution",
        "        cand = [n for n in dir(target_cls) if not n.startswith('_') and callable(getattr(target_cls(), n, None))]",
        "        if cand:",
        "            fn_name = cand[0]",
        "    target = getattr(target_cls(), fn_name)",
        f"user_cases = {cs}",
        "# Heuristic test-case inference when user_cases is None",
        "def _infer_cases(fn_name, rel_path, target):",
        "    try:",
        "        sig = inspect.signature(target)",
        "        params = [p.name for p in sig.parameters.values() if p.name != 'self']",
        "    except Exception:",
        "        params = []",
        "    # Known patterns (e.g., LeetCode 198 House Robber)",
        "    if fn_name == 'rob' or rel_path.endswith('/198.py') or rel_path.endswith('198.py'):",
        "        return [",
        "            {'nums':[1,2,3,1],'expected':4},",
        "            {'nums':[2,7,9,3,1],'expected':12},",
        "            {'nums':[2,1,1,2],'expected':4},",
        "            {'nums':[],'expected':0},",
        "            {'nums':[2],'expected':2},",
        "            {'nums':[2,7,9,3,1,10],'expected':21},",
        "        ]",
        "    # LeetCode 186 Reverse Words in a String II (in-place on list of chars)",
        "    if fn_name == 'reverseWords' or rel_path.endswith('/186.py') or rel_path.endswith('186.py'):",
        "        return [",
        "            {'s': list(''), 'after_expected': ''},",
        "            {'s': list('a'), 'after_expected': 'a'},",
        "            {'s': list('abba'), 'after_expected': 'abba'},",
        "            {'s': list('the sky is blue'), 'after_expected': 'blue is sky the'},",
        "        ]",
        "    # Generic guesses by param naming",
        "    def _wrap(val):",
        "        # no expected known; these will be demo cases",
        "        return val if isinstance(val, dict) else {'args': val}",
        "    if len(params) == 1:",
        "        p = params[0].lower() if params else ''",
        "        if p in ('nums','arr','prices','heights','stones'):",
        "            return [{'nums':[]},{'nums':[1]},{'nums':[1,2,3]},{'nums':[2,7,9,3,1]}]",
        "        if p in ('s','str','text','word'):",
        "            return [{'s':''},{'s':'a'},{'s':'abba'},{'s':'leetcode'}]",
        "        # Fallback single-int",
        "        return [{'n':0},{'n':1},{'n':10}]",
        "    if len(params) == 2:",
        "        a,b = [q.lower() for q in params]",
        "        if a in ('nums','arr') and b in ('target','k'):",
        "            return [{'nums':[2,7,11,15],'target':9},{'nums':[1,2,3,4],'k':2}]",
        "        return [{params[0]:1, params[1]:1}, {params[0]:2, params[1]:3}]",
        "    # Unknown; return an empty list",
        "    return []",
        "",
        "test_cases = user_cases if user_cases is not None else _infer_cases(fn_name, rel_path, target)",
        "results = []",
        "passed = 0; failed = 0",
        "def _call_with_case(case):",
        "    # Support dict style cases mapping param->value",
        "    try:",
        "        sig = inspect.signature(target)",
        "        bound = sig.bind_partial()",
        "        for k,v in (case.items() if isinstance(case, dict) else []):",
        "            if k in sig.parameters: bound.arguments[k]=v",
        "        return target(*bound.args, **bound.kwargs)",
        "    except Exception:",
        "        # fallback common param names",
        "        if isinstance(case, dict):",
        "            for key in ('nums','arr','s','n'):",
        "                if key in case:",
        "                    return target(case[key])",
        "        raise",
        "",
        "validate = False",
        "validate_after = False",
        "if test_cases and isinstance(test_cases[0], dict):",
        "    if 'expected' in test_cases[0]:",
        "        validate = True",
        "    elif 'after_expected' in test_cases[0]:",
        "        validate_after = True",
        "for i, case in enumerate(test_cases):",
        "    try:",
        "        got = _call_with_case(case)",
        "        after = None",
        "        if got is None and isinstance(case, dict) and 's' in case:",
        "            try:",
        "                # Join list-of-chars for readability if applicable",
        "                if isinstance(case['s'], list) and (not case['s'] or isinstance(case['s'][0], str)):",
        "                    after = ''.join(case['s'])",
        "                else:",
        "                    after = case['s']",
        "            except Exception:",
        "                after = case.get('s')",
        "        if validate:",
        "            expected = case.get('expected')",
        "            ok = (got == expected)",
        "            passed += 1 if ok else 0",
        "            failed += 0 if ok else 1",
        "            rec = {'id': i, 'input': case, 'expected': expected, 'got': got, 'pass': ok}",
        "            if after is not None: rec['after'] = after",
        "            results.append(rec)",
        "        else:",
        "            if validate_after:",
        "                exp_after = case.get('after_expected')",
        "                ok = (after == exp_after)",
        "                passed += 1 if ok else 0",
        "                failed += 0 if ok else 1",
        "                rec = {'id': i, 'input': case, 'after': after, 'after_expected': exp_after, 'pass': ok}",
        "                results.append(rec)",
        "            else:",
        "                rec = {'id': i, 'input': case, 'got': got}",
        "                if after is not None: rec['after'] = after",
        "                results.append(rec)",
        "    except Exception as e:",
        "        failed += 1",
        "        results.append({'id': i, 'input': case, 'error': str(e), 'trace': traceback.format_exc(), 'pass': False})",
        "summary = {'total': len(test_cases), 'passed': (passed if (validate or validate_after) else None), 'failed': (failed if (validate or validate_after) else None), 'validated': (validate or validate_after)}",
        "out = {'repo_path': repo_path, 'file': rel_path, 'summary': summary, 'results': results, 'test_code': TEST_CODE_SRC}",
        "print(json.dumps(out))",
    ]
    body = "\n".join(body_lines)
    return f"TEST_CODE_SRC = {json.dumps(body)}\n" + body


class ReviewReq(BaseModel):
    url: str
    branch: Optional[str] = None
    api_key: Optional[str] = None
    target: Optional[str] = None
    api_url: Optional[str] = None


class RunReq(ReviewReq):
    cmd: str = Field(default="python -V")


class TestReq(ReviewReq):
    path: Optional[str] = None
    class_name: str = Field(default="Solution")
    func_name: str = Field(default="rob")
    cases: Optional[List[Dict[str, Any]]] = None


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
    raise HTTPException(status_code=500, detail=f"Sandbox error ({resp.exit_code}): {resp.result}")


# Note: Review endpoint removed per request


@app.post("/api/run")
def api_run(r: RunReq):
    client = _daytona_client(r.api_key, r.target, r.api_url)
    norm = _normalize_github_input(r.url, r.branch, None)
    code = _build_run_snippet(norm["repo_url"] or r.url, norm["branch"], r.cmd)
    return _run_code_in_sandbox(client, code)


@app.post("/api/test")
def api_test(r: TestReq):
    client = _daytona_client(r.api_key, r.target, r.api_url)
    norm = _normalize_github_input(r.url, r.branch, r.path)
    repo_url = norm["repo_url"] or r.url
    branch = norm["branch"]
    rel_path = norm["rel_path"]
    if not rel_path:
        raise HTTPException(status_code=400, detail="Path is required. Provide a relative path or a GitHub file URL.")
    code = _build_test_snippet(repo_url, branch, rel_path, r.class_name, r.func_name, r.cases)
    return _run_code_in_sandbox(client, code)


# Serve static UI
static_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "web")
if os.path.isdir(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
