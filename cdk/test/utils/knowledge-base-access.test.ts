import { App, Stack } from "aws-cdk-lib";
import { denyUnmanagedKnowledgeBaseReadStatement } from "../../lib/utils/knowledge-base-access";

describe("denyUnmanagedKnowledgeBaseReadStatement", () => {
  const stack = new Stack(new App(), "TestStack", {
    env: { account: "123456789012", region: "us-west-2" },
  });

  test("should deny all unmanaged Knowledge Bases when no existing Knowledge Base is allowed", () => {
    // When
    const statement = stack.resolve(
      denyUnmanagedKnowledgeBaseReadStatement(stack, "us-east-1", []).toStatementJson()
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

  test("should exclude the allowed existing Knowledge Bases", () => {
    // When
    const statement = stack.resolve(
      denyUnmanagedKnowledgeBaseReadStatement(stack, "us-east-1", [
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
