import * as cdk from "aws-cdk-lib";
import { CfnOutput, Stack, StackProps } from "aws-cdk-lib";
import { Construct } from "constructs";
import * as apigateway from "aws-cdk-lib/aws-apigateway";
import { DockerImageCode, DockerImageFunction } from "aws-cdk-lib/aws-lambda";
import * as iam from "aws-cdk-lib/aws-iam";
import * as ssm from "aws-cdk-lib/aws-ssm";
import * as lambdaEventSources from "aws-cdk-lib/aws-lambda-event-sources";
import * as path from "path";
import { Platform } from "aws-cdk-lib/aws-ecr-assets";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import * as sqs from "aws-cdk-lib/aws-sqs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as logs from "aws-cdk-lib/aws-logs";
import { excludeDockerImage } from "./constants/docker";
import {
  sharedKnowledgeBasesStackArn,
  sharedKnowledgeBasesStackName,
} from "./utils/knowledge-base-access";

interface ApiPublishmentStackProps extends StackProps {
  readonly bedrockRegion: string;
  readonly enableBedrockCrossRegionInference: boolean;
  readonly conversationTableName: string;
  readonly botTableName: string;
  readonly tableAccessRoleArn: string;
  readonly webAclArn: string;
  readonly usagePlan: apigateway.UsagePlanProps;
  readonly deploymentStage?: string;
  // Name of the SSM parameter of `allowedExistingKnowledgeBaseIds`, exported by BedrockChatStack.
  readonly allowedExistingKnowledgeBaseIdsParameterName: string;
  // ARN of the managed policy exported by BedrockChatStack. See createKnowledgeBaseAccessPolicy.
  readonly knowledgeBaseAccessPolicyArn: string;
  // Environment prefix of the BedrockChatStack that publishes this API.
  readonly envPrefix: string;
  readonly largeMessageBucketName: string;
  readonly corsOptions?: apigateway.CorsOptions;
}

export class ApiPublishmentStack extends Stack {
  public readonly chatQueue: sqs.Queue;
  constructor(scope: Construct, id: string, props: ApiPublishmentStackProps) {
    super(scope, id, props);

    console.log(`usagePlan: ${JSON.stringify(props.usagePlan)}`); // DEBUG

    const deploymentStage = props.deploymentStage ?? "dev";

    const chatQueueDLQ = new sqs.Queue(this, "ChatQueueDlq", {
      retentionPeriod: cdk.Duration.days(14),
    });
    const chatQueue = new sqs.Queue(this, "ChatQueue", {
      visibilityTimeout: cdk.Duration.minutes(30),
      deadLetterQueue: {
        maxReceiveCount: 2, // one retry
        queue: chatQueueDLQ,
      },
    });

    const largeMessageBucket = s3.Bucket.fromBucketName(
      this,
      "LargeMessageBucket",
      props.largeMessageBucketName
    );
    // Managed by BedrockChatStack, so changes of the allowlist apply without publishing again.
    const allowedExistingKnowledgeBaseIdsParameter =
      ssm.StringParameter.fromStringParameterAttributes(
        this,
        "AllowedExistingKnowledgeBaseIds",
        {
          parameterName: props.allowedExistingKnowledgeBaseIdsParameterName,
          // The name starts with "/".
          simpleName: false,
        }
      );

    // Each handler has its own role with only the permissions it needs.
    const createHandlerRole = (id: string) => {
      const role = new iam.Role(this, id, {
        assumedBy: new iam.ServicePrincipal("lambda.amazonaws.com"),
      });
      role.addManagedPolicy(
        iam.ManagedPolicy.fromAwsManagedPolicyName(
          "service-role/AWSLambdaBasicExecutionRole"
        )
      );
      role.addToPolicy(
        // Assume the table access role for row-level access control.
        new iam.PolicyStatement({
          actions: ["sts:AssumeRole"],
          resources: [props.tableAccessRoleArn],
        })
      );
      return role;
    };

    // ApiHandler accepts requests: it sends messages to the queue and reads conversations.
    // It does not call Bedrock.
    const apiHandlerRole = createHandlerRole("ApiHandlerRole");
    largeMessageBucket.grantRead(apiHandlerRole);

    // SqsConsumeHandler generates responses: it calls Bedrock (models, Knowledge Bases, Guardrails)
    // and stores conversations.
    const sqsConsumeHandlerRole = createHandlerRole("SqsConsumeHandlerRole");
    sqsConsumeHandlerRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ["bedrock:*"],
        resources: ["*"],
      })
    );
    // Defense in depth: only Knowledge Bases created by Bedrock Chat or allowed explicitly can be read.
    // The policy is managed by BedrockChatStack, so changes of the allowlist are applied without publishing again.
    sqsConsumeHandlerRole.addManagedPolicy(
      iam.ManagedPolicy.fromManagedPolicyArn(
        this,
        "KnowledgeBaseAccessPolicy",
        props.knowledgeBaseAccessPolicyArn
      )
    );
    sqsConsumeHandlerRole.addToPolicy(
      // Identify the shared Knowledge Bases to enforce the tenant filter on retrieval.
      new iam.PolicyStatement({
        actions: ["cloudformation:DescribeStacks"],
        resources: [
          sharedKnowledgeBasesStackArn(
            Stack.of(this),
            props.bedrockRegion,
            props.envPrefix
          ),
        ],
      })
    );
    allowedExistingKnowledgeBaseIdsParameter.grantRead(sqsConsumeHandlerRole);
    largeMessageBucket.grantRead(sqsConsumeHandlerRole);
    largeMessageBucket.grantPut(sqsConsumeHandlerRole);

    // Handler for FastAPI
    const apiHandler = new DockerImageFunction(this, "ApiHandler", {
      code: DockerImageCode.fromImageAsset(
        path.join(__dirname, "../../backend"),
        {
          platform: Platform.LINUX_AMD64,
          file: "Dockerfile",
          exclude: [...excludeDockerImage],
        }
      ),
      memorySize: 1024,
      timeout: cdk.Duration.minutes(15),
      environment: {
        PUBLISHED_API_ID: id.replace("ApiPublishmentStack", ""),
        QUEUE_URL: chatQueue.queueUrl,
        CONVERSATION_TABLE_NAME: props.conversationTableName,
        BOT_TABLE_NAME: props.botTableName,
        CORS_ALLOW_ORIGINS: (props.corsOptions?.allowOrigins ?? ["*"]).join(
          ","
        ),
        ACCOUNT: Stack.of(this).account,
        REGION: Stack.of(this).region,
        BEDROCK_REGION: props.bedrockRegion,
        LARGE_MESSAGE_BUCKET: props.largeMessageBucketName,
        TABLE_ACCESS_ROLE_ARN: props.tableAccessRoleArn,
      },
      role: apiHandlerRole,
      logRetention: logs.RetentionDays.THREE_MONTHS,
    });

    // Handler for SQS consumer
    const sqsConsumeHandler = new DockerImageFunction(
      this,
      "SqsConsumeHandler",
      {
        code: DockerImageCode.fromImageAsset(
          path.join(__dirname, "../../backend"),
          {
            platform: Platform.LINUX_AMD64,
            file: "lambda.Dockerfile",
            cmd: ["app.sqs_consumer.handler"],
            exclude: [...excludeDockerImage],
          }
        ),
        memorySize: 1024,
        timeout: cdk.Duration.minutes(15),
        environment: {
          PUBLISHED_API_ID: id.replace("ApiPublishmentStack", ""),
          QUEUE_URL: chatQueue.queueUrl,
          CONVERSATION_TABLE_NAME: props.conversationTableName,
          BOT_TABLE_NAME: props.botTableName,
          CORS_ALLOW_ORIGINS: (props.corsOptions?.allowOrigins ?? ["*"]).join(
            ","
          ),
          ACCOUNT: Stack.of(this).account,
          REGION: Stack.of(this).region,
          ENABLE_BEDROCK_CROSS_REGION_INFERENCE: props.enableBedrockCrossRegionInference.toString(),
          BEDROCK_REGION: props.bedrockRegion,
          LARGE_MESSAGE_BUCKET: props.largeMessageBucketName,
          TABLE_ACCESS_ROLE_ARN: props.tableAccessRoleArn,
          ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME:
            props.allowedExistingKnowledgeBaseIdsParameterName,
          SHARED_KNOWLEDGE_BASES_STACK_NAME: sharedKnowledgeBasesStackName(
            props.envPrefix
          ),
        },
        role: sqsConsumeHandlerRole,
        logRetention: logs.RetentionDays.THREE_MONTHS,
      }
    );
    sqsConsumeHandler.addEventSource(
      new lambdaEventSources.SqsEventSource(chatQueue)
    );
    chatQueue.grantSendMessages(apiHandler);
    chatQueue.grantConsumeMessages(sqsConsumeHandler);

    const api = new apigateway.LambdaRestApi(this, "Api", {
      restApiName: id,
      handler: apiHandler,
      proxy: true,
      deployOptions: {
        stageName: deploymentStage,
      },
      defaultMethodOptions: { apiKeyRequired: true },
      defaultCorsPreflightOptions: props.corsOptions,
    });

    const apiKey = api.addApiKey("ApiKey", {
      description: "Default api key (Auto generated by CDK)",
    });
    const usagePlan = api.addUsagePlan("UsagePlan", {
      ...props.usagePlan,
    });
    usagePlan.addApiKey(apiKey);
    usagePlan.addApiStage({ stage: api.deploymentStage });

    const association = new wafv2.CfnWebACLAssociation(
      this,
      "WebAclAssociation",
      {
        resourceArn: `arn:aws:apigateway:${this.region}::/restapis/${api.restApiId}/stages/${api.deploymentStage.stageName}`,
        webAclArn: props.webAclArn,
      }
    );
    association.addDependency(api.node.defaultChild as cdk.CfnResource);

    this.chatQueue = chatQueue;

    new CfnOutput(this, "ApiId", {
      value: api.restApiId,
    });
    new CfnOutput(this, "ApiName", {
      value: api.restApiName,
    });
    new CfnOutput(this, "ApiUsagePlanId", {
      value: usagePlan.usagePlanId,
    });
    new CfnOutput(this, "AllowedOrigins", {
      value: props.corsOptions?.allowOrigins?.join(",") ?? "*",
    });
    new CfnOutput(this, "DeploymentStage", {
      value: deploymentStage,
    });
  }
}
