"""Resolve information of a Bedrock Chat deployment from its CloudFormation stacks.

Used by the migration scripts in this directory.
"""

import argparse
import sys
from dataclasses import dataclass

import boto3
from botocore.exceptions import ClientError

# Note: stack naming rule is defined on cdk/bin/bedrock-chat.ts,
# and envPrefix is derived from envName on cdk/lib/utils/parameter-models.ts.
BEDROCK_CHAT_STACK_NAME = "BedrockChatStack"
# Note: stack naming rule is defined on cdk/lib/utils/knowledge-base-access.ts (`sharedKnowledgeBasesStackName`).
SHARED_KNOWLEDGE_BASES_STACK_BASE_NAME = "BrChatSharedKbStack"


@dataclass
class Deployment:
    stack_name: str
    # Stack of the shared Knowledge Bases of the environment, in `bedrock_region`.
    shared_knowledge_bases_stack_name: str
    stack_region: str
    bot_table_name: str
    bedrock_region: str
    # Outputs of BedrockChatStack
    outputs: dict[str, str]


def add_deployment_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--env-name",
        default="default",
        help="`envName` of the deployment (the value of `-c envName=...`). Defaults to `default`.",
    )
    parser.add_argument(
        "--region",
        default=None,
        help="Region of BedrockChatStack. Defaults to the region of your AWS CLI configuration.",
    )


def _compose_env_stack_name(env_name: str, base_name: str) -> str:
    env_prefix = "" if env_name == "default" else env_name
    return f"{env_prefix}-{base_name}" if env_prefix else base_name


def compose_stack_name(env_name: str) -> str:
    return _compose_env_stack_name(env_name, BEDROCK_CHAT_STACK_NAME)


def compose_shared_knowledge_bases_stack_name(env_name: str) -> str:
    return _compose_env_stack_name(env_name, SHARED_KNOWLEDGE_BASES_STACK_BASE_NAME)


def resolve_deployment(args: argparse.Namespace) -> Deployment:
    stack_region = args.region or boto3.session.Session().region_name
    if not stack_region:
        sys.exit(
            "Region of BedrockChatStack is not configured. Specify --region, or configure the region of your AWS CLI."
        )

    stack_name = compose_stack_name(args.env_name)
    cfn = boto3.client("cloudformation", region_name=stack_region)
    try:
        stack = cfn.describe_stacks(StackName=stack_name)["Stacks"][0]
    except ClientError as e:
        sys.exit(
            f"Failed to describe {stack_name} in {stack_region}: {e}\n"
            "Check --env-name and --region."
        )

    outputs = {
        output["OutputKey"]: output["OutputValue"]
        for output in stack.get("Outputs", [])
        if "OutputKey" in output and "OutputValue" in output
    }
    for key in ("BotTableNameV3", "DocumentBucketName"):
        if key not in outputs:
            sys.exit(f"Output {key} is not found in {stack_name}.")

    # The document bucket is created in `bedrockRegion` (BedrockRegionResourcesStack).
    location = boto3.client("s3", region_name=stack_region).get_bucket_location(
        Bucket=outputs["DocumentBucketName"]
    )
    bedrock_region = location.get("LocationConstraint") or "us-east-1"

    deployment = Deployment(
        stack_name=stack_name,
        shared_knowledge_bases_stack_name=compose_shared_knowledge_bases_stack_name(
            args.env_name
        ),
        stack_region=stack_region,
        bot_table_name=outputs["BotTableNameV3"],
        bedrock_region=bedrock_region,
        outputs=outputs,
    )
    # Print to standard error, so that standard output contains only the result.
    print(
        f"Stack: {deployment.stack_name} ({deployment.stack_region})\n"
        f"Bot table: {deployment.bot_table_name}\n"
        f"bedrockRegion: {deployment.bedrock_region}",
        file=sys.stderr,
    )
    return deployment
