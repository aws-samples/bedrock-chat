import { Stack } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import { Construct } from "constructs";

// NOTE: Must match the stack id in cdk/bin/bedrock-shared-knowledge-bases.ts
// and SHARED_KNOWLEDGE_BASES_STACK_NAME in backend/app/knowledge_base_access.py.
export const SHARED_KNOWLEDGE_BASES_STACK_NAME = "BrChatSharedKbStack";

// CloudFormation attaches this tag to the Knowledge Bases it creates. Users cannot add or remove `aws:` tags.
export const STACK_NAME_TAG_KEY = "aws:cloudformation:stack-name";

// Names of the stacks that create the Knowledge Bases of the environment, in the syntax of IAM `StringLike`.
// The IAM roles are created per environment, so each role allows only the Knowledge Bases of its environment.
// NOTE: The stack names do not include the environment prefix yet
// (cdk/bin/bedrock-shared-knowledge-bases.ts and cdk/bin/bedrock-custom-bot.ts).
// When they do, change these to include `${envPrefix}-`.
export const SHARED_KNOWLEDGE_BASE_STACK_NAME_PATTERN = SHARED_KNOWLEDGE_BASES_STACK_NAME;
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
 * ARN of the stack of shared Knowledge Bases, which is deployed in `bedrockRegion`.
 * The backend describes the stack to identify the shared Knowledge Bases.
 */
export function sharedKnowledgeBasesStackArn(
  stack: Stack,
  bedrockRegion: string
): string {
  return `arn:${stack.partition}:cloudformation:${bedrockRegion}:${stack.account}:stack/${SHARED_KNOWLEDGE_BASES_STACK_NAME}/*`;
}

/**
 * Deny reading Knowledge Bases other than the ones created by Bedrock Chat for the environment
 * and the ones listed in `allowedExistingKnowledgeBaseIds`.
 *
 * This is defense in depth. Isolation between users is enforced by the backend.
 */
export function denyUnmanagedKnowledgeBaseReadStatement(
  stack: Stack,
  bedrockRegion: string,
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
          SHARED_KNOWLEDGE_BASE_STACK_NAME_PATTERN,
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
  allowedExistingKnowledgeBaseIds: string[]
): iam.ManagedPolicy {
  return new iam.ManagedPolicy(scope, "KnowledgeBaseAccessPolicy", {
    description:
      "Deny reading Knowledge Bases that are neither created by Bedrock Chat nor allowed by allowedExistingKnowledgeBaseIds.",
    statements: [
      denyUnmanagedKnowledgeBaseReadStatement(
        Stack.of(scope),
        bedrockRegion,
        allowedExistingKnowledgeBaseIds
      ),
    ],
  });
}
