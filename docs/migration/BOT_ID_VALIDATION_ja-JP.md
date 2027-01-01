# ボットの ID の確認

ボットの ID の重複を防ぐため、v3.19.1 から、Bedrock Chat はボットの ID として [ULID](https://github.com/ulid/spec) だけを受け付け、ボットの ID は一意でなければならなくなりました。フロントエンドはこれまでもボットの ID を ULID で作っているので、画面から作ったボットは影響を受けません。

## 変わること

- ID が ULID でないボットの作成は 422 で失敗します。ID がすでに使われているボットの作成は 409 で失敗します。
- パスでボットの ID を受け取る API（たとえば `GET /bot/private/{botId}` や `DELETE /bot/{botId}`）は、ULID でない ID を 422 で拒否します。**ID が ULID でない既存のボットは、画面から開くことも、編集・削除することもできなくなります。**

v3.19.1 に更新した後、次のスクリプトで、そのようなボットがないか確かめ、あれば削除してください。

## 手順

スクリプトは、v3.19.1 のソースコードの `docs/migration/check_bot_ids.py` です。Bedrock Chat をデプロイしたアカウントの認証情報で、backend のディレクトリから Poetry を使って実行します。`delete` と `resync` のサブコマンドは v3.19.1 の削除の処理を前提にしているので、v3.19.1 をデプロイしてから実行してください。

スクリプトは、デプロイの `BedrockChatStack` を探し、そこからボットのテーブルの名前、文書のバケット、`bedrockRegion` を読み取ります。必要なら、サブコマンドの後に次のオプションを指定します。

| オプション | 説明 |
| --- | --- |
| `--env-name` | デプロイの `envName`。デプロイしたときの `-c envName=...` の値です。既定は `default`。たとえば `--env-name dev` では `dev-BedrockChatStack` を探します。 |
| `--region` | `BedrockChatStack` をデプロイしたリージョン。既定は AWS CLI の設定のリージョンです。`bedrockRegion` とは異なることがあります。 |

> [!NOTE]
> Python のバージョンは 3.13.0 以上が必要です（pyproject.toml を参照）。別のバージョンの Python で venv を作っている場合は、一度削除してください。

### 手順 1：確認するボットを一覧にする

このサブコマンドは読み取り専用です。

```bash
# backend のディレクトリに移動する
cd backend

# まだなら、依存関係を入れる
poetry install

# 確認するボットを一覧にする
poetry run python ../docs/migration/check_bot_ids.py list
```

このサブコマンドには、`BedrockChatStack` の `cloudformation:DescribeStacks`、文書のバケットの `s3:GetBucketLocation`、ボットのテーブルの `dynamodb:Scan` の権限が必要です。

スクリプトは 2 つのセクションを出力します。ボットの ID は、どこからどこまでが ID かが分かるように、二重引用符で囲んで表示します。例：

```
== Bots whose IDs are not ULIDs (1) ==
These bots cannot be opened, edited or deleted from the UI. Delete all of them by running the command on the `Delete:` line of each bot.

"my-bot"  Test
  Owner: 5c6d7e8f-1111-2222-3333-444455556666
  Created: 2025-01-10T09:00:00+00:00  Sync status: SUCCEEDED
  no knowledge base, no guardrails, visibility: private, not published
  Delete: poetry run python ../docs/migration/check_bot_ids.py delete --owner-user-id=5c6d7e8f-1111-2222-3333-444455556666 --bot-id=my-bot

== IDs used by more than one bot (1) ==
Keep one bot for each ID, and delete the others by running the command on their `Delete:` lines.

"01J9Z6X8K3M2N4P5Q6R7S8T9V0"  (2 bots, oldest first)
  "01J9Z6X8K3M2N4P5Q6R7S8T9V0"  Product manual
    Owner: 7e8f9a0b-1111-2222-3333-444455556666
    Created: 2025-02-01T09:00:00+00:00  Sync status: SUCCEEDED
    knowledge base: shared, no guardrails, visibility: all, not published
    Delete: poetry run python ../docs/migration/check_bot_ids.py delete --owner-user-id=7e8f9a0b-1111-2222-3333-444455556666 --bot-id=01J9Z6X8K3M2N4P5Q6R7S8T9V0
  "01J9Z6X8K3M2N4P5Q6R7S8T9V0"  Product manual
    Owner: 9a0b1c2d-1111-2222-3333-444455556666
    Created: 2025-03-01T09:00:00+00:00  Sync status: SUCCEEDED
    knowledge base: shared, no guardrails, visibility: private, not published
    Delete: poetry run python ../docs/migration/check_bot_ids.py delete --owner-user-id=9a0b1c2d-1111-2222-3333-444455556666 --bot-id=01J9Z6X8K3M2N4P5Q6R7S8T9V0
```

| セクション | セクションに出るボット |
| --- | --- |
| Bots whose IDs are not ULIDs | ID が、大文字の英字と数字 26 文字の ULID の形式でないボット。作成の日時が古い順に並びます。 |
| IDs used by more than one bot | ID を、別の所有者のボットも使っているボット。ID ごとにまとめ、それぞれ作成の日時が古い順に並びます。 |

各ボットは、次のように表示します。

| 行 | 内容 |
| --- | --- |
| 1 行目 | ボットの ID とタイトル。 |
| `Owner` | 所有者のユーザー ID（Cognito の `sub`）。 |
| `Created` | ボットを作成した日時（UTC）。`Sync status` は、Knowledge Base とガードレールの同期の状態です（たとえば `SUCCEEDED`、`FAILED`、`QUEUED`）。 |
| 4 行目 | ボットの設定。Knowledge Base の種類（`dedicated` か `shared`）または `no knowledge base`、ガードレールが有効かどうか、公開の範囲（`private`、`partial`、`all`）、API を公開しているかどうか。 |
| `Delete` | 手順 2 でボットを削除するコマンド。ID にどんな文字が含まれていてもそのまま渡るように、値をシェル用に引用符で囲んであります。`--env-name` や `--region` を指定した場合は、それも含みます。 |

どちらのセクションも `None.` なら、対応は要りません。

これらのセクションのボットは、アプリケーションを通常どおり使って作られたものではありません。削除する前に出力を保存してください。ボットを削除すると、そのファイルも削除されます。

### 手順 2：ボットを削除する

次のボットを削除してください。

- **ID が ULID でないボット**：すべて削除します。画面からは使えません。
- **ID を複数のボットが使っているボット**：ID ごとに 1 つを残し、ほかを削除します。通常は、最初に作られたボットが元のボットです。ID が ULID でなければ、その ID のボットをすべて削除します。

1 つずつ削除します。`list` が表示したボットの `Delete:` の行のコマンドをコピーし、backend のディレクトリで実行してください。ID を自分で入力しないでください。ID には一重引用符（`'`）のようにシェルが解釈する文字が含まれることがあり、また `list` は一部の文字を実際の ID とは異なる形で表示することがあります。

スクリプトはボットを表示し、確認を求めます。`yes` と入力すると削除します。`--yes` を付けると確認を省きます。ID が ULID で、他のボットが使っていないボットは、スクリプトでは削除できません。画面から削除してください。

ID が ULID でないボットの一部は、そのボットのために作られたスタック（ボットの Knowledge Base とガードレール、公開した API）を、削除の処理が削除できません。その場合、スクリプトはそのスタックを探し、ボットを削除する前と後に表示します。例：

```
The removal handler does not delete the following stacks of this bot. Delete them manually in the CloudFormation console:
  BrChatKbStack...  (us-east-1)
  ApiPublishmentStack...  (ap-northeast-1)
Before deleting an API publication stack, delete the API keys of its usage plan in the API Gateway console.
```

表示されたスタックを、表示されたリージョンの CloudFormation のコンソールで削除してください。名前が `ApiPublishmentStack` で始まるスタックは、先に API Gateway のコンソールでその API の使用量プランを開き、API キーを削除してください。スクリプト自身はスタックを削除しません。

ID を他のボットも使っているボットを削除すると、次のようになります。

- 削除の処理は、削除したボットのファイルを削除します。ただし、その ID のスタック（ボットの Knowledge Base とガードレール、公開した API）は、残ったボットが使っている可能性があるので削除しません。
- スクリプトは、削除したボットのファイルが削除されるまで（最大 10 分）待ち、その後で残ったボットを同期し直します。残ったボットの Knowledge Base とガードレールが、そのボット自身の設定とファイルで作り直されます。残ったボットの同期の状態が `SUCCEEDED` になることを確かめてください。
- スクリプトが待つのをやめた場合は、残ったボットの `resync` のコマンドを表示します。削除の処理（Lambda 関数 `BotRemovalHandler`）のログを確かめてから、そのコマンドを実行して残ったボットを同期し直してください。例：

  ```
  poetry run python ../docs/migration/check_bot_ids.py resync --owner-user-id=7e8f9a0b-1111-2222-3333-444455556666 --bot-id=01J9Z6X8K3M2N4P5Q6R7S8T9V0
  ```

その ID の公開した API（スタック `ApiPublishmentStack<botId>`）は、同期し直しません。`list` でどちらかのボットが公開済みと表示された場合は、次のようにしてください。

- 残ったボットが公開済みなら、公開を削除してから公開し直し、API を残ったボットの設定で作り直します。
- 削除したボットだけが公開済みだったなら、CloudFormation のコンソールでスタック `ApiPublishmentStack<botId>` を削除します。

`delete` と `resync` には、手順 1 の権限に加えて、ボットのテーブルとそのインデックスの `dynamodb:GetItem`、`dynamodb:Query`、`dynamodb:DeleteItem`、`dynamodb:UpdateItem`、文書のバケットの `s3:ListBucket`、埋め込み処理のステートマシン（`BedrockChatStack` の出力 `EmbeddingStateMachineArn`）の `states:StartExecution` の権限が必要です。`delete` には、`bedrockRegion` と `BedrockChatStack` のリージョンの `cloudformation:ListStacks` と `cloudformation:GetTemplate` の権限も必要です。
