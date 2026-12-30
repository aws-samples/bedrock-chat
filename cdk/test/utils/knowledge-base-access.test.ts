import { App, Stack } from "aws-cdk-lib";
import {
  denyUnmanagedKnowledgeBaseReadStatement,
  sharedKnowledgeBasesStackArn,
  sharedKnowledgeBasesStackName,
} from "../../lib/utils/knowledge-base-access";

describe("sharedKnowledgeBasesStackName", () => {
  test("should not prefix the stack of the default environment", () => {
    expect(sharedKnowledgeBasesStackName("")).toBe("BrChatSharedKbStack");
  });

  test("should prefix the stack of other environments", () => {
    expect(sharedKnowledgeBasesStackName("dev")).toBe("dev-BrChatSharedKbStack");
  });
});

describe("sharedKnowledgeBasesStackArn", () => {
  const stack = new Stack(new App(), "TestStack", {
    env: { account: "123456789012", region: "us-west-2" },
  });

  test("should point to the stack of the environment in bedrockRegion", () => {
    const arn = JSON.stringify(
      stack.resolve(sharedKnowledgeBasesStackArn(stack, "us-east-1", "dev"))
    );
    expect(arn).toContain(
      ":cloudformation:us-east-1:123456789012:stack/dev-BrChatSharedKbStack/*"
    );
  });
});

describe("denyUnmanagedKnowledgeBaseReadStatement", () => {
  const stack = new Stack(new App(), "TestStack", {
    env: { account: "123456789012", region: "us-west-2" },
  });

  test("should deny all unmanaged Knowledge Bases when no existing Knowledge Base is allowed", () => {
    // When
    const statement = stack.resolve(
      denyUnmanagedKnowledgeBaseReadStatement(stack, "us-east-1", "", []).toStatementJson()
    );

    // Then
    expect(statement.Effect).toBe("Deny");
    expect(statement.Action).toContain("bedrock:Retrieve");
    expect(statement.Resource).toBe("*");
    expect(statement.NotResource).toBeUndefined();
    expect(statement.Condition).toEqual({
      StringNotLike: {
        "aws:ResourceTag/aws:cloudformation:stack-name": [
          "BrChatSharedKbStack",
          "BrChatKbStack*",
        ],
      },
    });
  });

  test("should allow only the shared Knowledge Bases of the environment", () => {
    // When
    const statement = stack.resolve(
      denyUnmanagedKnowledgeBaseReadStatement(stack, "us-east-1", "dev", []).toStatementJson()
    );

    // Then
    expect(statement.Condition).toEqual({
      StringNotLike: {
        "aws:ResourceTag/aws:cloudformation:stack-name": [
          "dev-BrChatSharedKbStack",
          "BrChatKbStack*",
        ],
      },
    });
  });

  test("should exclude the allowed existing Knowledge Bases", () => {
    // When
    const statement = stack.resolve(
      denyUnmanagedKnowledgeBaseReadStatement(stack, "us-east-1", "", [
        "ABCDEFGHIJ",
        "KLMNOPQRST",
      ]).toStatementJson()
    );

    // Then
    expect(statement.Resource).toBeUndefined();
    // The partition is resolved by CloudFormation (`AWS::Partition`).
    expect(statement.NotResource).toHaveLength(2);
    const notResource = JSON.stringify(statement.NotResource);
    expect(notResource).toContain(
      ":bedrock:us-east-1:123456789012:knowledge-base/ABCDEFGHIJ"
    );
    expect(notResource).toContain(
      ":bedrock:us-east-1:123456789012:knowledge-base/KLMNOPQRST"
    );
  });
});
