# AI HANDOFF

Status: in_progress

## 2026-12-15 監査対応
- P0: 次節予測の欠落（残り試合が次節を塞ぐ問題）、完了試合のリーグ絞り込み、日次更新の鮮度表示を修正（PR #1マージ済み）。
- P1: 本番で死んでいたオンデマンドモデルAPI（/model/status, /model/predict）を削除し、Next.js 14→16.5.1 / React 19へ更新、ESLint flat config追加（PR #2マージ済み）。
- モデルv3: Elo差+リーグダミー特徴量、温度スケーリング校正、今シーズン結果のチーム名対応付け修正（従来は今シーズン結果が直近成績に反映されていなかった）、運用成績・リーグ別成績・確率帯別的中率の表示。
  - ホールドアウト（834試合）: Accuracy 44.2%、Log Loss 1.034（旧モデル 40.6% / 1.144）。
  - 学習は `python -m ml.train_lightgbm`（履歴CSV+今シーズン結果から再現可能）。

## 手動対応が必要（GitHub App権限でworkflow編集不可）
1. `.github/workflows/update-data.yml` のcron `37 0 * * *` → `37 15 * * *`
2. `.github/workflows/ci.yml` のfrontend-buildに `npm run lint` ステップ追加

## 残課題
- 監督38/96クラブ・選手スカッド確認38/96クラブのデータ完全性（実データ取得元の制約。架空データで埋めない）。
- `__pycache__` 追跡ファイル51件の除去。
- 完了試合APIのページネーションは実装済み。frontendのfetchキャッシュ最適化は未実施。
