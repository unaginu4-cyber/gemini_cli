# ジェミニシェル エージェント / Gemini Shell Agent (gemini_cli)

Windows PowerShell (pwsh.exe) および WSL 向けのローカル CLI エージェントです。  
A local command-line shell and agent toolkit for Windows PowerShell (pwsh.exe) and WSL.

## 主な構成 / Components

- gemini_shell.py: 対話型 CLI エントリ (gsh) / Interactive CLI entry (gsh)
- gemini_shell_agent.py: エージェント実行・ワークフロー制御 / Agent runner and workflow logic
- egister_program.ps1: スクリプト登録および programs_registry.jsonl 台帳管理 / Script registration and ledger helper
- quick_diag.ps1: クイック診断スクリプト / Quick diagnostics script
- 	ool_check.py: ツール・ヘルスチェック / Tool and health check helper