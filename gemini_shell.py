#!/usr/bin/env python3
"""Interactive Gemini CLI with persistent model prompt, command reference, and extra ops."""

import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

API_BASE_RAW = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_SYSTEM_INSTRUCTION = (
    "日本語で回答してください。技術的な質問には具体的な手順と確認ポイントを添えてください。"
)

CMD_REF_LIST = (
    "/help, /cmds, /list, /updates, /models, /sys, /ctx, /history, "
    "/pwd, /cd, /ls, /cat, /tail, /grep, /save, /model, /clear, /errors, "
    "/online, /web, /open, /run, /exit"
)

def sanitize_url_or_value(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"https?://[^\s\]\)\"']+", s)
    if m:
        s = m.group(0)
    return s.strip().strip('"').strip("'").strip("[]").strip()

def get_api_base() -> str:
    env_base = os.environ.get("GEMINI_API_BASE") or API_BASE_RAW
    cleaned = sanitize_url_or_value(env_base)
    if not cleaned.startswith(("https://", "http://")):
        cleaned = API_BASE_RAW
    return cleaned.rstrip("/")

def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = sanitize_url_or_value(v)
        if k and k not in os.environ:
            os.environ[k] = v

def strip_code_fences(text: str) -> str:
    stripped = text.strip()
    m = re.match(r"^```[A-Za-z0-9_-]*\r?\n([\s\S]*?)\r?\n```$", stripped)
    return m.group(1) if m else text

def resolve_target(arg: str) -> Path:
    raw = sanitize_url_or_value(arg)
    p = Path(raw)
    return p.resolve() if p.is_absolute() else (Path.cwd() / p).resolve()

def list_models(api_key: str) -> list[str]:
    url = f"{get_api_base()}?key={sanitize_url_or_value(api_key)}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    names = []
    for m in body.get("models") or []:
        if "generateContent" in (m.get("supportedGenerationMethods") or []):
            name = str(m.get("name", "")).removeprefix("models/")
            if name:
                names.append(name)
    return names

def ask_gemini(api_key: str, model: str, history: list[dict], system_instruction: str) -> str:
    clean_model = sanitize_url_or_value(model).removeprefix("models/")
    url = f"{get_api_base()}/{clean_model}:generateContent"
    payload = {"contents": history}
    if system_instruction.strip():
        payload["systemInstruction"] = {"parts": [{"text": system_instruction.strip()}]}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "x-goog-api-key": sanitize_url_or_value(api_key),
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    cands = body.get("candidates") or []
    if not cands:
        raise RuntimeError("No candidates returned.")
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if "text" in p)

def cmd_updates(cli_dir: Path, limit: int = 10) -> None:
    hist_dir = cli_dir / "history_backups"
    ledger = hist_dir / "history.jsonl"
    print(f"--- アップデート履歴 ({hist_dir}) ---")
    if ledger.is_file():
        for raw in ledger.read_text(encoding="utf-8-sig", errors="replace").splitlines()[-limit:]:
            print(" ", raw[:160])
    if hist_dir.is_dir():
        baks = sorted(hist_dir.glob("gemini_shell_*.py"), key=lambda p: p.stat().st_mtime, reverse=True)
        for b in baks[:limit]:
            mt = datetime.fromtimestamp(b.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            print(f"  - {b.name} ({b.stat().st_size}B / {mt})")

def cmd_online(arg: str) -> None:
    url = sanitize_url_or_value(arg) if arg.strip() else "https://www.google.com"
    if not url.startswith(("https://", "http://")):
        url = "https://" + url
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "GeminiShell/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        print(f"オンラインOK: {url} (HTTP {resp.status})")

def cmd_web(arg: str) -> None:
    url = sanitize_url_or_value(arg)
    if not url:
        print("使い方: /web <url>")
        return
    if not url.startswith(("https://", "http://")):
        url = "https://" + url
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "GeminiShell/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read(200_000)
        text = raw.decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
        tm = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
        title = html.unescape(re.sub(r"\s+", " ", tm.group(1)).strip()) if tm else "(titleなし)"
        body = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", text, flags=re.IGNORECASE)
        body = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body))).strip()
        print(f"URL   : {url}\nSTATUS: HTTP {resp.status}\nTITLE : {title}\n抜粋  : {body[:1200]}")


# --- NETCHECK & RETRY HELPERS ---
import json as _json
import time as _time
import urllib.error as _urlerr
import urllib.request as _urlreq

NETCHECK_STATE_FILE = Path(__file__).resolve().parent / "last_netcheck.json"

def _sanitize_url_local(raw: str) -> str:
    import re as _re
    s = (raw or "").strip()
    m = _re.search(r"https?://[^\s\]\)\"']+", s)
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
    print("\n=== 初回ネットワーク＆機能接続テスト チェックリスト ===")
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
        print(f"  \r  {icon} {item['id']}. {item['name']} -> {item['detail']}", flush=True)
    passed = sum(1 for c in checks if c["ok"])
    print(f"=== 結果: {passed}/{len(checks)} 通過 ===\n")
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

def main() -> int:
    cli_dir = Path(__file__).resolve().parent
    load_dotenv(cli_dir / ".env")
    load_dotenv(Path.cwd() / ".env")
    api_key = sanitize_url_or_value(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "")
    if not api_key:
        print("Error: GEMINI_API_KEY が見つかりません。", file=sys.stderr)
        return 2
    model = sanitize_url_or_value(os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL).removeprefix("models/") or DEFAULT_MODEL
    system_instruction = os.environ.get("GEMINI_SYSTEM_INSTRUCTION") or DEFAULT_SYSTEM_INSTRUCTION
    history = []
    last_failed_action = None
    if "--netcheck" in sys.argv:
        run_netcheck_checklist(api_key, get_api_base() if "get_api_base" in globals() else API_BASE_RAW, animate=True)

    last_reply = ""

    print(f"Gemini Shell 起動完了 [model={model}] (参照一覧: {CMD_REF_LIST})")
    print("[待機・受付中] コマンドまたは質問を入力してください。")

    while True:
        try:
            prompt = input(f"[{Path.cwd()} | {model}]> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[終了] Gemini Shell を終了します。")
            return 0
        if not prompt:
            print("[待機・受付中]")
            continue
        if prompt in ("/exit", "/quit"):
            print("[終了] Gemini Shell を終了します。")
            return 0
        if prompt == "/cmds":
            print(f"参照一覧: ({CMD_REF_LIST})")
            continue
        if prompt == "/ctx":
            print(f"model={model}\napi_base={get_api_base()}\ncwd={Path.cwd()}\nhistory={len(history)}")
            continue
        if prompt == "/updates" or prompt.startswith("/updates "):
            cmd_updates(cli_dir)
            continue
        if prompt == "/list" or prompt.startswith("/list "):
            kind = prompt[5:].strip().lower() or "all"
            if kind in ("cmds", "all"):
                print(f"[一覧:cmds] ({CMD_REF_LIST})")
            if kind in ("files", "all"):
                for p in sorted(Path.cwd().iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                    print(f"  {'[DIR] ' if p.is_dir() else '      '}{p.name}")
            if kind in ("backups", "all"):
                cmd_updates(cli_dir, limit=5)
            continue
        if prompt == "/online" or prompt.startswith("/online "):
            try:
                cmd_online(prompt[7:])
            except Exception as e:
                print(f"接続失敗: {e}")
            continue
        if prompt == "/web" or prompt.startswith("/web "):
            try:
                cmd_web(prompt[4:])
            except Exception as e:
                print(f"取得失敗: {e}")
            continue
        if prompt == "/open" or prompt.startswith("/open "):
            url = sanitize_url_or_value(prompt[5:])
            if url:
                if not url.startswith(("https://", "http://")):
                    url = "https://" + url
                webbrowser.open(url)
                print(f"ブラウザで開きました: {url}")
            continue
        if prompt == "/pwd":
            print(Path.cwd())
            continue
        if prompt == "/cd" or prompt.startswith("/cd "):
            t = resolve_target(prompt[3:])
            if t.is_dir():
                os.chdir(t)
                print(Path.cwd())
            else:
                print(f"フォルダが見つかりません: {t}")
            continue
        if prompt == "/ls":
            for p in sorted(Path.cwd().iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                print(f"  {'[DIR] ' if p.is_dir() else '      '}{p.name}")
            continue
                if prompt == "/netcheck":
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

        if prompt == "/clear":
            history.clear()
            last_reply = ""
            print("会話履歴をクリアしました。")
            continue
        if prompt == "/model" or prompt.startswith("/model "):
            m = sanitize_url_or_value(prompt[6:]).removeprefix("models/")
            if m:
                model = m
            print(f"model={model}")
            continue
        if prompt == "/sys" or prompt.startswith("/sys "):
            a = prompt[4:].strip()
            if a == "clear":
                system_instruction = ""
            elif a:
                system_instruction = a
            print(f"system={system_instruction or '(なし)'}")
            continue
        if prompt == "/models":
            print("[作業開始] /models")
            try:
                print("\n".join(list_models(api_key)))
            except Exception as e:
                print(f"Error: {e}", file=sys.stderr)
            print("[作業終了] /models")
            continue
        if prompt == "/save" or prompt.startswith("/save "):
            if not last_reply:
                print("保存する直前の応答がありません。")
                continue
            t = resolve_target(prompt[5:])
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text(strip_code_fences(last_reply), encoding="utf-8")
            print(f"保存完了: {t}")
            continue
        if prompt == "/cat" or prompt.startswith("/cat "):
            t = resolve_target(prompt[4:])
            if t.is_file():
                lines = t.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                print("\n".join(f"{i+1:4d}: {l}" for i, l in enumerate(lines))[:12000])
            else:
                print(f"見つかりません: {t}")
            continue
        if prompt.startswith("/run!"):
            cmd = prompt[5:].strip()
            if cmd:
                print("[作業開始] /run!")
                proc = subprocess.run(["pwsh", "-NoProfile", "-Command", cmd], text=True)
                print(f"[作業終了] /run! (exit={proc.returncode})")
            continue
        if prompt == "/run" or prompt.startswith("/run "):
            cmd = prompt[4:].strip()
            if cmd:
                print(f"[実行前確認] pwsh -NoProfile -Command {cmd}")
                if input("実行しますか? [y/N]: ").strip().lower() in ("y", "yes"):
                    print("[作業開始] /run")
                    proc = subprocess.run(["pwsh", "-NoProfile", "-Command", cmd], text=True)
                    print(f"[作業終了] /run (exit={proc.returncode})")
                else:
                    print("キャンセルしました。")
            continue

        print(f"[作業開始] Gemini API 送信 (model={model})")
        history.append({"role": "user", "parts": [{"text": prompt}]})
        try:
            reply = ask_gemini(api_key, model, history, system_instruction)
        except Exception as e:
            history.pop()
            print(f"[作業終了:エラー] {e}", file=sys.stderr)
            continue
        last_reply = reply
        history.append({"role": "model", "parts": [{"text": reply}]})
        print(f"\n{reply}\n[作業終了] [待機・受付中]")

if __name__ == "__main__":
    raise SystemExit(main())