"""Check the bot IDs, for the update to v3.19.1.

From v3.19.1, bot IDs must be ULIDs and unique. This script lists the existing
bots that do not meet this, and removes them.

Subcommands:
    list    Lists the bots whose IDs are not ULIDs, and the IDs used by more
            than one bot. Read-only.
    delete  Deletes a bot listed by `list`. If other bots have the same ID,
            waits until the files of the deleted bot are deleted, and
            synchronizes the remaining bot again. Shows the stacks of the bot
            that the removal handler does not delete, if any.
    resync  Synchronizes a bot again. Use this if `delete` stopped waiting.

See BOT_ID_VALIDATION.md for details.
"""

import argparse
import json
import re
import shlex
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Attr, Key
from bedrock_chat_deployment import (
    Deployment,
    add_deployment_arguments,
    resolve_deployment,
)

# Note: same as BOT_ID_PATTERN in backend/app/bot_id.py
BOT_ID_PATTERN = r"^[0-9A-HJKMNP-TV-Z]{26}$"
BOT_SK_PREFIX = "BOT#"
# Note: output is defined on cdk/lib/bedrock-chat-stack.ts
STATE_MACHINE_ARN_OUTPUT = "EmbeddingStateMachineArn"
# Note: same as STACK_NAME_SUFFIX_REGEX in backend/app/bot_remove.py
STACK_NAME_SUFFIX_PATTERN = r"[0-9A-Za-z-]+"
# Note: stack naming rules are defined on cdk/bin/bedrock-custom-bot.ts and cdk/bin/api-publish.ts.
DEDICATED_STACK_NAME_PART = "BrChatKbStack"
PUBLISHED_API_STACK_NAME_PART = "ApiPublishmentStack"
# How long `delete` waits until the removal handler deletes the files.
WAIT_TIMEOUT_SECONDS = 600
WAIT_INTERVAL_SECONDS = 10


def is_valid_bot_id(bot_id: str) -> bool:
    return re.fullmatch(BOT_ID_PATTERN, bot_id) is not None


def are_stacks_deleted_automatically(bot_id: str) -> bool:
    """Whether the removal handler deletes the stacks of a bot with the ID."""
    return re.fullmatch(STACK_NAME_SUFFIX_PATTERN, bot_id) is not None


@dataclass
class Bot:
    owner_user_id: str
    bot_id: str
    title: str
    create_time: float
    shared_scope: str
    sync_status: str
    is_published: bool
    knowledge_base_type: str | None
    has_guardrails: bool
    filenames: list[str]
    has_knowledge: bool

    @staticmethod
    def from_item(item: dict) -> "Bot":
        knowledge = item.get("Knowledge") or {}
        kb = item.get("BedrockKnowledgeBase") or {}
        guardrails = item.get("GuardrailsParams") or {}
        filenames = list(knowledge.get("filenames") or [])
        return Bot(
            owner_user_id=item["PK"],
            # Not `BotId`, so that the key of the item is used.
            bot_id=item["SK"][len(BOT_SK_PREFIX) :],
            title=item.get("Title", ""),
            create_time=float(item.get("CreateTime", 0)),
            # `SharedScope` is not set for private bots.
            shared_scope=item.get("SharedScope") or "private",
            sync_status=item.get("SyncStatus", ""),
            # The bot has a published API if the stack name is recorded.
            is_published=bool(item.get("ApiPublishmentStackName")),
            knowledge_base_type=kb.get("type") if kb else None,
            has_guardrails=bool(guardrails.get("is_guardrail_enabled")),
            filenames=filenames,
            has_knowledge=bool(
                filenames
                or knowledge.get("source_urls")
                or knowledge.get("sitemap_urls")
                or knowledge.get("s3_urls")
            ),
        )


class BotTable:
    def __init__(self, deployment: Deployment):
        self.table = boto3.resource(
            "dynamodb", region_name=deployment.stack_region
        ).Table(deployment.bot_table_name)

    def scan_bots(self) -> list[Bot]:
        params = {
            "FilterExpression": Attr("SK").begins_with(BOT_SK_PREFIX),
        }
        bots: list[Bot] = []
        while True:
            response = self.table.scan(**params)
            bots.extend(Bot.from_item(item) for item in response.get("Items", []))
            if "LastEvaluatedKey" not in response:
                return bots
            params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    def get_bot(self, owner_user_id: str, bot_id: str) -> Bot | None:
        item = self.table.get_item(
            Key={"PK": owner_user_id, "SK": f"{BOT_SK_PREFIX}{bot_id}"},
            ConsistentRead=True,
        ).get("Item")
        return Bot.from_item(item) if item else None

    def find_owner_user_ids(self, bot_id: str) -> list[str]:
        params = {
            "IndexName": "BotIdIndex",
            "KeyConditionExpression": Key("BotId").eq(bot_id),
            "ProjectionExpression": "PK",
        }
        owner_user_ids: list[str] = []
        while True:
            response = self.table.query(**params)
            owner_user_ids.extend(item["PK"] for item in response.get("Items", []))
            if "LastEvaluatedKey" not in response:
                return owner_user_ids
            params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    def delete_bot(self, bot: Bot) -> None:
        self.table.delete_item(
            Key={"PK": bot.owner_user_id, "SK": f"{BOT_SK_PREFIX}{bot.bot_id}"},
            ConditionExpression="attribute_exists(PK)",
        )

    def queue_bot(self, bot: Bot) -> None:
        self.table.update_item(
            Key={"PK": bot.owner_user_id, "SK": f"{BOT_SK_PREFIX}{bot.bot_id}"},
            UpdateExpression="SET SyncStatus = :status, SyncStatusReason = :reason",
            ExpressionAttributeValues={":status": "QUEUED", ":reason": ""},
            ConditionExpression="attribute_exists(PK)",
        )


@dataclass
class BotStack:
    stack_name: str
    region: str
    is_published_api: bool


def _template_body(cfn, stack_name: str) -> dict:
    body = cfn.get_template(StackName=stack_name)["TemplateBody"]
    return json.loads(body) if isinstance(body, str) else body


def _is_dedicated_stack_of(template: dict, bot: Bot) -> bool:
    outputs = template.get("Outputs") or {}
    return (outputs.get("BotId") or {}).get("Value") == bot.bot_id and (
        outputs.get("OwnerUserId") or {}
    ).get("Value") == bot.owner_user_id


def _is_published_api_stack_of(template: dict, bot: Bot) -> bool:
    for resource in (template.get("Resources") or {}).values():
        if resource.get("Type") != "AWS::Lambda::Function":
            continue
        variables = ((resource.get("Properties") or {}).get("Environment") or {}).get(
            "Variables"
        ) or {}
        if variables.get("PUBLISHED_API_ID") == bot.bot_id:
            return True
    return False


def find_bot_stacks(
    deployment: Deployment, bot: Bot, include_published_api: bool
) -> list[BotStack]:
    """Find the stacks created for the bot, by the bot ID recorded in their templates."""
    targets = [(deployment.bedrock_region, DEDICATED_STACK_NAME_PART, False)]
    if include_published_api:
        targets.append((deployment.stack_region, PUBLISHED_API_STACK_NAME_PART, True))
    stacks: list[BotStack] = []
    for region, name_part, is_published_api in targets:
        cfn = boto3.client("cloudformation", region_name=region)
        paginator = cfn.get_paginator("list_stacks")
        for page in paginator.paginate():
            for summary in page.get("StackSummaries", []):
                stack_name = summary["StackName"]
                if (
                    summary["StackStatus"] == "DELETE_COMPLETE"
                    or name_part not in stack_name
                ):
                    continue
                template = _template_body(cfn, stack_name)
                is_of_bot = (
                    _is_published_api_stack_of(template, bot)
                    if is_published_api
                    else _is_dedicated_stack_of(template, bot)
                )
                if is_of_bot:
                    stacks.append(BotStack(stack_name, region, is_published_api))
    return stacks


def format_bot_stacks(stacks: list[BotStack]) -> list[str]:
    lines = [
        "The removal handler does not delete the following stacks of this bot. "
        "Delete them manually in the CloudFormation console:"
    ]
    for stack in stacks:
        lines.append(f"  {stack.stack_name}  ({stack.region})")
    if any(stack.is_published_api for stack in stacks):
        lines.append(
            "Before deleting an API publication stack, delete the API keys of its "
            "usage plan in the API Gateway console."
        )
    return lines


def format_bot_id(bot_id: str) -> str:
    # JSON, so that the beginning and the end of the ID are clear.
    return json.dumps(bot_id)


def format_bot(bot: Bot, indent: str) -> list[str]:
    created = datetime.fromtimestamp(bot.create_time, timezone.utc).isoformat(
        timespec="seconds"
    )
    settings = [
        (
            f"knowledge base: {bot.knowledge_base_type}"
            if bot.knowledge_base_type
            else "no knowledge base"
        ),
        "guardrails" if bot.has_guardrails else "no guardrails",
        f"visibility: {bot.shared_scope}",
        "published" if bot.is_published else "not published",
    ]
    return [
        f"{indent}{format_bot_id(bot.bot_id)}  {bot.title}",
        f"{indent}  Owner: {bot.owner_user_id}",
        f"{indent}  Created: {created}  Sync status: {bot.sync_status}",
        f"{indent}  {', '.join(settings)}",
    ]


def compose_command(subcommand: str, bot: Bot, args: argparse.Namespace) -> str:
    """Compose the command line of `subcommand` for the bot, quoted for the shell."""
    words = [
        "poetry",
        "run",
        "python",
        "../docs/migration/check_bot_ids.py",
        subcommand,
    ]
    # `--option=value`, so that a value starting with `-` is not taken as an option.
    if args.env_name != "default":
        words.append(f"--env-name={args.env_name}")
    if args.region:
        words.append(f"--region={args.region}")
    words += [f"--owner-user-id={bot.owner_user_id}", f"--bot-id={bot.bot_id}"]
    return " ".join(shlex.quote(word) for word in words)


def print_section(title: str, note: str, lines: list[str]) -> None:
    print(f"== {title} ==")
    print(note)
    print()
    for line in lines or ["None.", ""]:
        print(line)


def command_list(deployment: Deployment, args: argparse.Namespace) -> None:
    bots = BotTable(deployment).scan_bots()

    invalid = sorted(
        (bot for bot in bots if not is_valid_bot_id(bot.bot_id)),
        key=lambda bot: bot.create_time,
    )
    invalid_lines: list[str] = []
    for bot in invalid:
        invalid_lines.extend(format_bot(bot, ""))
        invalid_lines.append(f"  Delete: {compose_command('delete', bot, args)}")
        invalid_lines.append("")
    print_section(
        f"Bots whose IDs are not ULIDs ({len(invalid)})",
        "These bots cannot be opened, edited or deleted from the UI. Delete all of them "
        "by running the command on the `Delete:` line of each bot.",
        invalid_lines,
    )

    bots_by_id: dict[str, list[Bot]] = {}
    for bot in bots:
        bots_by_id.setdefault(bot.bot_id, []).append(bot)
    duplicates = {
        bot_id: sorted(group, key=lambda bot: bot.create_time)
        for bot_id, group in bots_by_id.items()
        if len(group) > 1
    }
    duplicate_lines: list[str] = []
    for bot_id, group in duplicates.items():
        duplicate_lines.append(
            f"{format_bot_id(bot_id)}  ({len(group)} bots, oldest first)"
        )
        for bot in group:
            duplicate_lines.extend(format_bot(bot, "  "))
            duplicate_lines.append(
                f"    Delete: {compose_command('delete', bot, args)}"
            )
        duplicate_lines.append("")
    print_section(
        f"IDs used by more than one bot ({len(duplicates)})",
        "Keep one bot for each ID, and delete the others by running the command on "
        "their `Delete:` lines.",
        duplicate_lines,
    )


def confirm(message: str, assume_yes: bool) -> None:
    print(message)
    if assume_yes:
        return
    if input("Type 'yes' to continue: ").strip() != "yes":
        sys.exit("Canceled.")


def wait_until_files_deleted(deployment: Deployment, bot: Bot) -> bool:
    """Wait until the removal handler deletes the files of the deleted bot."""
    s3 = boto3.client("s3", region_name=deployment.bedrock_region)
    prefix = f"{bot.owner_user_id}/{bot.bot_id}/"
    deadline = time.monotonic() + WAIT_TIMEOUT_SECONDS
    while True:
        response = s3.list_objects_v2(
            Bucket=deployment.outputs["DocumentBucketName"], Prefix=prefix, MaxKeys=1
        )
        if response.get("KeyCount", 0) == 0:
            return True
        if time.monotonic() > deadline:
            return False
        print(f"Waiting until the files in {prefix} are deleted...")
        time.sleep(WAIT_INTERVAL_SECONDS)


def resync(deployment: Deployment, table: BotTable, bot: Bot) -> None:
    if not bot.knowledge_base_type and not bot.has_guardrails:
        print(
            f"Bot {format_bot_id(bot.bot_id)} has neither a Knowledge Base nor guardrails. "
            "It does not need to be synchronized."
        )
        return

    state_machine_arn = deployment.outputs.get(STATE_MACHINE_ARN_OUTPUT)
    if not state_machine_arn:
        sys.exit(
            f"Output {STATE_MACHINE_ARN_OUTPUT} is not found in {deployment.stack_name}."
        )

    # Same input as `start_embedding_state_machine` in backend/app/utils.py.
    # All files are passed as unchanged, so that the Knowledge Base is synchronized with them.
    table.queue_bot(bot)
    execution = boto3.client(
        "stepfunctions", region_name=deployment.stack_region
    ).start_execution(
        stateMachineArn=state_machine_arn,
        input=json.dumps(
            {
                "QueuedBots": [
                    {
                        "OwnerUserId": bot.owner_user_id,
                        "BotId": bot.bot_id,
                        "FilesDiff": {
                            "Added": [],
                            "Unchanged": bot.filenames,
                            "Deleted": [],
                        },
                        "SyncSharedKnowledgeBasesRequired": bot.knowledge_base_type
                        == "shared",
                    }
                ]
            }
        ),
    )
    print(
        f"Started synchronizing bot {format_bot_id(bot.bot_id)}: {execution['executionArn']}\n"
        "Check that the sync status of the bot becomes SUCCEEDED."
    )


def command_delete(deployment: Deployment, args: argparse.Namespace) -> None:
    table = BotTable(deployment)
    bot = table.get_bot(args.owner_user_id, args.bot_id)
    if bot is None:
        sys.exit(
            f"Bot {format_bot_id(args.bot_id)} of owner {args.owner_user_id} is not found."
        )

    other_owner_user_ids = [
        owner_user_id
        for owner_user_id in table.find_owner_user_ids(bot.bot_id)
        if owner_user_id != bot.owner_user_id
    ]
    if is_valid_bot_id(bot.bot_id) and not other_owner_user_ids:
        sys.exit(
            f"The ID of bot {format_bot_id(bot.bot_id)} is a ULID and is not used by other bots. "
            "Delete it from the UI."
        )

    stacks: list[BotStack] = []
    if not are_stacks_deleted_automatically(bot.bot_id):
        # A published API is shared by all bots with the ID, so it is not shown
        # while other bots have the ID.
        stacks = find_bot_stacks(
            deployment, bot, include_published_api=not other_owner_user_ids
        )

    lines = ["Deleting the following bot:", *format_bot(bot, "  ")]
    if other_owner_user_ids and not is_valid_bot_id(bot.bot_id):
        lines.append(
            "Other bots with the same ID are kept. Their IDs are not ULIDs either. "
            "Delete them as well."
        )
    elif other_owner_user_ids:
        lines.append(
            "Other bots with the same ID are kept. The stacks of the ID are not deleted, "
            "and the remaining bot is synchronized again."
        )
    if stacks:
        lines.extend(format_bot_stacks(stacks))
    confirm("\n".join(lines), args.yes)

    table.delete_bot(bot)
    print("Deleted the bot. The removal handler deletes its files asynchronously.")
    if stacks:
        print("\n".join(format_bot_stacks(stacks)))

    if not other_owner_user_ids:
        return
    if len(other_owner_user_ids) > 1:
        print(
            "More than one bot still has the same ID. Delete the others, "
            "and then run `resync` for the remaining bot."
        )
        return
    remaining = table.get_bot(other_owner_user_ids[0], bot.bot_id)
    if remaining is None:
        print("The remaining bot is not found. It may have been deleted.")
        return
    if not is_valid_bot_id(remaining.bot_id):
        print(
            "The ID of the remaining bot is not a ULID, so it cannot be synchronized. "
            "Delete it as well with `delete`."
        )
        return
    if not wait_until_files_deleted(deployment, bot):
        sys.exit(
            "The files of the deleted bot are not deleted yet. Check the logs of the removal "
            "handler (BotRemovalHandler), and then synchronize the remaining bot:\n"
            f"  {compose_command('resync', remaining, args)}"
        )
    resync(deployment, table, remaining)


def command_resync(deployment: Deployment, args: argparse.Namespace) -> None:
    table = BotTable(deployment)
    bot = table.get_bot(args.owner_user_id, args.bot_id)
    if bot is None:
        sys.exit(
            f"Bot {format_bot_id(args.bot_id)} of owner {args.owner_user_id} is not found."
        )
    if not is_valid_bot_id(bot.bot_id):
        sys.exit(
            f"The ID of bot {format_bot_id(bot.bot_id)} is not a ULID. It cannot be synchronized."
        )
    owner_user_ids = table.find_owner_user_ids(bot.bot_id)
    if any(owner_user_id != bot.owner_user_id for owner_user_id in owner_user_ids):
        sys.exit(
            f"Other bots have the ID {format_bot_id(bot.bot_id)}. Delete them first with `delete`."
        )
    confirm(
        "\n".join(["Synchronizing the following bot:", *format_bot(bot, "  ")]),
        args.yes,
    )
    resync(deployment, table, bot)


def add_bot_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--owner-user-id", required=True, help="Owner of the bot, as shown by `list`."
    )
    parser.add_argument(
        "--bot-id",
        required=True,
        help="ID of the bot, as shown by `list`. Enclose it in single quotes instead of the double quotes shown by `list`.",
    )
    parser.add_argument(
        "--yes", action="store_true", help="Do not ask for confirmation."
    )


def main():
    parser = argparse.ArgumentParser(
        description="Check the bot IDs, and remove the bots whose IDs are not valid."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    add_deployment_arguments(
        subparsers.add_parser(
            "list",
            help="List the bots whose IDs are not ULIDs, and the IDs used by more than one bot (read-only).",
        )
    )
    delete = subparsers.add_parser("delete", help="Delete a bot listed by `list`.")
    add_deployment_arguments(delete)
    add_bot_arguments(delete)
    resync_parser = subparsers.add_parser("resync", help="Synchronize a bot again.")
    add_deployment_arguments(resync_parser)
    add_bot_arguments(resync_parser)
    args = parser.parse_args()

    deployment = resolve_deployment(args)
    if args.command == "list":
        command_list(deployment, args)
    elif args.command == "delete":
        command_delete(deployment, args)
    else:
        command_resync(deployment, args)


if __name__ == "__main__":
    main()
