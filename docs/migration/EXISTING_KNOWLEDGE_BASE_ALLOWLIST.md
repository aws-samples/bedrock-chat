# Restricting existing Knowledge Bases

Bots can refer to a Knowledge Base which is not created by Bedrock Chat ("existing Knowledge Base"). From v3.18.2, access to Knowledge Bases is restricted as follows:

- Only the Knowledge Bases listed in the deployment parameter `allowedExistingKnowledgeBaseIds` can be used as existing Knowledge Bases.
- The backend can read only the Knowledge Bases created by Bedrock Chat and the ones listed in `allowedExistingKnowledgeBaseIds`.

The default value of `allowedExistingKnowledgeBaseIds` is an empty list, which means **no existing Knowledge Base can be used**. If your bots use existing Knowledge Bases, follow the steps below before updating to v3.18.2, so that the bots keep working after the update.

Bedrock Chat identifies the Knowledge Bases it created by the tag `aws:cloudformation:stack-name`, which CloudFormation attaches automatically. A Knowledge Base is regarded as created by Bedrock Chat if the value of the tag matches one of the following:

- `BrChatKbStack*`: Knowledge Bases created for bots (dedicated Knowledge Bases)
- `BrChatSharedKbStack`, `<envName>-BrChatSharedKbStack`: shared Knowledge Bases (for the `default` environment and the other environments respectively)

Knowledge Bases created by earlier versions already have this tag, so no migration is needed for them.

## What changes

- Creating or updating a bot with an existing Knowledge Base ID that is not in `allowedExistingKnowledgeBaseIds` fails with 403.
- Bots saved with a version earlier than v3.18.2 keep their settings. However, they cannot search a Knowledge Base that is not in `allowedExistingKnowledgeBaseIds` until an administrator allows it.
- The Knowledge Bases created by Bedrock Chat are always rejected as existing Knowledge Bases, even if they are listed, because they contain the documents of other users.
- The `knowledgeBaseId` field in the request body of the bot APIs is ignored. It is managed by Bedrock Chat.
- The IAM roles of the backend API, the WebSocket API, and the published APIs cannot read Knowledge Bases that are neither created by Bedrock Chat nor listed in `allowedExistingKnowledgeBaseIds`.

> [!NOTE]
> The names of the stacks that create dedicated Knowledge Bases do not include the environment name. Therefore, if you deploy multiple environments (`envName`) in the same account, the IAM policy of each environment allows reading the dedicated Knowledge Bases created by all environments. Shared Knowledge Bases are created in a stack of each environment, and the IAM policy allows reading only those of its environment. Isolation between users is enforced by the backend. To isolate environments strictly, deploy them in separate accounts.

## Steps

The script is in `docs/migration/` of the v3.18.2 source code. Get the source code of v3.18.2 first, but do not deploy it until Step 3. Run the script using Poetry from the backend directory, with credentials of the account where Bedrock Chat is deployed.

The script has a subcommand for each step: `knowledge-bases` for Step 1, and `publications` for Step 4. It finds `BedrockChatStack` of your deployment, and reads the bot table name and `bedrockRegion` from it. Specify the following options after the subcommand if necessary:

| Option | Description |
| --- | --- |
| `--env-name` | `envName` of the deployment, i.e. the value of `-c envName=...` when you deployed. Defaults to `default`. For example, `--env-name dev` finds `dev-BedrockChatStack`. |
| `--region` | Region where `BedrockChatStack` is deployed. Defaults to the region of your AWS CLI configuration. This may differ from `bedrockRegion`. |

Before processing, the script prints the resolved values to standard error. Check them. Example:

```
Stack: BedrockChatStack (ap-northeast-1)
Bot table: BedrockChatStack-DatabaseBotTableV3XXXXXXXX-XXXXXXXXXXXX
bedrockRegion: us-east-1
```

> [!NOTE]
> The Python requirements version is 3.13.0 or later (See pyproject.toml). If you have venv installed with a different Python version, you'll need to remove it once.

### Step 1: List the existing Knowledge Bases referred to by bots

The script is read-only. You can run it with the current version deployed.

```bash
# Navigate to the backend directory
cd backend

# Install dependencies if you haven't already
poetry install

# List the Knowledge Bases referred to by bots
poetry run python ../docs/migration/list_existing_knowledge_bases.py knowledge-bases
```

The script requires `cloudformation:DescribeStacks` on `BedrockChatStack` and the stacks of shared Knowledge Bases (`BrChatSharedKbStack`, and `<envName>-BrChatSharedKbStack` for environments other than `default`), `s3:GetBucketLocation` on the document bucket, `dynamodb:Scan` on the bot table, `bedrock:GetKnowledgeBase`, and `bedrock:ListTagsForResource`.

The script prints three sections. Knowledge Bases are shown with the ID, the name, and the description if set. Bots are shown with the ID, the title, and whether the bot has a published API. Example:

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

| Section | Bots and Knowledge Bases in the section |
| --- | --- |
| Knowledge Bases not created by Bedrock Chat | Knowledge Bases referred to by bots as existing Knowledge Bases, and the bots that refer to each of them. These are the candidates to allow in Step 2. |
| Bots with settings not created by normal use of the application | Bots that refer to a shared Knowledge Base of Bedrock Chat, or to a Knowledge Base created by Bedrock Chat for a bot of another owner. The owner of the bot is also shown. |
| Other bots that cannot use their Knowledge Base | Bots that refer to a Knowledge Base created for another bot of the same owner, or to a Knowledge Base that cannot be read (e.g. deleted). |

If every section shows `None.`, no bot refers to an existing Knowledge Base. Skip Step 2, and deploy v3.18.2 without setting `allowedExistingKnowledgeBaseIds`.

### Step 2: Choose the Knowledge Bases to allow

From the first section, allow only Knowledge Bases whose content may be read by **every user who can create bots**.

- Investigate the bots in the second section, because they are not created by normal use of the application. Their Knowledge Bases are rejected even if they are listed.
- Tell the owners of the bots in the third section that the bots cannot use their Knowledge Bases. If a bot needs the documents of another bot, create a Knowledge Base outside Bedrock Chat and allow it instead.

In the example above, suppose that `ABCDEFGHIJ` may be read by everyone, but `KLMNOPQRST` may not. Then allow only `ABCDEFGHIJ`, and investigate the bots `01J9Z8M1N2P3Q4R5S6T7V8W9X0` and `01J9Z9Y1Z2A3B4C5D6E7F8G9H0`.

### Step 3: Set the allowed IDs and update to v3.18.2

Each ID must be 10 alphanumeric characters; otherwise the deployment fails with a validation error. The Knowledge Bases must be in `bedrockRegion` of the same account.

- When using [cdk.json](../../cdk/cdk.json):

  ```json
  "allowedExistingKnowledgeBaseIds": ["ABCDEFGHIJ"]
  ```

- When using [parameter.ts](../../cdk/parameter.ts):

  ```typescript
  bedrockChatParams.set("default", {
    bedrockRegion: "us-east-1",
    // ...other parameters of your deployment
    allowedExistingKnowledgeBaseIds: ["ABCDEFGHIJ"],
  });
  ```

  If you define the `default` environment in `parameter.ts`, the parameters in `cdk.json` are ignored. Copy the other parameters of your deployment as well. For other environments, set the parameter on the corresponding environment (e.g. `bedrockChatParams.set("dev", {...})`) and deploy with `-c envName=dev`.

Then deploy v3.18.2.

### Step 4: Handle the published APIs

APIs published with a version earlier than v3.18.2 keep running the previous code and IAM policy, even after you deploy v3.18.2. Bot settings cannot be changed through published APIs, and v3.18.2 rejects new settings that refer to disallowed Knowledge Bases. Therefore, a published API built with an earlier version is a risk only if its bot already refers to a Knowledge Base that v3.18.2 does not allow.

After the deployment of Step 3 completes, list the published bots whose publication must be deleted. The script compares the bots with `allowedExistingKnowledgeBaseIds` of the deployment.

```bash
# In the backend directory
poetry run python ../docs/migration/list_existing_knowledge_bases.py publications
```

In addition to the permissions of Step 1, the script requires `ssm:GetParameter` on the parameter `/bedrock-chat/<envName>/allowed-existing-knowledge-base-ids`. Example, continued from the example of Step 1:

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

- **Required**: Delete the publication of every bot in the output. Delete or fix the bot as well, if necessary.
- **Optional**: Other APIs published with an earlier version can keep running. To apply the IAM restriction of v3.18.2 to them as well, and to apply later changes of `allowedExistingKnowledgeBaseIds` to them (see below), delete and publish them again.

> [!WARNING]
> Deleting and publishing an API again creates a new API. Its endpoint URL and API keys change, and the API keys added before are no longer available. Distribute the new URL and API keys to the clients of the API.

In the example above, the publication of `01J9Z6X8K3M2N4P5Q6R7S8T9V0` (which refers to the allowed `ABCDEFGHIJ`) can be kept.

## Changing `allowedExistingKnowledgeBaseIds` later

To change the allowed Knowledge Bases, edit `allowedExistingKnowledgeBaseIds` and deploy again. You do not need to publish the APIs again.

`BedrockChatStack` stores the list in an SSM parameter (`/bedrock-chat/<envName>/allowed-existing-knowledge-base-ids`) and in the IAM policy that restricts reading Knowledge Bases. The backend, the WebSocket API, and the APIs published with v3.18.2 or later use both, so additions and removals apply to all of them. The handlers cache the list for up to 5 minutes, so the change may take a few minutes to apply.

Change the list through `allowedExistingKnowledgeBaseIds` and deployment, not by editing the SSM parameter directly. The IAM policy is updated only by deployment, so a Knowledge Base added only to the parameter is still denied.

APIs published with a version earlier than v3.18.2 use neither, so the change does not apply to them at all. See Step 4.
