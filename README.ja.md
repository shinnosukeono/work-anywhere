# Work Anywhere

[简体中文](README.md) · [English](README.en.md) · [日本語](README.ja.md)

スマホや PC のブラウザから、自分のサーバーで動くコーディングエージェントのセッションを開けます。進捗を確認し、質問に答え、次の指示を送れます。

ログイン画面または **設定 → 一般 → 表示言語** で **简体中文**、**English**、**日本語** を選べます。選択はブラウザに保存され、ページが再読み込みされます。プロジェクト名、セッション名、メッセージ、コードは原文のままです。

## アカウントの作成とデバイスの登録

セルフサービスで試すには [Work Anywhere Connect](docs/CONNECT.md) を使います。リンク先のガイドは主に中国語です。

1. ログイン画面で「アカウントを作成」を選ぶか、サイトの `/register` を開きます。画面に従ってパスワードを設定します。
2. 「デバイスを追加」を選び、エージェントを実行している環境で表示されたコマンドを実行します。Windows ネイティブ版（試用版）は通常の PowerShell、Linux、WSL、macOS（試用版）は Bash を使います。
3. ターミナルに表示された 6 桁のペアリングコードをブラウザに入力します。デバイス側から VPS に接続するため、受信ポートの開放は不要です。スマホと PC のどちらからでもログインできます。

ローカルで試す場合は、Python 3.11 以上を用意し、リポジトリのルートで以下を実行します。

```bash
python3.11 -m venv .venv-connect
.venv-connect/bin/python -m pip install -r services/connect/requirements.txt
.venv-connect/bin/python scripts/build_connect.py
.venv-connect/bin/python dist/workanywhere-connect/server.py --demo
```

ブラウザで `http://127.0.0.1:19770/register` を開きます。テスト用メールは `~/.local/share/wa-vps/test-mail.txt` に保存されます。本番環境では HTTPS とメール送信の設定が必要です。既存サイトの `/connect/` に配置し、証明書を共用できます。配布用パッケージは `dist/workanywhere-connect.tar.gz` です。サーバーディレクトリ全体を静的サイトとして公開しないでください。

## バージョンの更新

対応クライアントは「設定 → バージョンと更新」で安定版を確認し、バックグラウンドでダウンロードして実行中のタスクが終わると更新します。旧版は初回のみ更新対応版をインストールしてください。公開、初期設定、復旧の手順は[自動更新ガイド](docs/AUTOMATIC-UPDATES.md)をご覧ください。

## リリース前の確認

[製品評価](docs/PRODUCT-READINESS-2026-12-20.md)で公開範囲と既知の課題を確認します。[回帰テスト手順](docs/RELEASE-CHECKS.md)に従ってローカルでテストを実行し、結果を保存します。公開時は[リリース手順](docs/CLOUD-PUBLISH.md)に従ってください。

## Linux 個人版のクイックインストール

普段エージェントを実行する一般ユーザーで作業します。Python 3.10 以上と、ログイン済みの Codex、Claude Code、Antigravity CLI（`agy`）のいずれかが必要です。

**単体インストーラーを使う場合**は、サーバー上のプロジェクトディレクトリで実行します。

```bash
bash ~/workanywhere-install.sh
```

**ソースからインストールする場合**は、リポジトリのルートで実行します。

```bash
bash install.sh --project ~/my-project
```

`~/my-project` を既存のプロジェクトに置き換えてください。省略すると現在のディレクトリを使います。インストール後、ターミナルに表示されるワンタイムリンクを開きます。リモートサーバーの場合は、先に案内に従って SSH ポート転送を設定してください。個人版は既定でローカルホストのみで待ち受けます。sudo、Docker、プラットフォームアカウント、管理者によるポートの割り当ては不要です。

ログインすると、その OS ユーザーの対応 CLI セッションを閲覧でき、エージェントにファイルの読み書きやコマンドの実行を依頼できます。`--project` は既定のプロジェクトを指定するだけです。自分の端末を使い、リンクは共有しないでください。

[インストール、スマホからのアクセス、更新、アンインストール](docs/PERSONAL-INSTALL.md)

## 配布用インストーラーの作成

```bash
python3.11 scripts/build_installer.py
python3.11 scripts/test_personal_install.py -v
```

Python 3.10 以上でも実行できます。`dist/workanywhere-install.sh` と `dist/workanywhere-install.sh.sha256` が生成されます。インストーラーにはモバイル用ワークスペース、Linux ブリッジ、個人版サーバーが含まれ、受け取った人はリポジトリにアクセスせずに導入できます。ソースコードが読める状態で入るため、配布前に公開範囲を確認してください。ルートの `install.sh` を使うにはソース一式が必要です。

生成したファイルを信頼できる HTTPS サイトに置くと、次のようなコマンドで案内できます。例のドメインは実際の配布先に置き換えてください。

```bash
curl -fsSL https://downloads.example.com/workanywhere-install.sh -o workanywhere-install.sh && bash workanywhere-install.sh
```

## 初期の Voice IDE 非公開ベータ版

スマホでプロジェクトを選び、作業内容を音声で入力します。文字起こしと対象ブランチを確認して確定すると Codex が実行します。進捗、ファイルの差分、テスト結果を見て次の作業を決められます。

本プロジェクトは叨咪（Daomee）から独立しています。Daomee のソースコードと心理サポートの会話は隣の `../knowyou` に保管され、本番サービスは `/opt/knowyou` で動いています。Work Anywhere の非公開ベータ版は `https://996.oridock.com` で利用できます。

## プロジェクトの範囲

- **入力**は文字起こし、編集したタスクの説明、プロジェクトとブランチの選択です。
- **実行**は制限されたワークスペースで Codex が行います。起動、進捗、キャンセル、復旧、結果を本プロジェクトで管理します。
- **出力**は画面上のテキスト、ファイルツリー、差分、テスト結果、ユーザーの判断が必要な項目です。音声での読み上げはありません。
- **データ**はアカウント、タスク履歴、認証情報、実行ディレクトリを分離します。Daomee の会話履歴、試用パスコード、API キーの参照や再利用は禁止です。

初期のワークフローと技術的な範囲については[製品概要](docs/PRODUCT.md)と[アーキテクチャ](docs/ARCHITECTURE.md)をご覧ください。

## ディレクトリ構成

- `apps/mobile/` にモバイル用ウェブワークスペースがあります。
- `apps/ios/` は iPhone 用 Working 996 アプリの Xcode プロジェクトです。[インストール手順](apps/ios/README.md)をご覧ください。
- `services/api/` は非公開ベータ版のプロジェクト、タスク、イベントの API です。
- `services/runner/` は確認後に Codex CLI を実行するアダプターです。クラウドでオフライン検証と実タスクの検証を完了しています。

元のローカルディレクトリは `C:\Users\wanli\Documents\ChatGPT\voice-ide`、クラウドのソースディレクトリは `/opt/voice-ide` です。

## ライセンス

このリポジトリのオリジナルの著作物には [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE) が適用されます。第2条に定める Anthropic, PBC などは許諾の対象外です。サードパーティ製のコンポーネントには、それぞれのライセンスが適用されます。
