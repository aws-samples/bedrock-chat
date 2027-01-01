import { execFileSync } from "child_process";
import { App, Stack } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";
import * as s3 from "aws-cdk-lib/aws-s3";
import { ApiPublishCodebuild } from "../lib/constructs/api-publish-codebuild";
import { BedrockCustomBotCodebuild } from "../lib/constructs/bedrock-custom-bot-codebuild";

const props = {
  envName: "default",
  envPrefix: "",
  bedrockRegion: "us-east-1",
};

function deployCommand(
  create: (stack: Stack, sourceBucket: s3.Bucket) => void
): string {
  const stack = new Stack(new App(), "TestStack");
  create(stack, new s3.Bucket(stack, "SourceBucket"));
  const projects = Template.fromStack(stack).findResources(
    "AWS::CodeBuild::Project"
  );
  const buildSpecs = Object.values(projects).map((project) =>
    JSON.parse(project.Properties.Source.BuildSpec)
  );
  expect(buildSpecs).toHaveLength(1);
  const commands: string[] = buildSpecs[0].phases.build.commands;
  const deploy = commands.filter((command) =>
    command.startsWith("npx cdk deploy ")
  );
  expect(deploy).toHaveLength(1);
  return deploy[0];
}

/**
 * Run `command` with `sh`, with `npx` replaced by a function that prints its
 * arguments, and return the arguments.
 */
function argumentsOf(command: string, env: Record<string, string>): string[] {
  const output = execFileSync(
    "sh",
    [
      "-c",
      `npx() { for arg in "$@"; do printf '%s\\0' "$arg"; done; }; ${command}`,
    ],
    { env: { PATH: process.env.PATH, ...env }, encoding: "utf-8" }
  );
  return output.split("\0").slice(0, -1);
}

describe.each([
  {
    name: "BedrockCustomBotCodebuild",
    variable: "BOT_ID",
    stackNamePrefix: "BrChatKbStack",
    create: (stack: Stack, sourceBucket: s3.Bucket) =>
      new BedrockCustomBotCodebuild(stack, "Codebuild", {
        ...props,
        sourceBucket,
      }),
  },
  {
    name: "ApiPublishCodebuild",
    variable: "PUBLISHED_API_ID",
    stackNamePrefix: "ApiPublishmentStack",
    create: (stack: Stack, sourceBucket: s3.Bucket) =>
      new ApiPublishCodebuild(stack, "Codebuild", {
        ...props,
        sourceBucket,
      }),
  },
])("$name", ({ variable, stackNamePrefix, create }) => {
  test("passes the stack name as a single argument", () => {
    const command = deployCommand(create);
    const value = "01MB7F4AE6EM3KG3F713RRZGA3 X";
    expect(argumentsOf(command, { [variable]: value })).toEqual([
      "cdk",
      "deploy",
      "--require-approval",
      "never",
      `${stackNamePrefix}${value}`,
    ]);
  });
});
