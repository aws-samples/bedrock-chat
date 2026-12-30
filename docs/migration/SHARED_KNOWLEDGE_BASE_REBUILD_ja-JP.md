# 共有 Knowledge Base の作り直し

このリリースでは、共有 Knowledge Base の作り方が変わります。アップデートすると、Bedrock Chat はすべての共有 Knowledge Base を一度作り直し、文書を取り込み直します。専用の Knowledge Base や既存の Knowledge Base を使うボットには影響しません。

アップデートの**前に**このガイドを読み、作り直しの時期を決めてください。

## 変わること

- **検索の設定で共有 Knowledge Base が分かれなくなります。** 検索の方式、検索結果の数、Web クロールの設定だけが違うボットは、同じ Knowledge Base を使うようになります。これまでは、これらの設定を変えると別の共有 Knowledge Base が作られ、アカウントあたり 100 個の Knowledge Base のクォータを消費していました（#1094）。
- **共有 Knowledge Base のスタックが環境ごとに分かれます。** `default` 以外の環境のスタックは `<envName>-BrChatSharedKbStack`（たとえば `dev-BrChatSharedKbStack`）になります。`default` 環境は `BrChatSharedKbStack` のままです。これまでは、同じアカウント・同じ `bedrockRegion` のすべての環境が `BrChatSharedKbStack` を使っていたので、ある環境の同期で、別の環境の共有 Knowledge Base が削除されることがありました。
- **共有 Knowledge Base との関連を失ったボットが直ります。** ファイルだけを編集したときに、共有 Knowledge Base の ID を失ったボットがありました（#1091）。共有 Knowledge Base を同期するたびに、そのようなボットを自分の Knowledge Base に関連付け直し、文書を取り込むようになります。

最初の 2 つの変更で、共有 Knowledge Base の CloudFormation のリソースが変わります。そのため、アップデートの後の最初の共有 Knowledge Base の同期で、新しい Knowledge Base が作られ、ボットがそちらに関連付けられ、文書が取り込み直されます。

## 作り直しの間の影響

作り直しは、アップデートの後の最初の共有 Knowledge Base の同期で始まります。管理者が自分で始めることができます（[手順](#手順)を参照）。そうしなかった場合は、ユーザーが共有 Knowledge Base のボットを作成したときや、そのようなボットの Knowledge Base の設定を変えたときに始まります。

作り直しの間、共有 Knowledge Base のボットは文書を使えません。

1. CloudFormation が新しい Knowledge Base を作っている間（通常は数十分）は、ボットは今の Knowledge Base を使い続けます。
2. **`default` 環境：** CloudFormation が今の Knowledge Base を削除してから、ボットが新しい Knowledge Base に関連付けられるまで（通常は数分）、検索は失敗します。
3. 新しい Knowledge Base に文書を取り込み終わるまで、検索結果は空になります。かかる時間は文書の量によります。Knowledge Base は 1 つずつ処理されます。

作り直しの間も、これらのボットの状態は「成功」のままです。3 の間はチャットは失敗しませんが、モデルは文書を使わずに回答します。

> [!IMPORTANT]
> **`default` 以外の環境：** デプロイしてから作り直しが終わるまで、共有 Knowledge Base のボットの検索は失敗します。これらのボットはまだ `BrChatSharedKbStack` の Knowledge Base を使っていますが、環境の IAM ポリシーがその読み取りを許可しなくなるためです。デプロイしたらすぐに作り直しを始めてください。

共有 Knowledge Base のデータソースは、環境のドキュメントバケットにあるすべてのボットの文書を読みます。そのため、新しい共有 Knowledge Base はそれぞれ、環境のすべてのボットの文書を取り込み、その分の料金がかかります（埋め込みと、パーサーに基盤モデルを使う場合はパーシング）。

## アップデートの前に

1. **Knowledge Base のクォータを確かめます。** CloudFormation は今の Knowledge Base を削除する前に新しい Knowledge Base を作るので、アカウントの Knowledge Base の数が一時的に増えます。アカウント・リージョンあたり 100 個のクォータは引き上げられません。作り直しでクォータを超えると同期は失敗し、今の Knowledge Base がそのまま残ります。

   `bedrockRegion` で次のコマンドを実行し、2 つの数の合計が 100 以下であることを確かめてください。

   ```bash
   # アカウントの Knowledge Base の数
   aws bedrock-agent list-knowledge-bases --region <bedrockRegion> \
     --query 'length(knowledgeBaseSummaries)'

   # 共有 Knowledge Base の数（新しい Knowledge Base の数は、これと同じか少ない）
   aws cloudformation describe-stacks --stack-name BrChatSharedKbStack --region <bedrockRegion> \
     --query "length(Stacks[0].Outputs[?starts_with(OutputKey, 'KnowledgeBaseId')])"
   ```

   `default` 以外の環境では、作り直しで今の Knowledge Base は削除されません（[作り直しの後](#作り直しの後default-以外の環境)を参照）。削除するまで、数に含まれます。

2. **同じアカウント・同じ `bedrockRegion` のすべての環境を、一緒にアップデートします。** 一部だけをアップデートすると、`BrChatSharedKbStack` を使い続ける環境どうしで、これまでと同じように共有 Knowledge Base を削除し合うことがあります。

3. **利用の少ない時間を選び**、共有 Knowledge Base のボットのユーザーに知らせてください。

## 手順

1. いつもどおりにこのリリースをデプロイします。

2. 作り直しを始めます。埋め込み処理のステートマシンを、入力なしで実行します。

   ```bash
   # スタックの名前に合わせてください。envName=dev なら dev-BedrockChatStack です
   STATE_MACHINE_ARN=$(aws cloudformation describe-stacks --stack-name BedrockChatStack \
     --query "Stacks[0].Outputs[?OutputKey=='EmbeddingStateMachineArn'].OutputValue" --output text)

   aws stepfunctions start-execution --state-machine-arn "$STATE_MACHINE_ARN"
   ```

   これらのコマンドは、`BedrockChatStack` のリージョンで実行します。入力なしで実行すると、ステートマシンは環境のすべての共有 Knowledge Base を同期します。

3. 実行が成功するまで待ちます。AWS Step Functions のコンソールか、次のコマンドで確かめられます。

   ```bash
   aws stepfunctions describe-execution --execution-arn <start-execution が返した executionArn> \
     --query status
   ```

実行が失敗した場合は、コンソールで失敗したステップを確かめ、原因（たとえば Knowledge Base のクォータ）を取り除いてから、手順 2 をもう一度実行します。同期は差分だけを処理するので、取り込み済みの文書がもう一度取り込まれることはありません。

## 作り直しの後（default 以外の環境）

作り直しでは `<envName>-BrChatSharedKbStack` が作られ、`BrChatSharedKbStack` は変わりません。環境が使っていた Knowledge Base は `BrChatSharedKbStack` に残り、料金がかかり続けます（Knowledge Base と Amazon OpenSearch Serverless のコレクション）。

- **同じアカウントに、同じ `bedrockRegion` の `default` 環境があれば**、`BrChatSharedKbStack` は残してください。`default` 環境のスタックです。`default` 環境の次の同期で、他の環境だけが使っていた Knowledge Base は削除されます。
- **そうでなければ**、アカウント・`bedrockRegion` のすべての環境の作り直しが終わった後は、`BrChatSharedKbStack` を使う環境はありません。削除してください。

  ```bash
  aws cloudformation delete-stack --stack-name BrChatSharedKbStack --region <bedrockRegion>
  ```

  スタックの Knowledge Base とベクトルコレクションが削除され、元に戻せません。ドキュメントバケットの文書は削除されません。

## 公開 API

対応は不要です。以前のバージョンで公開した API も動き続けます。それらが `BedrockChatStack` から読み込む IAM ポリシーはデプロイで更新され、共有 Knowledge Base の検索には常にボットごとのフィルタが付きます。
