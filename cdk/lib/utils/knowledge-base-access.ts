import { Stack } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import { Construct } from "constructs";

// Base name of the stack of shared Knowledge Bases. The stack of each environment is prefixed with
// the environment prefix, like the other stacks of the environment. See sharedKnowledgeBasesStackName.
export const SHARED_KNOWLEDGE_BASES_STACK_BASE_NAME = "BrChatSharedKbStack";

/**
 * Name of the stack of shared Knowledge Bases of an environment:
 * `BrChatSharedKbStack` for the default environment, `<envPrefix>-BrChatSharedKbStack` otherwise.
 *
 * Each environment has its own stack, because the stack contains only the Knowledge Bases of
 * the bots of the environment, and its data sources read the document bucket of the environment.
 *
 * NOTE: The backend receives this name in the environment variable `SHARED_KNOWLEDGE_BASES_STACK_NAME`
 * (backend/app/knowledge_base_access.py). The same rule is used in docs/migration/bedrock_chat_deployment.py.
 */
export function sharedKnowledgeBasesStackName(envPrefix: string): string {
  const sepHyphen = envPrefix ? "-" : "";
  return `${envPrefix}${sepHyphen}${SHARED_KNOWLEDGE_BASES_STACK_BASE_NAME}`;
}

// CloudFormation attaches this tag to the Knowledge Bases it creates. Users cannot add or remove `aws:` tags.
export const STACK_NAME_TAG_KEY = "aws:cloudformation:stack-name";

// Names of the stacks that create dedicated Knowledge Bases, in the syntax of IAM `StringLike`.
// NOTE: These stacks are not prefixed with the environment (cdk/bin/bedrock-custom-bot.ts),
// because they are distinguished by the bot ID. So this pattern matches those of all environments.
export const DEDICATED_KNOWLEDGE_BASE_STACK_NAME_PATTERN = "BrChatKbStack*";

// Actions that read the content or the configuration of a Knowledge Base.
const KNOWLEDGE_BASE_READ_ACTIONS = [
  "bedrock:Retrieve",
  "bedrock:GetKnowledgeBase",
  "bedrock:GetKnowledgeBaseDocuments",
  "bedrock:ListKnowledgeBaseDocuments",
  "bedrock:GetDataSource",
  "bedrock:ListDataSources",
  "bedrock:GetIngestionJob",
  "bedrock:ListIngestionJobs",
];

/**
 * ARN of the stack of shared Knowledge Bases of the environment, which is deployed in `bedrockRegion`.
 * The backend describes the stack to identify the shared Knowledge Bases.
 */
export function sharedKnowledgeBasesStackArn(
  stack: Stack,
  bedrockRegion: string,
  envPrefix: string
): string {
  return `arn:${stack.partition}:cloudformation:${bedrockRegion}:${stack.account}:stack/${sharedKnowledgeBasesStackName(envPrefix)}/*`;
}

/**
 * Deny reading Knowledge Bases other than the ones created by Bedrock Chat
 * (the shared Knowledge Bases of the environment and the dedicated Knowledge Bases)
 * and the ones listed in `allowedExistingKnowledgeBaseIds`.
 *
 * This is defense in depth. Isolation between users is enforced by the backend.
 */
export function denyUnmanagedKnowledgeBaseReadStatement(
  stack: Stack,
  bedrockRegion: string,
  envPrefix: string,
  allowedExistingKnowledgeBaseIds: string[]
): iam.PolicyStatement {
  const allowedArns = allowedExistingKnowledgeBaseIds.map(
    (id) =>
      `arn:${stack.partition}:bedrock:${bedrockRegion}:${stack.account}:knowledge-base/${id}`
  );
  return new iam.PolicyStatement({
    effect: iam.Effect.DENY,
    actions: KNOWLEDGE_BASE_READ_ACTIONS,
    // `notResources` must not be empty.
    ...(allowedArns.length > 0
      ? { notResources: allowedArns }
      : { resources: ["*"] }),
    conditions: {
      // True when the stack name matches none of the patterns, or the tag does not exist.
      StringNotLike: {
        [`aws:ResourceTag/${STACK_NAME_TAG_KEY}`]: [
          // Only the shared Knowledge Bases of this environment.
          sharedKnowledgeBasesStackName(envPrefix),
          DEDICATED_KNOWLEDGE_BASE_STACK_NAME_PATTERN,
        ],
      },
    },
  });
}

/**
 * Managed policy that restricts reading Knowledge Bases for the environment.
 *
 * It is created in BedrockChatStack and attached to the roles of the backend, the WebSocket API,
 * and the published APIs (imported by ARN). Updating `allowedExistingKnowledgeBaseIds` and deploying
 * BedrockChatStack updates this policy, and IAM applies it to all attached roles, including
 * the published APIs, without publishing them again.
 *
 * NOTE: Do not change the construct ID. The ARN is exported to the published APIs, and
 * CloudFormation does not allow changing an export that is imported.
 */
export function createKnowledgeBaseAccessPolicy(
  scope: Construct,
  bedrockRegion: string,
  envPrefix: string,
  allowedExistingKnowledgeBaseIds: string[]
): iam.ManagedPolicy {
  return new iam.ManagedPolicy(scope, "KnowledgeBaseAccessPolicy", {
    description:
      "Deny reading Knowledge Bases that are neither created by Bedrock Chat nor allowed by allowedExistingKnowledgeBaseIds.",
    statements: [
      denyUnmanagedKnowledgeBaseReadStatement(
        Stack.of(scope),
        bedrockRegion,
        envPrefix,
        allowedExistingKnowledgeBaseIds
      ),
    ],
  });
}
