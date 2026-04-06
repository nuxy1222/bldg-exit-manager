# 退室管理システム

ビル1階受付で使っている「赤 / 白」の札をデジタル化するための Web アプリです。

この実装は **Python 標準ライブラリだけ** で動きます。追加ライブラリのインストールは不要です。

## できること

- 受付タブレットで団体札をタップして白 / 赤を切り替え
- 変更時刻、団体名、変更前後、操作者をログに保存
- 管理画面から現在状態の確認と外部からの修正
- 全団体が赤になった時の特別表示
- 毎日 22:00 に白札が残っていれば通知
- 管理画面から通知テスト送信

## 技術構成

- Python 3.11+
- `http.server`
- `sqlite3`
- `smtplib`
- `urllib.request`
- フロントはビルド不要の HTML / CSS / JavaScript

## 起動手順

```bash
cd /path/to/bldg-exit-manager
cp .env.example .env
python3 server.py
```

起動後:

- ログイン画面: `http://localhost:3000/`
- 受付画面: `http://localhost:3000/reception`
- 管理画面: `http://localhost:3000/admin`

## 初期パスワード

環境変数を設定しない場合の既定値:

- 受付端末: `tablet1234`
- 管理者: `admin1234`

本番運用前に必ず変更してください。

## 環境変数

### 基本

- `PORT`: 待ち受けポート
- `TIMEZONE`: タイムゾーン。既定値は `Asia/Tokyo`
- `APP_SECRET`: 認証 Cookie 署名用の秘密文字列
- `ADMIN_PASSWORD`: 管理者ログインパスワード
- `TABLET_PASSWORD`: 受付端末ログインパスワード
- `DEFAULT_TABLET_NAME`: 受付用の既定表示名
- `ORG_NAMES`: 初回起動時に投入する団体名をカンマ区切りで指定

### 22時通知: メール

以下を設定すると、22:00 の通知をメール送信できます。

- `SMTP_HOST`
- `SMTP_PORT`
- `SMTP_SECURE`
- `SMTP_USER`
- `SMTP_PASS`
- `SMTP_FROM`
- `NOTIFY_EMAILS`

### 22時通知: Webhook

- `NOTIFY_WEBHOOK_URL`

Slack / Teams / Google Chat などに中継したい場合は、受け側の Webhook 仕様に合わせて URL を設定してください。

## 画面の使い方

### 受付端末

1. 受付端末でログイン
2. 団体札をタップ
3. 白 ⇄ 赤 が切り替わる
4. 全団体が赤になると特別表示

### 管理者

1. 管理者でログイン
2. 現在状態を確認
3. 必要なら「白にする」「赤にする」「反転」で外部修正
4. 下部テーブルで履歴を確認
5. 通知設定後は「通知テスト」で送信確認

## データ保存

SQLite DB は `data/app.db` に作成されます。

主なテーブル:

- `organizations`: 現在状態
- `status_logs`: 変更履歴
- `app_state`: 全赤状態の保持
- `notification_runs`: 通知送信履歴

## 運用メモ

- 受付端末はブラウザをフルスクリーン表示すると使いやすいです。
- タブレット側はオートロックを長めにする運用が向いています。
- この実装はオンライン前提です。Wi-Fi 断のオフライン同期は入れていません。
- 外部公開する場合は、必ず HTTPS 配下で運用してください。

## 今後の拡張候補

- 団体の追加 / 削除 UI
- 操作履歴の CSV 出力
- LINE WORKS や Teams 向けの通知整形
- 端末ごとの固定ログイン
- オフライン時のローカルキャッシュ
