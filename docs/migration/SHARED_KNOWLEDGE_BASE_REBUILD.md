# Rebuilding the shared Knowledge Bases

This release changes how the shared Knowledge Bases are built. When you update, Bedrock Chat replaces every shared Knowledge Base once and ingests the documents again. Bots that use a dedicated Knowledge Base or an existing Knowledge Base are not affected.

Read this guide **before** you update, and plan the time of the rebuild.

## What changes

- **Shared Knowledge Bases are no longer split by search settings.** Bots that differ only in the search type, the number of results, or the web crawling settings now share a Knowledge Base. Previously, changing these settings created another shared Knowledge Base, which counted toward the quota of 100 Knowledge Bases per account (#1094).
- **Each environment has its own stack of shared Knowledge Bases.** The stack of an environment other than `default` is named `<envName>-BrChatSharedKbStack` (for example, `dev-BrChatSharedKbStack`). The `default` environment keeps `BrChatSharedKbStack`. Previously, all environments in the same account and `bedrockRegion` used `BrChatSharedKbStack`, so a synchronization of one environment could delete the shared Knowledge Bases of another.
- **Bots that lost their shared Knowledge Base are repaired.** Some bots lost the ID of their shared Knowledge Base when only their files were edited (#1091). Every synchronization of the shared Knowledge Bases now points such bots to their Knowledge Base and ingests their documents.

The first two changes change the CloudFormation resources of the shared Knowledge Bases. Therefore, the first synchronization of the shared Knowledge Bases after the update creates new Knowledge Bases, points the bots to them, and ingests the documents again.

## Impact during the rebuild

The rebuild starts at the first synchronization of the shared Knowledge Bases after the update. You can start it yourself (see [Steps](#steps)). Otherwise, it starts when a user creates a bot with a shared Knowledge Base or changes the Knowledge Base settings of such a bot.

During the rebuild, bots with a shared Knowledge Base cannot use their documents:

1. While CloudFormation creates the new Knowledge Bases (typically tens of minutes), the bots keep using the current Knowledge Bases.
2. **The default environment:** after CloudFormation deletes the current Knowledge Bases, searches fail until the bots are pointed to the new Knowledge Bases (typically a few minutes).
3. Until the documents are ingested into the new Knowledge Bases, searches return no results. The time depends on the number of documents. The Knowledge Bases are processed one by one.

The status of these bots stays "Succeeded" during the rebuild. Chats do not fail in step 3, but the model answers without the documents.

> [!IMPORTANT]
> **Environments other than `default`:** from the deployment until the rebuild finishes, searches of bots with a shared Knowledge Base fail. These bots still use the Knowledge Bases in `BrChatSharedKbStack`, and the IAM policy of the environment no longer allows reading them. Start the rebuild right after the deployment.

The data source of a shared Knowledge Base reads all bot documents in the document bucket of the environment. Therefore, each new shared Knowledge Base ingests the documents of all bots of the environment, and the ingestion is charged accordingly (embedding, and parsing if you use a foundation model as the parser).

## Before you update

1. **Check the quota of Knowledge Bases.** CloudFormation creates the new Knowledge Bases before it deletes the current ones, so the number of Knowledge Bases in the account temporarily increases. The quota of 100 Knowledge Bases per account and Region cannot be increased. If the rebuild exceeds it, the synchronization fails, and the current Knowledge Bases are kept.

   Run the following commands in `bedrockRegion`, and check that the sum of the two numbers is 100 or less:

   ```bash
   # Number of Knowledge Bases in the account
   aws bedrock-agent list-knowledge-bases --region <bedrockRegion> \
     --query 'length(knowledgeBaseSummaries)'

   # Number of shared Knowledge Bases (the number of new Knowledge Bases is the same or less)
   aws cloudformation describe-stacks --stack-name BrChatSharedKbStack --region <bedrockRegion> \
     --query "length(Stacks[0].Outputs[?starts_with(OutputKey, 'KnowledgeBaseId')])"
   ```

   In an environment other than `default`, the current Knowledge Bases are not deleted by the rebuild (see [After the rebuild](#after-the-rebuild-environments-other-than-default)), so they count until you delete them.

2. **Update all environments in the same account and `bedrockRegion` together.** If only some of them are updated, the environments that still use `BrChatSharedKbStack` can delete each other's shared Knowledge Bases, as before.

3. **Choose a time with little use**, and inform the users of bots with a shared Knowledge Base.

## Steps

1. Deploy this release as usual.

2. Start the rebuild. Start the embedding state machine without input:

   ```bash
   # Use the name of your stack, e.g. dev-BedrockChatStack for envName=dev
   STATE_MACHINE_ARN=$(aws cloudformation describe-stacks --stack-name BedrockChatStack \
     --query "Stacks[0].Outputs[?OutputKey=='EmbeddingStateMachineArn'].OutputValue" --output text)

   aws stepfunctions start-execution --state-machine-arn "$STATE_MACHINE_ARN"
   ```

   Run these commands in the Region of `BedrockChatStack`. Without input, the state machine synchronizes all shared Knowledge Bases of the environment.

3. Wait until the execution succeeds. You can follow it in the AWS Step Functions console, or with:

   ```bash
   aws stepfunctions describe-execution --execution-arn <executionArn returned by start-execution> \
     --query status
   ```

If the execution fails, check the failed step in the console, fix the cause (for example, the quota of Knowledge Bases), and run Step 2 again. Synchronizations are incremental, so documents that are already ingested are not ingested again.

## After the rebuild (environments other than `default`)

The rebuild creates `<envName>-BrChatSharedKbStack`, and does not change `BrChatSharedKbStack`. The Knowledge Bases that the environment used remain in `BrChatSharedKbStack`, and are still charged (Knowledge Bases and Amazon OpenSearch Serverless collections).

- **If the `default` environment is deployed in the same account with the same `bedrockRegion`**, keep `BrChatSharedKbStack`. It is the stack of the `default` environment. Its next synchronization removes the Knowledge Bases that only the other environments used.
- **Otherwise**, no environment uses `BrChatSharedKbStack` after all environments in the account and `bedrockRegion` have finished the rebuild. Delete it:

  ```bash
  aws cloudformation delete-stack --stack-name BrChatSharedKbStack --region <bedrockRegion>
  ```

  This deletes the Knowledge Bases and the vector collections in the stack, and cannot be undone. The documents in the document bucket are not deleted.

## Published APIs

No action is needed. APIs published with earlier versions keep working: the IAM policy that they import from `BedrockChatStack` is updated by the deployment, and their searches of shared Knowledge Bases are always filtered by bot.
