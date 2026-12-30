"""Access control for Knowledge Bases referenced by bots.

A bot can refer to a Knowledge Base which is not managed by this application
(`exist_knowledge_base_id`). Only the Knowledge Bases listed in the deployment
parameter `allowedExistingKnowledgeBaseIds` can be referenced in this way.

The Knowledge Bases created by Bedrock Chat must never be referenced as an
existing Knowledge Base, even if they are listed by mistake:

- The shared Knowledge Bases contain the documents of many bots and separate
  them only by the metadata filter on the `tenants` key. They are identified by
  the outputs of the stack of shared Knowledge Bases of the environment
  (`BrChatSharedKbStack` or `<envPrefix>-BrChatSharedKbStack`).
- The dedicated Knowledge Bases contain the documents of their owners. They are
  identified by the tag `aws:cloudformation:stack-name`, which CloudFormation
  attaches automatically and users cannot change (shared ones also have it).
"""

import fnmatch
import json
import logging
import os
import time

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

BEDROCK_REGION = os.environ.get("BEDROCK_REGION", "us-east-1")
# Name of the SSM parameter that holds `allowedExistingKnowledgeBaseIds` as a JSON array.
# The parameter is managed by BedrockChatStack, so changes apply to all handlers, including published APIs.
# Note: parameter is defined on cdk/lib/bedrock-chat-stack.ts
ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME = os.environ.get(
    "ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME"
)

# Name of the stack of shared Knowledge Bases of the default environment.
DEFAULT_SHARED_KNOWLEDGE_BASES_STACK_NAME = "BrChatSharedKbStack"
# Note: output naming rule is defined on cdk/lib/bedrock-shared-knowledge-bases-stack.ts
SHARED_KNOWLEDGE_BASE_ID_OUTPUT_PREFIX = "KnowledgeBaseId"

# CloudFormation attaches this tag to the Knowledge Bases it creates.
STACK_NAME_TAG_KEY = "aws:cloudformation:stack-name"
# Names of the stacks that create Knowledge Bases in any environment, with or without an environment prefix.
# These are intentionally broader than the IAM policy (cdk/lib/utils/knowledge-base-access.ts), which allows
# only the environment of the role: a Knowledge Base of any environment must be rejected as an existing one.
MANAGED_KNOWLEDGE_BASE_STACK_NAME_PATTERNS = (
    "BrChatKbStack*",
    "*-BrChatKbStack*",
    "BrChatSharedKbStack",
    "*-BrChatSharedKbStack",
)

SHARED_KNOWLEDGE_BASE_IDS_CACHE_TTL_SECONDS = 300
ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_CACHE_TTL_SECONDS = 300
MANAGED_KNOWLEDGE_BASE_CACHE_TTL_SECONDS = 300

_shared_knowledge_base_ids_cache: tuple[float, frozenset[str]] | None = None
_allowed_existing_knowledge_base_ids_cache: tuple[float, frozenset[str]] | None = None
_managed_knowledge_base_cache: dict[str, tuple[float, bool]] = {}


class ExistingKnowledgeBaseNotAllowedError(PermissionError):
    pass


def _parse_allowed_existing_knowledge_base_ids(value: str) -> frozenset[str]:
    try:
        ids = json.loads(value)
    except json.JSONDecodeError:
        logger.error("Failed to parse allowedExistingKnowledgeBaseIds as JSON")
        return frozenset()

    if not isinstance(ids, list) or not all(isinstance(kb_id, str) for kb_id in ids):
        logger.error("allowedExistingKnowledgeBaseIds must be a JSON array of strings")
        return frozenset()

    return frozenset(ids)


def get_allowed_existing_knowledge_base_ids() -> frozenset[str]:
    """Return the IDs of Knowledge Bases which bots may refer to as an existing Knowledge Base.

    Returns an empty set (nothing is allowed) if the parameter is not configured or its value is invalid.
    Raises an exception if the parameter cannot be read, so that callers fail closed.
    """
    global _allowed_existing_knowledge_base_ids_cache

    if not ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME:
        return frozenset()

    now = time.monotonic()
    if _allowed_existing_knowledge_base_ids_cache is not None:
        cached_at, cached_ids = _allowed_existing_knowledge_base_ids_cache
        if now - cached_at < ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_CACHE_TTL_SECONDS:
            return cached_ids

    # The parameter is in the region of BedrockChatStack, where the handlers run.
    ssm = boto3.client("ssm")
    value = ssm.get_parameter(Name=ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME)[
        "Parameter"
    ]["Value"]
    ids = _parse_allowed_existing_knowledge_base_ids(value)
    _allowed_existing_knowledge_base_ids_cache = (now, ids)
    return ids


def get_shared_knowledge_bases_stack_name() -> str:
    """Return the name of the stack of shared Knowledge Bases of the environment.

    The name is passed in `SHARED_KNOWLEDGE_BASES_STACK_NAME`.
    Note: stack naming rule is defined on cdk/lib/utils/knowledge-base-access.ts (`sharedKnowledgeBasesStackName`)
    Handlers deployed by earlier versions, such as published APIs, do not have the variable.
    They belong to the default environment or have not been migrated, so use the name of the default environment.
    """
    return (
        os.environ.get("SHARED_KNOWLEDGE_BASES_STACK_NAME")
        or DEFAULT_SHARED_KNOWLEDGE_BASES_STACK_NAME
    )


def _fetch_shared_knowledge_base_ids() -> frozenset[str]:
    cfn = boto3.client("cloudformation", region_name=BEDROCK_REGION)
    try:
        response = cfn.describe_stacks(
            StackName=get_shared_knowledge_bases_stack_name()
        )
    except ClientError as e:
        error = e.response.get("Error", {})
        if error.get("Code") == "ValidationError" and "does not exist" in error.get(
            "Message", ""
        ):
            # No shared Knowledge Bases have been built yet.
            return frozenset()

        raise

    outputs = response["Stacks"][0].get("Outputs", [])
    return frozenset(
        output["OutputValue"]
        for output in outputs
        if output.get("OutputKey", "").startswith(
            SHARED_KNOWLEDGE_BASE_ID_OUTPUT_PREFIX
        )
        and "OutputValue" in output
    )


def get_shared_knowledge_base_ids() -> frozenset[str]:
    """Return the IDs of the shared Knowledge Bases of the environment.

    Raises an exception if they cannot be determined, so that callers fail closed.
    """
    global _shared_knowledge_base_ids_cache

    now = time.monotonic()
    if _shared_knowledge_base_ids_cache is not None:
        cached_at, cached_ids = _shared_knowledge_base_ids_cache
        if now - cached_at < SHARED_KNOWLEDGE_BASE_IDS_CACHE_TTL_SECONDS:
            return cached_ids

    ids = _fetch_shared_knowledge_base_ids()
    _shared_knowledge_base_ids_cache = (now, ids)
    return ids


def is_shared_knowledge_base(knowledge_base_id: str) -> bool:
    return knowledge_base_id in get_shared_knowledge_base_ids()


def _fetch_is_managed_knowledge_base(knowledge_base_id: str) -> bool:
    client = boto3.client("bedrock-agent", region_name=BEDROCK_REGION)
    knowledge_base = client.get_knowledge_base(knowledgeBaseId=knowledge_base_id)
    arn = knowledge_base["knowledgeBase"]["knowledgeBaseArn"]
    tags = client.list_tags_for_resource(resourceArn=arn).get("tags", {})
    return is_managed_stack_name(tags.get(STACK_NAME_TAG_KEY))


def is_managed_stack_name(stack_name: str | None) -> bool:
    """Return whether the stack creates Knowledge Bases of Bedrock Chat. Same matching as IAM `StringLike`."""
    if not stack_name:
        return False
    return any(
        fnmatch.fnmatchcase(stack_name, pattern)
        for pattern in MANAGED_KNOWLEDGE_BASE_STACK_NAME_PATTERNS
    )


def is_managed_knowledge_base(knowledge_base_id: str) -> bool:
    """Return whether the Knowledge Base was created by Bedrock Chat (in any environment).

    Raises an exception if it cannot be determined, so that callers fail closed.
    """
    now = time.monotonic()
    cached = _managed_knowledge_base_cache.get(knowledge_base_id)
    if cached is not None:
        cached_at, cached_result = cached
        if now - cached_at < MANAGED_KNOWLEDGE_BASE_CACHE_TTL_SECONDS:
            return cached_result

    result = _fetch_is_managed_knowledge_base(knowledge_base_id)
    _managed_knowledge_base_cache[knowledge_base_id] = (now, result)
    return result


def validate_existing_knowledge_base_id(knowledge_base_id: str) -> None:
    """Raise `ExistingKnowledgeBaseNotAllowedError` unless the bot may refer to the Knowledge Base."""
    if knowledge_base_id not in get_allowed_existing_knowledge_base_ids():
        raise ExistingKnowledgeBaseNotAllowedError(
            f"Knowledge Base {knowledge_base_id} is not allowed to be used as an existing Knowledge Base. "
            "Ask the administrator to add it to `allowedExistingKnowledgeBaseIds`."
        )

    if is_shared_knowledge_base(knowledge_base_id):
        logger.error(
            f"Shared Knowledge Base {knowledge_base_id} is listed in allowedExistingKnowledgeBaseIds. "
            "It is rejected because it contains documents of other bots."
        )
        raise ExistingKnowledgeBaseNotAllowedError(
            f"Knowledge Base {knowledge_base_id} is not allowed to be used as an existing Knowledge Base."
        )

    if is_managed_knowledge_base(knowledge_base_id):
        logger.error(
            f"Knowledge Base {knowledge_base_id} created by Bedrock Chat is listed in allowedExistingKnowledgeBaseIds. "
            "It is rejected because it contains documents of its owner."
        )
        raise ExistingKnowledgeBaseNotAllowedError(
            f"Knowledge Base {knowledge_base_id} is not allowed to be used as an existing Knowledge Base."
        )
