# Checking bot IDs

To prevent duplicate bot IDs, Bedrock Chat accepts only [ULIDs](https://github.com/ulid/spec) as bot IDs from v3.19.1, and each bot ID must be unique. The frontend has always generated bot IDs as ULIDs, so bots created from the UI are not affected.

## What changes

- Creating a bot whose ID is not a ULID fails with 422. Creating a bot whose ID is already used fails with 409.
- The APIs that take a bot ID in the path (for example `GET /bot/private/{botId}` and `DELETE /bot/{botId}`) reject IDs that are not ULIDs with 422. **Existing bots whose IDs are not ULIDs can no longer be opened, edited or deleted from the UI.**

After updating to v3.19.1, check whether your deployment has such bots with the script below, and delete them if any.

## Steps

The script is `docs/migration/check_bot_ids.py` of the v3.19.1 source code. Run it using Poetry from the backend directory, with credentials of the account where Bedrock Chat is deployed. Deploy v3.19.1 before running the `delete` and `resync` subcommands, because they rely on the removal handler of v3.19.1.

The script finds `BedrockChatStack` of your deployment, and reads the bot table name, the document bucket and `bedrockRegion` from it. Specify the following options after the subcommand if necessary:

| Option | Description |
| --- | --- |
| `--env-name` | `envName` of the deployment, i.e. the value of `-c envName=...` when you deployed. Defaults to `default`. For example, `--env-name dev` finds `dev-BedrockChatStack`. |
| `--region` | Region where `BedrockChatStack` is deployed. Defaults to the region of your AWS CLI configuration. This may differ from `bedrockRegion`. |

> [!NOTE]
> The Python requirements version is 3.13.0 or later (See pyproject.toml). If you have venv installed with a different Python version, you'll need to remove it once.

### Step 1: List the bots to check

This subcommand is read-only.

```bash
# Navigate to the backend directory
cd backend

# Install dependencies if you haven't already
poetry install

# List the bots to check
poetry run python ../docs/migration/check_bot_ids.py list
```

The subcommand requires `cloudformation:DescribeStacks` on `BedrockChatStack`, `s3:GetBucketLocation` on the document bucket, and `dynamodb:Scan` on the bot table.

The script prints two sections. Bot IDs are shown in double quotes, so that the beginning and the end of each ID are clear. Example:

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

| Section | Bots in the section |
| --- | --- |
| Bots whose IDs are not ULIDs | Bots whose IDs are not 26 characters of upper-case letters and digits in the ULID format. The oldest bot comes first. |
| IDs used by more than one bot | Bots whose ID is also used by a bot of another owner. The bots are grouped by ID, and the oldest bot of each ID comes first. |

Each bot is shown as follows:

| Line | Content |
| --- | --- |
| 1st | The ID and the title of the bot. |
| `Owner` | The user ID (Cognito `sub`) of the owner. |
| `Created` | When the bot was created, in UTC. `Sync status` is the status of the synchronization of the Knowledge Base and guardrails (for example `SUCCEEDED`, `FAILED` or `QUEUED`). |
| 4th | The settings of the bot: the type of the Knowledge Base (`dedicated` or `shared`) or `no knowledge base`, whether guardrails are enabled, the visibility (`private`, `partial` or `all`), and whether the bot has a published API. |
| `Delete` | The command to delete the bot in Step 2. The values are quoted for the shell, so that any characters in the ID are passed as they are. If you specified `--env-name` or `--region`, they are included. |

If both sections show `None.`, no action is needed.

Bots in these sections are not created by normal use of the application. Before deleting them, save the output. Deleting a bot also deletes its files.

### Step 2: Delete the bots

Delete the following bots:

- **Bots whose IDs are not ULIDs**: delete all of them. They cannot be used from the UI.
- **Bots whose ID is used by more than one bot**: for each ID, keep one bot and delete the others. The bot created first is usually the original one. If the ID is not a ULID, delete all the bots of the ID.

Delete the bots one by one. Copy the command on the `Delete:` line of the bot shown by `list`, and run it in the backend directory. Do not type the ID yourself: the ID may contain characters that the shell interprets, such as single quotes (`'`), and `list` may show some characters in a form that differs from the actual ID.

The script shows the bot and asks for confirmation. Type `yes` to delete it. Use `--yes` to skip the confirmation. The script refuses to delete a bot whose ID is a ULID and not used by other bots; delete such a bot from the UI.

For some bots whose IDs are not ULIDs, the removal handler cannot delete the stacks created for the bot (the Knowledge Base and guardrails of the bot, and the published API). In that case, the script finds these stacks and shows them before and after deleting the bot. Example:

```
The removal handler does not delete the following stacks of this bot. Delete them manually in the CloudFormation console:
  BrChatKbStack...  (us-east-1)
  ApiPublishmentStack...  (ap-northeast-1)
Before deleting an API publication stack, delete the API keys of its usage plan in the API Gateway console.
```

Delete the shown stacks in the CloudFormation console of the shown region. For a stack whose name starts with `ApiPublishmentStack`, first open the usage plan of the API in the API Gateway console, and delete its API keys. The script does not delete the stacks itself.

When you delete a bot whose ID is used by another bot:

- The removal handler deletes the files of the deleted bot, but keeps the stacks for the ID (the Knowledge Base and guardrails of the bot, and the published API), because the remaining bot may use them.
- The script waits until the files of the deleted bot are deleted (up to 10 minutes), and then synchronizes the remaining bot again, so that its Knowledge Base and guardrails are built from its own settings and files. Check that the sync status of the remaining bot becomes `SUCCEEDED`.
- If the script stops waiting, it shows the `resync` command for the remaining bot. Check the logs of the removal handler (the Lambda function `BotRemovalHandler`), and then run the command to synchronize the remaining bot. Example:

  ```
  poetry run python ../docs/migration/check_bot_ids.py resync --owner-user-id=7e8f9a0b-1111-2222-3333-444455556666 --bot-id=01J9Z6X8K3M2N4P5Q6R7S8T9V0
  ```

The published API of the ID (the stack `ApiPublishmentStack<botId>`) is not synchronized again. If `list` showed either bot as published:

- If the remaining bot is published, delete its publication and publish it again, so that the API is built from the settings of the remaining bot.
- If only the deleted bot was published, delete the stack `ApiPublishmentStack<botId>` in the CloudFormation console.

In addition to the permissions of Step 1, `delete` and `resync` require `dynamodb:GetItem`, `dynamodb:Query`, `dynamodb:DeleteItem` and `dynamodb:UpdateItem` on the bot table and its indexes, `s3:ListBucket` on the document bucket, and `states:StartExecution` on the embedding state machine (the output `EmbeddingStateMachineArn` of `BedrockChatStack`). `delete` also requires `cloudformation:ListStacks` and `cloudformation:GetTemplate` in `bedrockRegion` and in the region of `BedrockChatStack`.
