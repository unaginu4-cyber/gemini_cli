#!/usr/bin/env python3
"""Gemini CLI extension with staged permissions, action queue, MD editor, KB, and TTS."""

import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
KB_FILE = BASE_DIR / "knowledge_base.md"
QUEUE_FILE = BASE_DIR / "action_queue.jsonl"
MCP_FILE = BASE_DIR / "mcp_servers.json"

PERM_LABELS = {
    0: "READ_ONLY (閲覧・API相談のみ)",
    1: "FILE_SAFE (MD/保存・読込のみ)",
    2: "CONFIRM_RUN (確認付き pwsh 実行)",
    3: "AGENT_QUEUE (AI提案キュー＋承認実行)",
}


def load_json_or_default(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def append_queue(item: dict) -> None:
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with QUEUE_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")


def read_queue() -> list[dict]:
    if not QUEUE_FILE.exists():
        return []
    out = []
    for i, line in enumerate(QUEUE_FILE.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            try:
                rec = json.loads(line)
                rec.setdefault("id", i)
                out.append(rec)
            except Exception:
                pass
    return out


def speak_text(text: str, enabled: bool, rate: int) -> None:
    if not enabled or not text.strip():
        return
    safe = text.replace("'", "''")[:400]
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {rate}; $s.Speak('{safe}')"
    )
    subprocess.run(["pwsh", "-NoProfile", "-Command", ps], check=False)


def to_markdown(text: str, title: str = "Note") -> str:
    clean = re.sub(r"\r\n", "\n", text).strip()
    return f"# {title}\n\n- updated: {datetime.now().isoformat(timespec='seconds')}\n\n{clean}\n"


def run_shell_command(cmd: str, perm: int, auto_approve: bool = False) -> int:
    if perm < 2:
        print(f"[拒否] 現在の権限は {perm} ({PERM_LABELS[perm]}) です。/perm 2 以上にしてください。")
        return 1
    print(f"[実行前確認] pwsh -NoProfile -Command {cmd}")
    if not auto_approve:
        ans = input("実行しますか? [y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("キャンセルしました。")
            return 1
    print("[作業開始] /run")
    proc = subprocess.run(["pwsh", "-NoProfile", "-Command", cmd], text=True)
    print(f"[作業終了] /run (exit={proc.returncode})")
    return proc.returncode


def main() -> int:
    perm = 1
    tts_enabled = False
    tts_rate = 0
    last_text = ""

    print("[起動完了] Gemini Agent Shell (段階権限: 0-READ / 1-MD / 2-RUN / 3-QUEUE)")
    print("[待機・受付中] (/perm, /kb, /md, /load, /mcp, /google, /say, /voice, /propose, /queue, /approve, /exit)")

    while True:
        try:
            raw = input(f"[perm={perm} | tts={'on' if tts_enabled else 'off'}]> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[終了]")
            return 0
        if not raw:
            print("[待機・受付中]")
            continue
        if raw in ("/exit", "/quit"):
            print("[終了]")
            return 0

        if raw.startswith("/perm"):
            parts = raw.split()
            if len(parts) == 2 and parts[1] in ("0", "1", "2", "3"):
                perm = int(parts[1])
                print(f"権限変更: {perm} ({PERM_LABELS[perm]})")
            else:
                print(f"現在: {perm} ({PERM_LABELS[perm]})")
            continue

        if raw.startswith("/say"):
            arg = raw[4:].strip().lower()
            if arg == "on":
                tts_enabled = True
            elif arg == "off":
                tts_enabled = False
            elif arg and last_text:
                speak_text(arg, True, tts_rate)
            print(f"音声読み上げ: {'ON' if tts_enabled else 'OFF'}")
            continue

        if raw.startswith("/voice"):
            parts = raw.split()
            if len(parts) == 2:
                try:
                    tts_rate = max(-10, min(10, int(parts[1])))
                except ValueError:
                    pass
            print(f"発話レート: {tts_rate}")
            continue

        if raw.startswith("/kb "):
            sub = raw[4:].strip()
            if sub == "show":
                print(KB_FILE.read_text(encoding="utf-8-sig") if KB_FILE.exists() else "(KBなし)")
            else:
                target = (BASE_DIR / sub).resolve()
                if target.is_file():
                    content = target.read_text(encoding="utf-8-sig", errors="replace")
                    KB_FILE.write_text(to_markdown(content, f"KB: {target.name}"), encoding="utf-8")
                    print(f"KB更新完了: {KB_FILE}")
                else:
                    print(f"見つかりません: {target}")
            continue

        if raw.startswith("/md "):
            parts = raw[4:].strip().split(maxsplit=2)
            if perm < 1:
                print("[拒否] /perm 1 以上が必要です。")
                continue
            if len(parts) >= 2 and parts[0] == "new":
                out = (BASE_DIR / parts[1]).resolve()
                body = parts[2] if len(parts) > 2 else last_text
                out.write_text(to_markdown(body, out.stem), encoding="utf-8")
                print(f"MD保存完了: {out}")
            elif len(parts) >= 3 and parts[0] == "edit":
                out = (BASE_DIR / parts[1]).resolve()
                prev = out.read_text(encoding="utf-8-sig", errors="replace") if out.exists() else ""
                out.write_text(prev + "\n" + parts[2] + "\n", encoding="utf-8")
                print(f"MD追記完了: {out}")
            else:
                print("使い方: /md new <file.md> [text] | /md edit <file.md> <text>")
            continue

        if raw.startswith("/load "):
            target = (BASE_DIR / raw[6:].strip()).resolve()
            if target.is_file():
                last_text = target.read_text(encoding="utf-8-sig", errors="replace")
                print(f"読込完了 ({len(last_text)}文字): {target}")
            else:
                print(f"見つかりません: {target}")
            continue

        if raw.startswith("/mcp"):
            cfg = load_json_or_default(MCP_FILE, {"servers": []})
            print(json.dumps(cfg, ensure_ascii=False, indent=2))
            continue

        if raw.startswith("/google"):
            key_ok = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
            try:
                with urllib.request.urlopen("https://generativelanguage.googleapis.com", timeout=10) as r:
                    status = r.status
            except Exception as e:
                status = f"err({e})"
            print(f"Google API key={key_ok} / reach={status}")
            continue

        if raw.startswith("/propose "):
            if perm < 3:
                print("[拒否] AI干渉キューを使うには /perm 3 に上げてください。")
                continue
            cmd = raw[9:].strip()
            rec = {
                "id": len(read_queue()) + 1,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "cmd": cmd,
                "status": "pending",
            }
            append_queue(rec)
            print(f"キュー登録: id={rec['id']} cmd={cmd}")
            continue

        if raw == "/queue":
            for rec in read_queue():
                print(f"  #{rec.get('id')} [{rec.get('status')}] {rec.get('cmd')}")
            continue

        if raw.startswith("/approve "):
            target_id = raw[9:].strip()
            recs = read_queue()
            matched = [r for r in recs if str(r.get("id")) == target_id]
            if not matched:
                print("対象IDが見つかりません。")
                continue
            cmd = matched[0]["cmd"]
            rc = run_shell_command(cmd, perm=max(perm, 2), auto_approve=False)
            for r in recs:
                if str(r.get("id")) == target_id:
                    r["status"] = "executed" if rc == 0 else "failed"
            QUEUE_FILE.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8")
            continue

        if raw.startswith("/run "):
            run_shell_command(raw[5:], perm=perm, auto_approve=False)
            continue

        last_text = raw
        print(f"[メモ保持] {raw[:120]}")
        speak_text(raw, tts_enabled, tts_rate)


if __name__ == "__main__":
    raise SystemExit(main())