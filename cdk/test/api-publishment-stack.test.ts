import * as cdk from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { ApiPublishmentStack } from "../lib/api-publishment-stack";

const PARAMETER_NAME = "/bedrock-chat/default/allowed-existing-knowledge-base-ids";
const KNOWLEDGE_BASE_ACCESS_POLICY_ARN =
  "arn:aws:iam::123456789012:policy/KnowledgeBaseAccessPolicy";

describe("ApiPublishmentStack", () => {
  const app = new cdk.App();
  const stack = new ApiPublishmentStack(app, "ApiPublishmentStackTestBot", {
    env: { account: "123456789012", region: "us-west-2" },
    bedrockRegion: "us-east-1",
    enableBedrockCrossRegionInference: true,
    conversationTableName: "ConversationTable",
    botTableName: "BotTable",
    tableAccessRoleArn: "arn:aws:iam::123456789012:role/TableAccessRole",
    webAclArn: "arn:aws:wafv2:us-west-2:123456789012:regional/webacl/test/id",
    largeMessageBucketName: "large-message-bucket",
    usagePlan: {},
    allowedExistingKnowledgeBaseIdsParameterName: PARAMETER_NAME,
    knowledgeBaseAccessPolicyArn: KNOWLEDGE_BASE_ACCESS_POLICY_ARN,
    envPrefix: "dev",
  });
  const template = Template.fromStack(stack);

  /** Return the logical ID of the role of the Lambda function whose logical ID starts with `prefix`. */
  const roleOf = (prefix: string): string => {
    const [fn] = Object.entries(
      template.findResources("AWS::Lambda::Function")
    ).filter(([id]) => id.startsWith(prefix));
    expect(fn).toBeDefined();
    return fn[1].Properties.Role["Fn::GetAtt"][0];
  };

  /** Return all actions allowed or denied by the inline policies of the role. */
  const actionsOf = (roleId: string): string[] =>
    Object.values(
      template.findResources("AWS::IAM::Policy", {
        Properties: { Roles: Match.arrayWith([{ Ref: roleId }]) },
      })
    ).flatMap((policy) =>
      policy.Properties.PolicyDocument.Statement.flatMap(
        (statement: { Action: string | string[] }) =>
          ([] as string[]).concat(statement.Action)
      )
    );

  const apiHandlerRole = roleOf("ApiHandler");
  const sqsConsumeHandlerRole = roleOf("SqsConsumeHandler");

  test("handlers use separate roles", () => {
    expect(apiHandlerRole).not.toEqual(sqsConsumeHandlerRole);
  });

  test("ApiHandler cannot call Bedrock or consume the queue", () => {
    const actions = actionsOf(apiHandlerRole);

    expect(actions).toContain("sqs:SendMessage");
    expect(actions).toContain("sts:AssumeRole");
    expect(actions.some((action) => action.startsWith("bedrock:"))).toBe(false);
    expect(actions).not.toContain("sqs:ReceiveMessage");
    expect(actions).not.toContain("s3:PutObject");
    expect(actions).not.toContain("cloudformation:DescribeStacks");
    expect(actions).not.toContain("ssm:GetParameter");
  });

  test("SqsConsumeHandler can call Bedrock and consume the queue, but not send", () => {
    const actions = actionsOf(sqsConsumeHandlerRole);

    expect(actions).toContain("bedrock:*");
    expect(actions).toContain("sqs:ReceiveMessage");
    expect(actions).toContain("sts:AssumeRole");
    expect(actions).toContain("cloudformation:DescribeStacks");
    expect(actions).toContain("ssm:GetParameter");
    expect(actions).not.toContain("sqs:SendMessage");
    expect(actions).not.toContain("s3:DeleteObject*");
  });

  test("only SqsConsumeHandler has the Knowledge Base access policy of BedrockChatStack", () => {
    const managedPolicyArns = (roleId: string): unknown[] =>
      template.toJSON().Resources[roleId].Properties.ManagedPolicyArns;

    expect(managedPolicyArns(sqsConsumeHandlerRole)).toContain(
      KNOWLEDGE_BASE_ACCESS_POLICY_ARN
    );
    expect(managedPolicyArns(apiHandlerRole)).not.toContain(
      KNOWLEDGE_BASE_ACCESS_POLICY_ARN
    );
  });

  test("both handlers know the large message bucket", () => {
    for (const prefix of ["ApiHandler", "SqsConsumeHandler"]) {
      const [fn] = Object.entries(
        template.findResources("AWS::Lambda::Function")
      ).filter(([id]) => id.startsWith(prefix));
      expect(fn[1].Properties.Environment.Variables.LARGE_MESSAGE_BUCKET).toBe(
        "large-message-bucket"
      );
    }
  });

  test("only SqsConsumeHandler reads the allowlist from the SSM parameter", () => {
    const variables = (prefix: string) =>
      Object.entries(template.findResources("AWS::Lambda::Function")).filter(
        ([id]) => id.startsWith(prefix)
      )[0][1].Properties.Environment.Variables;

    expect(
      variables("SqsConsumeHandler").ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME
    ).toBe(PARAMETER_NAME);
    for (const prefix of ["ApiHandler", "SqsConsumeHandler"]) {
      expect(variables(prefix).ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS).toBeUndefined();
    }
    expect(
      variables("ApiHandler").ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME
    ).toBeUndefined();
  });

  test("SqsConsumeHandler identifies the shared Knowledge Bases of the environment", () => {
    const [fn] = Object.entries(
      template.findResources("AWS::Lambda::Function")
    ).filter(([id]) => id.startsWith("SqsConsumeHandler"));
    expect(
      fn[1].Properties.Environment.Variables.SHARED_KNOWLEDGE_BASES_STACK_NAME
    ).toBe("dev-BrChatSharedKbStack");
    const describeStacks = Object.values(
      template.findResources("AWS::IAM::Policy", {
        Properties: { Roles: Match.arrayWith([{ Ref: sqsConsumeHandlerRole }]) },
      })
    )
      .flatMap((policy) => policy.Properties.PolicyDocument.Statement)
      .find(
        (statement: { Action: string | string[] }) =>
          statement.Action === "cloudformation:DescribeStacks"
      );
    expect(JSON.stringify(describeStacks.Resource)).toContain(
      ":cloudformation:us-east-1:123456789012:stack/dev-BrChatSharedKbStack/*"
    );
  });

  test("no inline Deny for Knowledge Bases remains", () => {
    const statements = Object.values(
      template.findResources("AWS::IAM::Policy")
    ).flatMap(
      (policy) => policy.Properties.PolicyDocument.Statement as { Effect: string }[]
    );

    expect(statements.some((statement) => statement.Effect === "Deny")).toBe(false);
  });
});
