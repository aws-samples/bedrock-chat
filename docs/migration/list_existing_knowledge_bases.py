"""List the Knowledge Bases referred to by bots, for the migration to v3.18.2.

This script is read-only. It scans the bot table, describes the stack of the
shared Knowledge Bases (`BrChatSharedKbStack`, or `<envName>-BrChatSharedKbStack`
for environments other than `default`), and reads the Knowledge Bases referred
to by bots. It does not modify any resources.

Subcommands:
    knowledge-bases  Step 2 of the migration guide. Lists the Knowledge Bases to
                     consider allowing, and the bots to investigate.
    publications     Step 4 of the migration guide. Run after deploying v3.18.2.
                     Lists the published bots whose publication must be deleted.

See EXISTING_KNOWLEDGE_BASE_ALLOWLIST.md for details.
"""

import argparse
import fnmatch
import json
import sys
from dataclasses import dataclass, field

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError
from bedrock_chat_deployment import (
    Deployment,
    add_deployment_arguments,
    resolve_deployment,
)

# Stack of the shared Knowledge Bases used by all environments before they had their own stacks.
LEGACY_SHARED_KNOWLEDGE_BASES_STACK_NAME = "BrChatSharedKbStack"
SHARED_KNOWLEDGE_BASE_ID_OUTPUT_PREFIX = "KnowledgeBaseId"
DEDICATED_KNOWLEDGE_BASE_STACK_NAME_PREFIX = "BrChatKbStack"
# CloudFormation attaches this tag to the Knowledge Bases it creates.
STACK_NAME_TAG_KEY = "aws:cloudformation:stack-name"
# Note: same as MANAGED_KNOWLEDGE_BASE_STACK_NAME_PATTERNS in backend/app/knowledge_base_access.py
MANAGED_KNOWLEDGE_BASE_STACK_NAME_PATTERNS = (
    "BrChatKbStack*",
    "*-BrChatKbStack*",
    "BrChatSharedKbStack",
    "*-BrChatSharedKbStack",
)
# Note: output is defined on cdk/lib/bedrock-chat-stack.ts
ALLOWLIST_PARAMETER_NAME_OUTPUT = "AllowedExistingKnowledgeBaseIdsParameterName"


@dataclass
class Bot:
    owner_user_id: str
    bot_id: str
    title: str
    is_published: bool
    knowledge_base_type: str | None
    knowledge_base_id: str | None
    exist_knowledge_base_id: str | None


@dataclass
class KnowledgeBase:
    knowledge_base_id: str
    name: str | None = None
    description: str | None = None
    # Name of the CloudFormation stack that created the Knowledge Base, if any.
    stack_name: str | None = None
    is_shared: bool = False
    # Error code if the Knowledge Base cannot be read, e.g. it does not exist.
    error: str | None = None

    @property
    def is_managed(self) -> bool:
        """Whether the Knowledge Base was created by Bedrock Chat."""
        return self.is_shared or any(
            fnmatch.fnmatchcase(self.stack_name or "", pattern)
            for pattern in MANAGED_KNOWLEDGE_BASE_STACK_NAME_PATTERNS
        )

    @property
    def dedicated_bot_id(self) -> str | None:
        """ID of the bot that the dedicated Knowledge Base was created for."""
        name = self.stack_name or ""
        index = name.find(DEDICATED_KNOWLEDGE_BASE_STACK_NAME_PREFIX)
        if index < 0 or self.is_shared:
            return None
        return name[index + len(DEDICATED_KNOWLEDGE_BASE_STACK_NAME_PREFIX) :] or None


@dataclass
class Finding:
    bot: Bot
    knowledge_base: KnowledgeBase
    reason: str


@dataclass
class Report:
    # Knowledge Bases not created by Bedrock Chat, and the bots that refer to them.
    candidates: dict[str, list[Bot]] = field(default_factory=dict)
    # Bots with settings that are not created by normal use of the application.
    suspicious: list[Finding] = field(default_factory=list)
    # Other bots that cannot use their Knowledge Base from v3.18.2.
    others: list[Finding] = field(default_factory=list)


class KnowledgeBaseReader:
    def __init__(self, deployment: Deployment):
        region = deployment.bedrock_region
        self.client = boto3.client("bedrock-agent", region_name=region)
        # Until the shared Knowledge Bases of the environment are rebuilt in its own stack,
        # its bots refer to the shared Knowledge Bases in the legacy stack.
        self.shared_ids = get_shared_knowledge_base_ids(
            region, deployment.shared_knowledge_bases_stack_name
        ) | get_shared_knowledge_base_ids(
            region, LEGACY_SHARED_KNOWLEDGE_BASES_STACK_NAME
        )
        self.cache: dict[str, KnowledgeBase] = {}

    def read(self, knowledge_base_id: str) -> KnowledgeBase:
        if knowledge_base_id in self.cache:
            return self.cache[knowledge_base_id]

        kb = KnowledgeBase(
            knowledge_base_id, is_shared=knowledge_base_id in self.shared_ids
        )
        try:
            response = self.client.get_knowledge_base(
                knowledgeBaseId=knowledge_base_id
            )["knowledgeBase"]
            kb.name = response.get("name")
            kb.description = response.get("description")
            tags = self.client.list_tags_for_resource(
                resourceArn=response["knowledgeBaseArn"]
            ).get("tags", {})
            kb.stack_name = tags.get(STACK_NAME_TAG_KEY)
        except ClientError as e:
            kb.error = e.response.get("Error", {}).get("Code", "Error")
        self.cache[knowledge_base_id] = kb
        return kb


def get_shared_knowledge_base_ids(region: str, stack_name: str) -> set[str]:
    cfn = boto3.client("cloudformation", region_name=region)
    try:
        response = cfn.describe_stacks(StackName=stack_name)
    except ClientError as e:
        if "does not exist" in e.response.get("Error", {}).get("Message", ""):
            return set()
        raise

    outputs = response["Stacks"][0].get("Outputs", [])
    return {
        output["OutputValue"]
        for output in outputs
        if output.get("OutputKey", "").startswith(
            SHARED_KNOWLEDGE_BASE_ID_OUTPUT_PREFIX
        )
    }


def scan_bots(deployment: Deployment) -> list[Bot]:
    table = boto3.resource("dynamodb", region_name=deployment.stack_region).Table(
        deployment.bot_table_name
    )
    params = {
        "FilterExpression": Attr("SK").begins_with("BOT#")
        & Attr("BedrockKnowledgeBase").exists(),
        "ProjectionExpression": "PK, BotId, Title, BedrockKnowledgeBase, ApiPublishmentStackName",
    }
    bots = []
    while True:
        response = table.scan(**params)
        for item in response.get("Items", []):
            kb = item.get("BedrockKnowledgeBase") or {}
            bots.append(
                Bot(
                    owner_user_id=item.get("PK", ""),
                    bot_id=item.get("BotId", ""),
                    title=item.get("Title", ""),
                    # The bot has a published API if the stack name is recorded.
                    is_published=bool(item.get("ApiPublishmentStackName")),
                    knowledge_base_type=kb.get("type"),
                    knowledge_base_id=kb.get("knowledge_base_id"),
                    exist_knowledge_base_id=kb.get("exist_knowledge_base_id"),
                )
            )
        if "LastEvaluatedKey" not in response:
            break
        params["ExclusiveStartKey"] = response["LastEvaluatedKey"]
    return bots


def build_report(bots: list[Bot], reader: KnowledgeBaseReader) -> Report:
    bots_by_id = {bot.bot_id: bot for bot in bots}
    report = Report()
    for bot in bots:
        if bot.exist_knowledge_base_id:
            kb = reader.read(bot.exist_knowledge_base_id)
            if kb.error:
                report.others.append(
                    Finding(
                        bot,
                        kb,
                        f"The existing Knowledge Base cannot be read ({kb.error}).",
                    )
                )
            elif kb.is_shared:
                report.suspicious.append(
                    Finding(
                        bot,
                        kb,
                        "Refers to a shared Knowledge Base of Bedrock Chat as an existing Knowledge Base.",
                    )
                )
            elif kb.is_managed:
                owner_bot = bots_by_id.get(kb.dedicated_bot_id or "")
                if owner_bot and owner_bot.owner_user_id == bot.owner_user_id:
                    report.others.append(
                        Finding(
                            bot,
                            kb,
                            f"Refers to the Knowledge Base of another bot of the same owner "
                            f"({owner_bot.bot_id} {owner_bot.title}) as an existing Knowledge Base.",
                        )
                    )
                else:
                    created_for = (
                        f"{owner_bot.bot_id} {owner_bot.title}, owner {owner_bot.owner_user_id}"
                        if owner_bot
                        else f"stack {kb.stack_name}"
                    )
                    report.suspicious.append(
                        Finding(
                            bot,
                            kb,
                            f"Refers to a Knowledge Base created by Bedrock Chat for a bot of another owner "
                            f"({created_for}) as an existing Knowledge Base.",
                        )
                    )
            else:
                report.candidates.setdefault(bot.exist_knowledge_base_id, []).append(
                    bot
                )
        elif (
            bot.knowledge_base_id
            and bot.knowledge_base_type != "shared"
            and bot.knowledge_base_id in reader.shared_ids
        ):
            report.suspicious.append(
                Finding(
                    bot,
                    reader.read(bot.knowledge_base_id),
                    "Is not of the shared type, but refers to a shared Knowledge Base of Bedrock Chat.",
                )
            )
    return report


def format_knowledge_base(kb: KnowledgeBase, indent: str) -> list[str]:
    lines = [f"{indent}{kb.knowledge_base_id}  {kb.name or '(name unknown)'}"]
    if kb.description:
        lines.append(f"{indent}  Description: {kb.description}")
    return lines


def format_bot(bot: Bot, indent: str) -> str:
    published = "published" if bot.is_published else "not published"
    return f"{indent}{bot.bot_id}  {bot.title}  [{published}]"


def format_findings(findings: list[Finding]) -> list[str]:
    if not findings:
        return ["None.", ""]
    lines = []
    for finding in findings:
        lines.append(format_bot(finding.bot, ""))
        lines.append(f"  Owner: {finding.bot.owner_user_id}")
        lines.append(f"  Reason: {finding.reason}")
        lines.append("  Knowledge Base:")
        lines.extend(format_knowledge_base(finding.knowledge_base, "    "))
        lines.append("")
    return lines


def print_section(title: str, note: str, lines: list[str]) -> None:
    print(f"== {title} ==")
    print(note)
    print()
    for line in lines:
        print(line)


def command_knowledge_bases(deployment: Deployment) -> None:
    reader = KnowledgeBaseReader(deployment)
    report = build_report(scan_bots(deployment), reader)

    candidate_lines: list[str] = []
    for knowledge_base_id, bots in report.candidates.items():
        candidate_lines.extend(
            format_knowledge_base(reader.read(knowledge_base_id), "")
        )
        candidate_lines.append("  Bots:")
        candidate_lines.extend(format_bot(bot, "    ") for bot in bots)
        candidate_lines.append("")
    print_section(
        f"Knowledge Bases not created by Bedrock Chat ({len(report.candidates)})",
        "Candidates for allowedExistingKnowledgeBaseIds. Allow only the ones whose content may be read by every user who can create bots.",
        candidate_lines or ["None.", ""],
    )
    print_section(
        f"Bots with settings not created by normal use of the application ({len(report.suspicious)})",
        "Investigate these bots. Their Knowledge Bases are rejected even if they are allowed.",
        format_findings(report.suspicious),
    )
    print_section(
        f"Other bots that cannot use their Knowledge Base ({len(report.others)})",
        "Their Knowledge Bases are rejected or do not exist. Tell their owners if necessary.",
        format_findings(report.others),
    )


def read_allowlist(deployment: Deployment) -> frozenset[str]:
    parameter_name = deployment.outputs.get(ALLOWLIST_PARAMETER_NAME_OUTPUT)
    if not parameter_name:
        sys.exit(
            f"Output {ALLOWLIST_PARAMETER_NAME_OUTPUT} is not found in {deployment.stack_name}. "
            "Deploy v3.18.2 before running this subcommand."
        )
    value = boto3.client("ssm", region_name=deployment.stack_region).get_parameter(
        Name=parameter_name
    )["Parameter"]["Value"]
    return frozenset(json.loads(value))


def command_publications(deployment: Deployment) -> None:
    allowlist = read_allowlist(deployment)
    reader = KnowledgeBaseReader(deployment)
    report = build_report(scan_bots(deployment), reader)

    # A published bot is a risk if it refers to a Knowledge Base that v3.18.2 does not allow.
    # A Knowledge Base that does not exist cannot be read, so it is not a risk.
    findings = [
        finding
        for finding in report.suspicious + report.others
        if finding.bot.is_published
        and finding.knowledge_base.error != "ResourceNotFoundException"
    ] + [
        Finding(
            bot,
            reader.read(knowledge_base_id),
            "Refers to an existing Knowledge Base that is not in allowedExistingKnowledgeBaseIds.",
        )
        for knowledge_base_id, bots in report.candidates.items()
        if knowledge_base_id not in allowlist
        for bot in bots
        if bot.is_published
    ]
    allowed = ", ".join(sorted(allowlist)) or "(none)"
    print_section(
        f"Published bots whose publication must be deleted ({len(findings)})",
        f"Allowed existing Knowledge Bases: {allowed}",
        format_findings(findings),
    )


def main():
    parser = argparse.ArgumentParser(
        description="List the Knowledge Bases referred to by bots (read-only)."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    knowledge_bases = subparsers.add_parser(
        "knowledge-bases",
        help="Step 2: list the Knowledge Bases to consider allowing, and the bots to investigate.",
    )
    add_deployment_arguments(knowledge_bases)
    publications = subparsers.add_parser(
        "publications",
        help="Step 4: list the published bots whose publication must be deleted. Run after deploying v3.18.2.",
    )
    add_deployment_arguments(publications)
    args = parser.parse_args()

    deployment = resolve_deployment(args)
    if args.command == "knowledge-bases":
        command_knowledge_bases(deployment)
    else:
        command_publications(deployment)


if __name__ == "__main__":
    main()
