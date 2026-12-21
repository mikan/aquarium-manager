# 水槽管理アプリ

> [!NOTE]
> 本リポジトリの内容は [mikan](https://github.com/mikan) の設計指示に基づき Muse がコードとドキュメントを生成しています。

水槽一覧・生体管理・水換え/フィルター記録と経過日数・イベントログを、
自分のサーバーで動かすための小さなサーバー + SQLite 版です。
Python 3 の標準ライブラリだけで動きます（pip install 不要）。

## 構成

```
aquarium-manager/
├── server.py               # サーバー本体（標準ライブラリのみ）
├── static/index.html       # フロントエンド（バニラJS、ビルド不要）
├── aquarium-manager.service # systemd ユニット例
└── aquarium.db             # 初回起動時に自動生成される SQLite DB
```

## ローカルで試す

```sh
cd aquarium-manager
python3 server.py
# → http://localhost:8080
```

## デプロイ手順（Linux サーバー）

1. ディレクトリをサーバーへコピー（`aquarium.db` は不要、初回起動で生成されます）

   ```sh
   scp -r aquarium-manager user@your-server:/opt/
   ```

2. パスワードを設定して手動起動で確認

   ```sh
   cd /opt/aquarium-manager
   AQUARIUM_PASSWORD='好きなパスワード' PORT=8080 python3 server.py
   ```

   ブラウザで `http://your-server:8080` を開き、Basic 認証
   （ユーザー名は任意、パスワードは上記）でログインできれば OK。

3. systemd で常駐させる

   `aquarium-manager.service` の `WorkingDirectory` / `Environment` を環境に合わせて編集し、

   ```sh
   sudo cp aquarium-manager.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now aquarium-manager
   sudo systemctl status aquarium-manager
   ```

4. （任意）リバースプロキシ + HTTPS

   Caddy なら `Caddyfile` に以下だけで HTTPS 化できます。

   ```
   aquarium.example.com {
       reverse_proxy localhost:8080
   }
   ```

   nginx の場合は通常の `proxy_pass http://127.0.0.1:8080;` で構いません。
   この場合 `HOST=127.0.0.1` にして外部から直接触れないようにするのがおすすめです。

## 環境変数

| 変数 | 既定値 | 説明 |
|---|---|---|
| `PORT` | `8080` | 待ち受けポート |
| `HOST` | `0.0.0.0` | バインドアドレス |
| `AQUARIUM_DB` | `./aquarium.db` | SQLite ファイルのパス |
| `AQUARIUM_PASSWORD` | （なし） | 設定すると Basic 認証を要求（ユーザー名任意） |

**注意**: `AQUARIUM_PASSWORD` を設定しないと、ポートに到達できる誰でも閲覧・編集できます。
インターネットに公開する場合は必ずパスワードを設定するか、リバースプロキシ側で認証してください。

## バックアップ

`aquarium.db` ファイルをコピーするだけです。稼働中でも安全に取るなら:

```sh
sqlite3 aquarium.db ".backup backup-$(date +%F).db"
```

## API

フロントエンドは以下の JSON API を使います。自作スクリプトからも叩けます。

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/overview` | 全データ（tanks / creatures / events / maintenance） |
| POST | `/api/tanks` | 水槽を追加 `{name, note, hasFilter}` |
| PUT / DELETE | `/api/tanks/:id` | 水槽を更新 / 削除 |
| POST | `/api/creatures` | 生体を追加 `{species, count, detail, note, tankId}` |
| PUT / DELETE | `/api/creatures/:id` | 生体を更新 / 削除 |
| POST | `/api/events` | イベントを追加 `{date, type, detail, creatureId, tankId}` |
| PUT / DELETE | `/api/events/:id` | イベントを更新 / 削除 |
| POST | `/api/maintenance` | 記録を追加 `{tankId, kind: water_change\|filter_change, date, note}` |
| DELETE | `/api/maintenance/:id` | 記録を削除 |

匹数が「多数」「数匹」の生体は `count: 0` + `detail: "多数"` という Space と同じ約束で入っています。
