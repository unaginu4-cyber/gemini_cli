# ジェミニシェル エージェント / Gemini Shell Agent (gemini_cli)

Public local command-line shell and agent toolkit for Windows PowerShell (pwsh.exe) and WSL (日英併記 / Bilingual JA & EN).  
Windows PowerShell (pwsh.exe) および WSL 向けの公開ローカル CLI エージェントです。

> Note: 独自実装のローカル CLI であり、Google 公式 @google/gemini-cli とは別物です。 / Standalone local CLI, distinct from Google's official @google/gemini-cli.

## 主な構成 / Components

- gemini_shell.py: 対話型 CLI エントリ (gsh) / Interactive CLI entry (gsh)
- gemini_shell_agent.py: エージェント実行・ワークフロー制御 / Agent runner and workflow logic
- egister_program.ps1: スクリプト登録および programs_registry.jsonl 台帳管理 / Script registration and ledger helper
- quick_diag.ps1: クイック診断スクリプト / Quick diagnostics script
- 	ool_check.py: ツール・ヘルスチェック / Tool and health check helper