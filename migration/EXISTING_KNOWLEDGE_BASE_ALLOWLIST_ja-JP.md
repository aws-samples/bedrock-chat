# 既存の Knowledge Base の制限

ボットは、Bedrock Chat が作成していない Knowledge Base（以下「既存の Knowledge Base」）を参照できます。v3.18.2 から、Knowledge Base へのアクセスは次のように制限されます。

- 既存の Knowledge Base として使えるのは、デプロイパラメータ `allowedExistingKnowledgeBaseIds` に列挙した Knowledge Base だけになります。
- バックエンドが読めるのは、Bedrock Chat が作成した Knowledge Base と、`allowedExistingKnowledgeBaseIds` に列挙した Knowledge Base だけになります。

`allowedExistingKnowledgeBaseIds` のデフォルト値は空のリストで、**既存の Knowledge Base は一つも使えません**。既存の Knowledge Base を使うボットがある場合は、アップデート後もボットが動くように、v3.18.2 にアップデートする前に以下の手順を実施してください。

Bedrock Chat は、自分が作成した Knowledge Base を、CloudFormation が自動で付けるタグ `aws:cloudformation:stack-name` で判定します。タグの値が次のどれかに一致する Knowledge Base を、Bedrock Chat が作成したものとみなします。

- `BrChatKbStack*`：ボット用に作成した Knowledge Base（専用の Knowledge Base）
- `BrChatSharedKbStack`、`<envName>-BrChatSharedKbStack`：共有 Knowledge Base（それぞれ `default` 環境と、それ以外の環境）

以前のバージョンで作成された Knowledge Base にもこのタグはすでに付いているので、それらの移行は不要です。

## 変更点

- `allowedExistingKnowledgeBaseIds` にない既存の Knowledge Base の ID を指定して、ボットを作成または更新すると、403 で失敗します。
- v3.18.2 より前のバージョンで保存されたボットの設定はそのまま残ります。ただし、`allowedExistingKnowledgeBaseIds` にない Knowledge Base は、管理者が許可するまで検索できません。
- Bedrock Chat が作成した Knowledge Base は、他のユーザーの文書を含むため、列挙しても既存の Knowledge Base としては常に拒否されます。
- ボットの API のリクエストボディにある `knowledgeBaseId` は無視されます。この値は Bedrock Chat が管理します。
- バックエンドの API、WebSocket の API、公開 API の IAM ロールは、Bedrock Chat が作成しておらず、`allowedExistingKnowledgeBaseIds` にもない Knowledge Base を読めなくなります。

> [!NOTE]
> 専用の Knowledge Base を作成するスタックの名前には、環境の名前が含まれません。そのため、同じアカウントに複数の環境（`envName`）をデプロイしている場合、各環境の IAM ポリシーは、すべての環境が作成した専用の Knowledge Base の読み取りを許可します。共有 Knowledge Base は環境ごとのスタックに作成され、IAM ポリシーは自分の環境のものだけの読み取りを許可します。ユーザー間の分離はバックエンドが担います。環境どうしを厳密に分離したい場合は、アカウントを分けてデプロイしてください。

## 手順

スクリプトは v3.18.2 のソースコードの `docs/migration/` にあります。先に v3.18.2 のソースコードを取得してください。ただし、デプロイはステップ 3 まで行わないでください。スクリプトは、Bedrock Chat をデプロイしたアカウントの認証情報で、backend ディレクトリから Poetry を使って実行します。

スクリプトには、ステップごとのサブコマンドがあります。ステップ 1 では `knowledge-bases`、ステップ 4 では `publications` を使います。スクリプトは、デプロイした `BedrockChatStack` を探し、そこからボットテーブルの名前と `bedrockRegion` を読み取ります。必要に応じて、サブコマンドの後に次のオプションを指定してください。

| オプション | 内容 |
| --- | --- |
| `--env-name` | デプロイの `envName`。デプロイ時に `-c envName=...` で指定した値です。デフォルトは `default` です。たとえば `--env-name dev` を指定すると、`dev-BedrockChatStack` を探します。 |
| `--region` | `BedrockChatStack` をデプロイしたリージョン。デフォルトは AWS CLI の設定のリージョンです。`bedrockRegion` とは異なる場合があります。 |

スクリプトは処理を始める前に、読み取った値を標準エラー出力に表示します。値が正しいか確認してください。表示の例：

```
Stack: BedrockChatStack (ap-northeast-1)
Bot table: BedrockChatStack-DatabaseBotTableV3XXXXXXXX-XXXXXXXXXXXX
bedrockRegion: us-east-1
```

> [!NOTE]
> Python の要件バージョンは 3.13.0 以降です（pyproject.toml を参照）。異なる Python バージョンで venv をインストールしている場合は、一度削除する必要があります。

### ステップ 1：ボットが参照している既存の Knowledge Base を一覧にする

スクリプトは読み取りだけを行います。現在のバージョンがデプロイされたままで実行できます。

```bash
# backendディレクトリに移動
cd backend

# まだ依存関係をインストールしていない場合はインストール
poetry install

# ボットが参照している Knowledge Base を一覧にする
poetry run python ../docs/migration/list_existing_knowledge_bases.py knowledge-bases
```

スクリプトの実行には、`BedrockChatStack` と共有 Knowledge Base のスタック（`BrChatSharedKbStack`、`default` 以外の環境では `<envName>-BrChatSharedKbStack` も）への `cloudformation:DescribeStacks`、ドキュメントバケットへの `s3:GetBucketLocation`、ボットテーブルへの `dynamodb:Scan`、`bedrock:GetKnowledgeBase`、`bedrock:ListTagsForResource` の権限が必要です。

スクリプトは3つのセクションを出力します。Knowledge Base は、ID、名前、設定されていれば説明とともに表示します。ボットは、ID、タイトル、API が公開されているかとともに表示します。出力の例：

```
== Knowledge Bases not created by Bedrock Chat (2) ==
Candidates for allowedExistingKnowledgeBaseIds. Allow only the ones whose content may be read by every user who can create bots.

ABCDEFGHIJ  product-manuals
  Description: Manuals of our products
  Bots:
    01J9Z6X8K3M2N4P5Q6R7S8T9V0  Product manual  [published]

KLMNOPQRST  faq
  Bots:
    01J9Z7A1B2C3D4E5F6G7H8J9K0  FAQ  [not published]
    01J9ZB1C2D3E4F5G6H7J8K9M0N  FAQ (English)  [published]

== Bots with settings not created by normal use of the application (2) ==
Investigate these bots. Their Knowledge Bases are rejected even if they are allowed.

01J9Z8M1N2P3Q4R5S6T7V8W9X0  Test  [published]
  Owner: 5c6d7e8f-1111-2222-3333-444455556666
  Reason: Refers to a shared Knowledge Base of Bedrock Chat as an existing Knowledge Base.
  Knowledge Base:
    SHAREDKB01  KBBrChatSharedKbSt4c2d1e

01J9Z9Y1Z2A3B4C5D6E7F8G9H0  Test 2  [not published]
  Owner: 5c6d7e8f-1111-2222-3333-444455556666
  Reason: Is not of the shared type, but refers to a shared Knowledge Base of Bedrock Chat.
  Knowledge Base:
    SHAREDKB01  KBBrChatSharedKbSt4c2d1e

== Other bots that cannot use their Knowledge Base (1) ==
Their Knowledge Bases are rejected or do not exist. Tell their owners if necessary.

01J9ZA2B3C4D5E6F7G8H9J0K1M  Support (copy)  [not published]
  Owner: 7e8f9a0b-1111-2222-3333-444455556666
  Reason: Refers to the Knowledge Base of another bot of the same owner (01J9ZC0000000000000000000A Support) as an existing Knowledge Base.
  Knowledge Base:
    DEDICATED1  KBBrChatKbStackb7a1c2d
```

| セクション | 含まれるもの |
| --- | --- |
| Knowledge Bases not created by Bedrock Chat | ボットが既存の Knowledge Base として参照している Knowledge Base と、それぞれを参照しているボット。ステップ 2 で許可する候補です。 |
| Bots with settings not created by normal use of the application | Bedrock Chat の共有 Knowledge Base や、別の所有者のボット用に Bedrock Chat が作成した Knowledge Base を参照しているボット。ボットの所有者も表示します。 |
| Other bots that cannot use their Knowledge Base | 同じ所有者の別のボット用に作成された Knowledge Base や、読み取れない（削除されたなど）Knowledge Base を参照しているボット。 |

すべてのセクションが `None.` の場合、既存の Knowledge Base を参照しているボットはありません。ステップ 2 は不要で、`allowedExistingKnowledgeBaseIds` を設定せずに v3.18.2 をデプロイしてください。

### ステップ 2：許可する Knowledge Base を選ぶ

1つ目のセクションの Knowledge Base のうち、許可してよいのは、**ボットを作成できるすべてのユーザー**に内容を読まれても問題ないものだけです。

- 2つ目のセクションのボットは、アプリケーションの通常の利用では作られないため、調査してください。これらの Knowledge Base は、列挙しても拒否されます。
- 3つ目のセクションのボットの所有者には、そのボットが Knowledge Base を使えなくなることを伝えてください。別のボットの文書が必要な場合は、Bedrock Chat の外で Knowledge Base を作成し、それを許可してください。

上の例で、`ABCDEFGHIJ` は全員に読まれてもよく、`KLMNOPQRST` はよくないとします。その場合は `ABCDEFGHIJ` だけを許可し、ボット `01J9Z8M1N2P3Q4R5S6T7V8W9X0` と `01J9Z9Y1Z2A3B4C5D6E7F8G9H0` を調査します。

### ステップ 3：許可する ID を設定し、v3.18.2 にアップデートする

ID は10文字の英数字である必要があり、それ以外の値を指定するとデプロイが検証エラーで失敗します。Knowledge Base は、同じアカウントの `bedrockRegion` にある必要があります。

- [cdk.json](../../cdk/cdk.json) を使う場合：

  ```json
  "allowedExistingKnowledgeBaseIds": ["ABCDEFGHIJ"]
  ```

- [parameter.ts](../../cdk/parameter.ts) を使う場合：

  ```typescript
  bedrockChatParams.set("default", {
    bedrockRegion: "us-east-1",
    // ...デプロイで使っている他のパラメータ
    allowedExistingKnowledgeBaseIds: ["ABCDEFGHIJ"],
  });
  ```

  `parameter.ts` で `default` 環境を定義すると、`cdk.json` のパラメータは無視されます。デプロイで使っている他のパラメータも一緒に書いてください。他の環境では、対応する環境（例 `bedrockChatParams.set("dev", {...})`）にパラメータを設定し、`-c envName=dev` を付けてデプロイします。

その後、v3.18.2 をデプロイします。

### ステップ 4：公開済みの API を確認する

v3.18.2 より前のバージョンで公開した API は、v3.18.2 をデプロイした後も、以前のコードと IAM ポリシーのまま動き続けます。公開 API からはボットの設定を変更できず、v3.18.2 は許可されていない Knowledge Base を参照する設定を新しく保存させません。そのため、以前のバージョンで公開した API に危険が残るのは、そのボットが、v3.18.2 で許可されない Knowledge Base をすでに参照している場合だけです。

ステップ 3 のデプロイが終わったら、公開を削除すべきボットを一覧にします。スクリプトは、デプロイした `allowedExistingKnowledgeBaseIds` とボットを照らし合わせます。

```bash
# backendディレクトリで実行
poetry run python ../docs/migration/list_existing_knowledge_bases.py publications
```

スクリプトの実行には、ステップ 1 の権限に加えて、パラメータ `/bedrock-chat/<envName>/allowed-existing-knowledge-base-ids` への `ssm:GetParameter` の権限が必要です。ステップ 1 の例の続きでの出力の例：

```
== Published bots whose publication must be deleted (2) ==
Allowed existing Knowledge Bases: ABCDEFGHIJ

01J9Z8M1N2P3Q4R5S6T7V8W9X0  Test  [published]
  Owner: 5c6d7e8f-1111-2222-3333-444455556666
  Reason: Refers to a shared Knowledge Base of Bedrock Chat as an existing Knowledge Base.
  Knowledge Base:
    SHAREDKB01  KBBrChatSharedKbSt4c2d1e

01J9ZB1C2D3E4F5G6H7J8K9M0N  FAQ (English)  [published]
  Owner: 7e8f9a0b-1111-2222-3333-444455556666
  Reason: Refers to an existing Knowledge Base that is not in allowedExistingKnowledgeBaseIds.
  Knowledge Base:
    KLMNOPQRST  faq
```

- **必須**：出力されたすべてのボットについて、公開を削除してください。必要に応じて、ボットも削除するか設定を直してください。
- **任意**：それ以外の、以前のバージョンで公開した API は、そのまま動かし続けられます。v3.18.2 の IAM の制限や、後で行う `allowedExistingKnowledgeBaseIds` の変更（後述）もこれらに適用したい場合は、公開を削除してから公開し直してください。

> [!WARNING]
> 公開を削除してから公開し直すと、新しい API が作られます。エンドポイントの URL と API キーが変わり、以前に追加した API キーも使えなくなります。API の利用者に、新しい URL と API キーを配布してください。

上の例では、許可した `ABCDEFGHIJ` を参照している `01J9Z6X8K3M2N4P5Q6R7S8T9V0` の公開は、そのまま残せます。

## 後から `allowedExistingKnowledgeBaseIds` を変更する場合

許可する Knowledge Base を変えるには、`allowedExistingKnowledgeBaseIds` を編集して、デプロイし直します。API を公開し直す必要はありません。

`BedrockChatStack` は、このリストを SSM のパラメータ（`/bedrock-chat/<envName>/allowed-existing-knowledge-base-ids`）と、Knowledge Base の読み取りを制限する IAM ポリシーに保存します。バックエンド、WebSocket の API、v3.18.2 以降で公開した API はどちらも使うので、ID の追加も削除も、すべてに反映されます。各処理はリストを最大5分キャッシュするので、反映までに数分かかることがあります。

リストは、SSM のパラメータを直接編集せず、`allowedExistingKnowledgeBaseIds` とデプロイで変えてください。IAM ポリシーはデプロイでしか更新されないので、パラメータにだけ追加した Knowledge Base は拒否されたままです。

v3.18.2 より前のバージョンで公開した API は、どちらも使っていないので、変更はまったく反映されません。ステップ 4 を参照してください。
