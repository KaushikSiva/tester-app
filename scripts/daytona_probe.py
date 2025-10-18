#!/usr/bin/env python3
import sys
import os
import json
from urllib.parse import urlparse


def build_probe_snippet(url: str) -> str:
    host = urlparse(url).hostname or "example.com"
    u = json.dumps(url)
    h = json.dumps(host)
    lines = [
        "import sys, subprocess, json",
        "# ensure httpx is available",
        "try:",
        "    import httpx",
        "except Exception:",
        "    subprocess.call([sys.executable, '-m', 'pip', 'install', '-q', 'httpx'])",
        "    import httpx",
        f"url = {u}",
        f"host = {h}",
        "result = {\"http\": {}, \"ping\": {}}",
        "# HTTP probe",
        "try:",
        "    r = httpx.get(url, timeout=10)",
        "    result['http'] = {'ok': r.status_code < 500, 'status': r.status_code, 'len': len(r.text), 'snippet': r.text[:200]}",
        "except Exception as e:",
        "    result['http'] = {'ok': False, 'error': str(e)}",
        "# ping probe (may be unavailable)",
        "try:",
        "    p = subprocess.run(['ping', '-c', '1', host], capture_output=True, text=True, timeout=10)",
        "    result['ping'] = {'ok': p.returncode == 0, 'returncode': p.returncode, 'stdout': (p.stdout or '')[:200], 'stderr': (p.stderr or '')[:200]}",
        "except Exception as e:",
        "    result['ping'] = {'ok': False, 'error': str(e)}",
        "print(json.dumps(result))",
    ]
    return "\n".join(lines)


def main():
    # Load .env if present
    try:
        from dotenv import load_dotenv  # type: ignore
        load_dotenv()
    except Exception:
        pass
    try:
        from daytona import Daytona, DaytonaConfig
    except Exception:
        print("Daytona SDK not installed. Install with: pip install daytona")
        sys.exit(2)

    url = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"

    key = os.getenv("DAYTONA_API_KEY")
    tgt = os.getenv("DAYTONA_TARGET")
    api = os.getenv("DAYTONA_API_URL")
    if not key:
        print("Missing Daytona API key. Set DAYTONA_API_KEY env var.")
        sys.exit(2)

    cfg_kwargs = {"api_key": key}
    if tgt:
        cfg_kwargs["target"] = tgt
    if api:
        cfg_kwargs["api_url"] = api
    cfg = DaytonaConfig(**cfg_kwargs)
    client = Daytona(cfg)
    sandbox = client.create()
    try:
        code = build_probe_snippet(url)
        resp = sandbox.process.code_run(code)
    finally:
        try:
            sandbox.delete()  # best-effort cleanup
        except Exception:
            pass
    if resp.exit_code != 0:
        print(f"Sandbox error: {resp.exit_code} {resp.result}")
        sys.exit(resp.exit_code)

    try:
        data = json.loads(resp.result.strip())
    except Exception:
        print(resp.result)
        sys.exit(1)

    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
