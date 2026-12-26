#!/usr/bin/env python3
"""Patch gemini_shell.py to add animated /netcheck checklist and /retry command."""

import sys
import time
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "gemini_shell.py"

HELPER_BLOCK = '''
# --- NETCHECK & RETRY HELPERS ---
import json as _json
import time as _time
import urllib.error as _urlerr
import urllib.request as _urlreq

NETCHECK_STATE_FILE = Path(__file__).resolve().parent / "last_netcheck.json"

def _sanitize_url_local(raw: str) -> str:
    import re as _re
    s = (raw or "").strip()
    m = _re.search(r"https?://[^\\s\\]\\)\\"']+", s)
    if m:
        s = m.group(0)
    return s.strip().strip('"').strip("'").strip("[]").strip()

def _probe_url(url: str, method: str = "HEAD", timeout: int = 12) -> tuple[bool, str]:
    clean = _sanitize_url_local(url)
    if not clean.startswith(("https://", "http://")):
        return False, f"invalid url: {clean}"
    req = _urlreq.Request(clean, method=method, headers={"User-Agent": "GeminiShell-NetCheck/1.0"})
    try:
        with _urlreq.urlopen(req, timeout=timeout) as resp:
            return True, f"HTTP {resp.status}"
    except _urlerr.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"

def run_netcheck_checklist(api_key: str, api_base: str, animate: bool = True) -> list[dict]:
    clean_base = _sanitize_url_local(api_base).rstrip("/")
    checks = [
        {"id": 1, "name": "外部インターネット接続", "target": "https://www.google.com", "kind": "http_head"},
        {"id": 2, "name": "Gemini API ベース到達", "target": clean_base, "kind": "http_head"},
        {"id": 3, "name": "Gemini API モデル一覧", "target": f"{clean_base}?key={_sanitize_url_local(api_key)}", "kind": "models_json"},
        {"id": 4, "name": "Web ページ取得 (/web)", "target": "https://ai.google.dev/", "kind": "http_get"},
        {"id": 5, "name": "MCP 設定ファイル検証", "target": str(Path(__file__).resolve().parent / "mcp_servers.json"), "kind": "mcp_json"},
    ]
    print("\\n=== 初回ネットワーク＆機能接続テスト チェックリスト ===")
    for item in checks:
        mark = "[ ]" if animate else "[?]"
        print(f"  {mark} {item['id']}. {item['name']} ... 確認中", flush=True)
        if animate:
            _time.sleep(0.18)
        t0 = _time.perf_counter()
        ok, detail = _execute_single_check(item)
        ms = int((_time.perf_counter() - t0) * 1000)
        item["ok"] = ok
        item["detail"] = f"{detail} ({ms}ms)"
        icon = "[x]" if ok else "[!]"
        print(f"  \\r  {icon} {item['id']}. {item['name']} -> {item['detail']}", flush=True)
    passed = sum(1 for c in checks if c["ok"])
    print(f"=== 結果: {passed}/{len(checks)} 通過 ===\\n")
    NETCHECK_STATE_FILE.write_text(_json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
    return checks

def _execute_single_check(item: dict) -> tuple[bool, str]:
    kind = item["kind"]
    target = item["target"]
    if kind == "http_head":
        return _probe_url(target, method="HEAD")
    if kind == "http_get":
        return _probe_url(target, method="GET")
    if kind == "models_json":
        ok, info = _probe_url(target, method="GET", timeout=20)
        if not ok:
            return False, info
        try:
            req = _urlreq.Request(target, method="GET")
            with _urlreq.urlopen(req, timeout=20) as resp:
                data = _json.loads(resp.read().decode("utf-8"))
            count = len(data.get("models") or [])
            return True, f"models={count}"
        except Exception as e:
            return False, f"JSON解析失敗: {e}"
    if kind == "mcp_json":
        p = Path(target)
        if not p.exists():
            return False, "未作成 (optional)"
        try:
            data = _json.loads(p.read_text(encoding="utf-8-sig"))
            srv = len(data.get("servers") or [])
            return True, f"servers={srv}"
        except Exception as e:
            return False, f"JSON不正: {e}"
    return False, "unknown kind"

def load_netcheck_state() -> list[dict]:
    if not NETCHECK_STATE_FILE.exists():
        return []
    try:
        return _json.loads(NETCHECK_STATE_FILE.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
# --- END NETCHECK & RETRY HELPERS ---
'''

def main() -> int:
    if not TARGET.exists():
        print(f"Target not found: {TARGET}", file=sys.stderr)
        return 2
    src = TARGET.read_text(encoding="utf-8-sig")
    if "run_netcheck_checklist" in src:
        print("Already patched.")
        return 0
    bak = TARGET.with_suffix(".py.netcheck_bak")
    bak.write_text(src, encoding="utf-8")

    anchor = "def main() -> int:"
    if anchor not in src:
        print("Anchor not found in gemini_shell.py", file=sys.stderr)
        return 1
    patched = src.replace(anchor, HELPER_BLOCK + "\n" + anchor, 1)

    hook = '''    last_failed_action = None
    if "--netcheck" in sys.argv:
        run_netcheck_checklist(api_key, get_api_base() if "get_api_base" in globals() else API_BASE_RAW, animate=True)
'''
    if "history = []" in patched:
        patched = patched.replace("history = []", "history = []\n" + hook, 1)

    cmd_hook = '''        if prompt == "/netcheck":
            run_netcheck_checklist(api_key, get_api_base() if "get_api_base" in globals() else API_BASE_RAW, animate=True)
            continue
        if prompt == "/retry" or prompt.startswith("/retry "):
            arg = prompt[6:].strip().lower() or "failed"
            checks = load_netcheck_state()
            if arg in ("all", "failed") and checks:
                targets = checks if arg == "all" else [c for c in checks if not c.get("ok")]
                if not targets:
                    print("[retry] 失敗項目はありません (全件通過済み)。")
                    continue
                print(f"[retry] {len(targets)} 件を再テストします...")
                for c in targets:
                    ok, detail = _execute_single_check(c)
                    c["ok"] = ok
                    c["detail"] = detail
                    print(f"  [{'x' if ok else '!'}] {c['id']}. {c['name']} -> {detail}")
                NETCHECK_STATE_FILE.write_text(_json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
            elif arg.isdigit() and checks:
                idx = int(arg)
                matched = [c for c in checks if c.get("id") == idx]
                if not matched:
                    print(f"[retry] ID {idx} が見つかりません。")
                    continue
                c = matched[0]
                ok, detail = _execute_single_check(c)
                c["ok"] = ok
                c["detail"] = detail
                print(f"  [{'x' if ok else '!'}] {c['id']}. {c['name']} -> {detail}")
                NETCHECK_STATE_FILE.write_text(_json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
            elif last_failed_action:
                print(f"[retry] 直前失敗を再実行: {last_failed_action}")
                prompt = last_failed_action
            else:
                print("[retry] 対象がありません。先に /netcheck を実行してください。")
            continue
'''
    if 'if prompt == "/clear":' in patched:
        patched = patched.replace('if prompt == "/clear":', cmd_hook + '\n        if prompt == "/clear":', 1)

    TARGET.write_text(patched, encoding="utf-8")
    print(f"Patched: {TARGET} (backup: {bak.name})")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())