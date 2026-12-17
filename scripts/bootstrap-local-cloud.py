#!/usr/bin/env python3
"""Create the local cloud resources the app expects on floci / floci-az.

Idempotent: run it as often as you like. Values come from the environment and
default to the local-only settings in backend/env.example.txt.

Provisions the S3 bucket, the SQS import queue and the Azure reports container,
then the AWS plumbing around them: the least-privilege IAM role, the S3 -> SQS
notification for CSV uploads, the monthly audit Lambda (zipped from
lambdas/monthly_audit/handler.py) and the EventBridge rule that schedules it.
On top of that come the production guardrails: the SQS dead-letter queue and the
import queue's redrive policy, S3 versioning, the S3 public access block, the
Secrets Manager secret, the SNS security-alerts topic and the CloudWatch log
group of the audit lambda.

``--mode vulnerable`` additionally creates the intentionally misconfigured lab
resources (wildcard IAM role, public-read exports bucket); ``--mode hardened``
(default) removes them and switches every guardrail on.

Steps that floci cannot serve are logged as a warning and skipped, so the
bootstrap never fails half-way.
"""

import argparse
import io
import json
import os
import zipfile
from collections.abc import Callable
from pathlib import Path

import boto3
from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobServiceClient
from botocore.exceptions import BotoCoreError, ClientError

AWS_ENDPOINT_URL = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566")
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "lokal")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "lokal")
S3_UPLOAD_BUCKET = os.getenv("S3_UPLOAD_BUCKET", "richfinance-uploads")
SQS_IMPORT_QUEUE_NAME = os.getenv("SQS_IMPORT_QUEUE_NAME", "csv-import-queue")
SQS_DLQ_NAME = os.getenv("SQS_DLQ_NAME", "csv-import-dlq")
SQS_MAX_RECEIVE_COUNT = 3
AZURE_STORAGE_CONNECTION_STRING = os.getenv(
    "AZURE_STORAGE_CONNECTION_STRING",
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://localhost:4577/devstoreaccount1",
)
AZURE_REPORTS_CONTAINER = os.getenv("AZURE_REPORTS_CONTAINER", "richfinance-reports")
IAM_ROLE_NAME = "richfinance-lambda-role"
IAM_POLICY_NAME = "richfinance-least-privilege-policy"
LAMBDA_FUNCTION_NAME = "richfinance-monthly-audit"
EVENT_RULE_NAME = "richfinance-daily-audit"
LAMBDA_SOURCE = Path(__file__).resolve().parents[1] / "lambdas" / "monthly_audit" / "handler.py"
RICHFINANCE_API_URL = os.getenv("RICHFINANCE_API_URL", "http://host.docker.internal:8000")
SECRET_NAME = "richfinance/app-secrets"
SECRET_VALUE = {"db_user": "postgres", "mode": "synthetic-local"}
SNS_TOPIC_NAME = "richfinance-security-alerts"
LOG_GROUP_NAME = "/aws/lambda/richfinance-monthly-audit"
LOG_RETENTION_DAYS = 14
VULNERABLE_ROLE_NAME = "richfinance-dev-overprivileged"
VULNERABLE_POLICY_NAME = "richfinance-dev-overprivileged-policy"
VULNERABLE_BUCKET = "richfinance-public-exports"
VULNERABLE_OBJECT_KEY = "sample-export.csv"
VULNERABLE_OBJECT_BODY = b"date,description,amount\n2024-01-02,SYNTHETIC EXPORT SAMPLE,0.00\n"

ASSUME_ROLE_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Action": "sts:AssumeRole",
            "Principal": {"Service": "lambda.amazonaws.com"},
        }
    ],
}

# The whole point of the vulnerable lab: every action on every resource.
WILDCARD_POLICY = {
    "Version": "2012-10-17",
    "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}],
}

IMPORT_NOTIFICATION_FILTER = {
    "Key": {
        "FilterRules": [
            {"Name": "prefix", "Value": "imports/"},
            {"Name": "suffix", "Value": ".csv"},
        ]
    }
}


def ensure_bucket(s3) -> None:
    try:
        s3.head_bucket(Bucket=S3_UPLOAD_BUCKET)
    except ClientError:
        s3.create_bucket(Bucket=S3_UPLOAD_BUCKET)
        print(f"S3 bucket {S3_UPLOAD_BUCKET}: created")
    else:
        print(f"S3 bucket {S3_UPLOAD_BUCKET}: already existed")


def ensure_queue(sqs) -> None:
    try:
        sqs.get_queue_url(QueueName=SQS_IMPORT_QUEUE_NAME)
    except ClientError:
        sqs.create_queue(QueueName=SQS_IMPORT_QUEUE_NAME)
        print(f"SQS queue {SQS_IMPORT_QUEUE_NAME}: created")
    else:
        print(f"SQS queue {SQS_IMPORT_QUEUE_NAME}: already existed")


def ensure_container(service: BlobServiceClient) -> None:
    container = service.get_container_client(AZURE_REPORTS_CONTAINER)
    try:
        container.get_container_properties()
    except ResourceNotFoundError:
        container.create_container()
        print(f"Azure container {AZURE_REPORTS_CONTAINER}: created")
    else:
        print(f"Azure container {AZURE_REPORTS_CONTAINER}: already existed")


def ensure_iam_role(iam) -> None:
    """The role the Lambda runs as, with its least-privilege inline policy."""
    try:
        iam.get_role(RoleName=IAM_ROLE_NAME)
        print(f"IAM role {IAM_ROLE_NAME}: already existed")
    except ClientError:
        iam.create_role(
            RoleName=IAM_ROLE_NAME, AssumeRolePolicyDocument=json.dumps(ASSUME_ROLE_POLICY)
        )
        print(f"IAM role {IAM_ROLE_NAME}: created")

    queue_arn = sqs_queue_arn()
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:PutObject"],
                "Resource": f"arn:aws:s3:::{S3_UPLOAD_BUCKET}/*",
            },
            {
                "Effect": "Allow",
                "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"],
                "Resource": queue_arn,
            },
        ],
    }
    # put_role_policy overwrites, so re-running keeps the same policy in place.
    iam.put_role_policy(
        RoleName=IAM_ROLE_NAME,
        PolicyName=IAM_POLICY_NAME,
        PolicyDocument=json.dumps(policy),
    )
    print(f"IAM policy {IAM_POLICY_NAME}: attached to {IAM_ROLE_NAME}")


def ensure_bucket_notification(s3) -> None:
    """Send ``s3:ObjectCreated:*`` for ``imports/*.csv`` to the import queue."""
    queue_arn = sqs_queue_arn()
    existing = s3.get_bucket_notification_configuration(Bucket=S3_UPLOAD_BUCKET)
    configurations = list(existing.get("QueueConfigurations", []))
    if any(_is_import_notification(configuration, queue_arn) for configuration in configurations):
        print(f"S3 bucket notification on {S3_UPLOAD_BUCKET}: already existed")
        return

    configurations.append(
        {
            "QueueArn": queue_arn,
            "Events": ["s3:ObjectCreated:*"],
            "Filter": IMPORT_NOTIFICATION_FILTER,
        }
    )
    s3.put_bucket_notification_configuration(
        Bucket=S3_UPLOAD_BUCKET, NotificationConfiguration={"QueueConfigurations": configurations}
    )
    print(f"S3 bucket notification on {S3_UPLOAD_BUCKET}: created")


def ensure_lambda(lambda_client) -> None:
    try:
        lambda_client.get_function(FunctionName=LAMBDA_FUNCTION_NAME)
        print(f"Lambda function {LAMBDA_FUNCTION_NAME}: already existed")
    except ClientError:
        role_arn = aws_client("iam").get_role(RoleName=IAM_ROLE_NAME)["Role"]["Arn"]
        lambda_client.create_function(
            FunctionName=LAMBDA_FUNCTION_NAME,
            Runtime="python3.11",
            Role=role_arn,
            Handler="handler.lambda_handler",
            Code={"ZipFile": lambda_zip()},
            Environment={"Variables": {"RICHFINANCE_API_URL": RICHFINANCE_API_URL}},
            Timeout=60,
        )
        print(f"Lambda function {LAMBDA_FUNCTION_NAME}: created")


def ensure_event_rule(events) -> None:
    try:
        events.describe_rule(Name=EVENT_RULE_NAME)
        print(f"EventBridge rule {EVENT_RULE_NAME}: already existed")
    except ClientError:
        events.put_rule(
            Name=EVENT_RULE_NAME,
            ScheduleExpression="rate(1 day)",
            Description="Daily anomaly scan and monthly report archive",
        )
        print(f"EventBridge rule {EVENT_RULE_NAME}: created")

    function = aws_client("lambda").get_function(FunctionName=LAMBDA_FUNCTION_NAME)
    # put_targets is keyed by Id, so re-running keeps exactly one target.
    events.put_targets(
        Rule=EVENT_RULE_NAME,
        Targets=[{"Id": LAMBDA_FUNCTION_NAME, "Arn": function["Configuration"]["FunctionArn"]}],
    )
    print(f"EventBridge target {EVENT_RULE_NAME} -> {LAMBDA_FUNCTION_NAME}: applied")


def ensure_dlq(sqs) -> None:
    """Dead-letter queue plus the redrive policy on the import queue."""
    try:
        dlq_url = sqs.get_queue_url(QueueName=SQS_DLQ_NAME)["QueueUrl"]
        print(f"SQS queue {SQS_DLQ_NAME}: already existed")
    except ClientError:
        dlq_url = sqs.create_queue(QueueName=SQS_DLQ_NAME)["QueueUrl"]
        print(f"SQS queue {SQS_DLQ_NAME}: created")

    dlq_attributes = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])
    dlq_arn = dlq_attributes["Attributes"]["QueueArn"]
    queue_url = sqs.get_queue_url(QueueName=SQS_IMPORT_QUEUE_NAME)["QueueUrl"]
    redrive = {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": SQS_MAX_RECEIVE_COUNT}
    # set_queue_attributes overwrites the attribute, so re-running is a no-op.
    sqs.set_queue_attributes(
        QueueUrl=queue_url, Attributes={"RedrivePolicy": json.dumps(redrive)}
    )
    print(
        f"SQS queue {SQS_IMPORT_QUEUE_NAME}: redrive policy -> {SQS_DLQ_NAME} "
        f"after {SQS_MAX_RECEIVE_COUNT} receives"
    )


def ensure_bucket_versioning(s3) -> None:
    s3.put_bucket_versioning(Bucket=S3_UPLOAD_BUCKET, VersioningConfiguration={"Status": "Enabled"})
    print(f"S3 versioning on {S3_UPLOAD_BUCKET}: Enabled")


def ensure_public_access_block(s3, hardened: bool) -> None:
    """All four guardrails on in hardened mode, all four off in the vulnerable lab."""
    s3.put_public_access_block(
        Bucket=S3_UPLOAD_BUCKET,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": hardened,
            "BlockPublicPolicy": hardened,
            "IgnorePublicAcls": hardened,
            "RestrictPublicBuckets": hardened,
        },
    )
    state = "enabled" if hardened else "disabled (vulnerable lab)"
    print(f"S3 public access block on {S3_UPLOAD_BUCKET}: {state}")


def ensure_secret(secretsmanager) -> None:
    try:
        secretsmanager.describe_secret(SecretId=SECRET_NAME)
        print(f"Secrets Manager secret {SECRET_NAME}: already existed")
    except ClientError:
        secretsmanager.create_secret(
            Name=SECRET_NAME,
            Description="Synthetic local-only values for the lab",
            SecretString=json.dumps(SECRET_VALUE),
        )
        print(f"Secrets Manager secret {SECRET_NAME}: created")


def ensure_sns_topic(sns) -> None:
    topics = sns.list_topics().get("Topics", [])
    if any(topic.get("TopicArn", "").endswith(f":{SNS_TOPIC_NAME}") for topic in topics):
        print(f"SNS topic {SNS_TOPIC_NAME}: already existed")
    else:
        sns.create_topic(Name=SNS_TOPIC_NAME)
        print(f"SNS topic {SNS_TOPIC_NAME}: created")


def ensure_log_group(logs) -> None:
    groups = logs.describe_log_groups(logGroupNamePrefix=LOG_GROUP_NAME).get("logGroups", [])
    if any(group.get("logGroupName") == LOG_GROUP_NAME for group in groups):
        print(f"CloudWatch log group {LOG_GROUP_NAME}: already existed")
    else:
        logs.create_log_group(logGroupName=LOG_GROUP_NAME)
        print(f"CloudWatch log group {LOG_GROUP_NAME}: created")
    logs.put_retention_policy(logGroupName=LOG_GROUP_NAME, retentionInDays=LOG_RETENTION_DAYS)
    print(f"CloudWatch log group {LOG_GROUP_NAME}: retention {LOG_RETENTION_DAYS} days")


def ensure_overprivileged_role(iam) -> None:
    """Vulnerable lab: a role whose policy allows every action on every resource."""
    try:
        iam.get_role(RoleName=VULNERABLE_ROLE_NAME)
        print(f"IAM role {VULNERABLE_ROLE_NAME}: already existed")
    except ClientError:
        iam.create_role(
            RoleName=VULNERABLE_ROLE_NAME,
            AssumeRolePolicyDocument=json.dumps(ASSUME_ROLE_POLICY),
        )
        print(f"IAM role {VULNERABLE_ROLE_NAME}: created")
    iam.put_role_policy(
        RoleName=VULNERABLE_ROLE_NAME,
        PolicyName=VULNERABLE_POLICY_NAME,
        PolicyDocument=json.dumps(WILDCARD_POLICY),
    )
    print(f'IAM policy {VULNERABLE_POLICY_NAME}: attached with Action "*" Resource "*"')


def ensure_public_exports_bucket(s3) -> None:
    """Vulnerable lab: a world-readable bucket holding a synthetic export."""
    try:
        s3.head_bucket(Bucket=VULNERABLE_BUCKET)
        print(f"S3 bucket {VULNERABLE_BUCKET}: already existed")
    except ClientError:
        s3.create_bucket(Bucket=VULNERABLE_BUCKET)
        print(f"S3 bucket {VULNERABLE_BUCKET}: created")

    s3.put_bucket_policy(
        Bucket=VULNERABLE_BUCKET,
        Policy=json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": "*",
                        "Action": "s3:GetObject",
                        "Resource": f"arn:aws:s3:::{VULNERABLE_BUCKET}/*",
                    }
                ],
            }
        ),
    )
    print(f"S3 bucket policy on {VULNERABLE_BUCKET}: anonymous s3:GetObject allowed")

    try:
        s3.head_object(Bucket=VULNERABLE_BUCKET, Key=VULNERABLE_OBJECT_KEY)
        print(f"S3 object s3://{VULNERABLE_BUCKET}/{VULNERABLE_OBJECT_KEY}: already existed")
    except ClientError:
        s3.put_object(
            Bucket=VULNERABLE_BUCKET, Key=VULNERABLE_OBJECT_KEY, Body=VULNERABLE_OBJECT_BODY
        )
        print(f"S3 object s3://{VULNERABLE_BUCKET}/{VULNERABLE_OBJECT_KEY}: created")


def remove_overprivileged_role(iam) -> None:
    """Hardened mode: take the vulnerable lab role away again."""
    try:
        iam.get_role(RoleName=VULNERABLE_ROLE_NAME)
    except ClientError:
        print(f"IAM role {VULNERABLE_ROLE_NAME}: absent")
        return

    policies = iam.list_role_policies(RoleName=VULNERABLE_ROLE_NAME).get("PolicyNames", [])
    for policy_name in policies:
        iam.delete_role_policy(RoleName=VULNERABLE_ROLE_NAME, PolicyName=policy_name)
    attached = iam.list_attached_role_policies(RoleName=VULNERABLE_ROLE_NAME).get(
        "AttachedPolicies", []
    )
    for policy in attached:
        iam.detach_role_policy(RoleName=VULNERABLE_ROLE_NAME, PolicyArn=policy["PolicyArn"])
    iam.delete_role(RoleName=VULNERABLE_ROLE_NAME)
    print(f"IAM role {VULNERABLE_ROLE_NAME}: removed")


def remove_public_exports_bucket(s3) -> None:
    """Hardened mode: empty and delete the vulnerable lab bucket."""
    try:
        s3.head_bucket(Bucket=VULNERABLE_BUCKET)
    except ClientError:
        print(f"S3 bucket {VULNERABLE_BUCKET}: absent")
        return

    objects = s3.list_objects_v2(Bucket=VULNERABLE_BUCKET).get("Contents", [])
    for object_ in objects:
        s3.delete_object(Bucket=VULNERABLE_BUCKET, Key=object_["Key"])
    s3.delete_bucket(Bucket=VULNERABLE_BUCKET)
    print(f"S3 bucket {VULNERABLE_BUCKET}: removed")


def _is_import_notification(configuration: dict, queue_arn: str) -> bool:
    rules = configuration.get("Filter", {}).get("Key", {}).get("FilterRules", [])
    prefix = next((rule.get("Value") for rule in rules if rule.get("Name") == "prefix"), None)
    return configuration.get("QueueArn") == queue_arn and prefix == "imports/"


def lambda_zip() -> bytes:
    """The handler packaged in memory, the shape ``create_function`` expects."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(LAMBDA_SOURCE, arcname="handler.py")
    return buffer.getvalue()


def sqs_queue_arn() -> str:
    sqs = aws_client("sqs")
    queue_url = sqs.get_queue_url(QueueName=SQS_IMPORT_QUEUE_NAME)["QueueUrl"]
    return sqs.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["QueueArn"])["Attributes"][
        "QueueArn"
    ]


def ensure(resource: str, service: str, setup: Callable[[object], None]) -> None:
    """Run one setup step; a floci call that is not served becomes a warning."""
    try:
        setup(aws_client(service))
    except (BotoCoreError, ClientError, OSError) as exc:
        print(f"{resource}: skipped, floci {service} call failed ({exc})")


def aws_client(service_name: str):
    return boto3.client(
        service_name,
        endpoint_url=AWS_ENDPOINT_URL,
        region_name=AWS_REGION,
        aws_access_key_id=AWS_ACCESS_KEY_ID,
        aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Provision the local Floci / Floci-AZ lab resources (idempotent).",
    )
    parser.add_argument(
        "--mode",
        choices=("hardened", "vulnerable"),
        default="hardened",
        help=(
            "hardened keeps every guardrail on and removes the lab resources; "
            "vulnerable adds the intentionally misconfigured lab resources "
            "(default: hardened)"
        ),
    )
    return parser.parse_args()


def main() -> None:
    mode = parse_args().mode
    print(f"lab mode: {mode}")

    ensure_bucket(aws_client("s3"))
    ensure_queue(aws_client("sqs"))

    service = BlobServiceClient.from_connection_string(AZURE_STORAGE_CONNECTION_STRING)
    ensure_container(service)

    ensure(f"IAM role {IAM_ROLE_NAME}", "iam", ensure_iam_role)
    ensure(f"S3 notification on {S3_UPLOAD_BUCKET}", "s3", ensure_bucket_notification)
    ensure(f"Lambda function {LAMBDA_FUNCTION_NAME}", "lambda", ensure_lambda)
    ensure(f"EventBridge rule {EVENT_RULE_NAME}", "events", ensure_event_rule)

    ensure(f"SQS dead-letter queue {SQS_DLQ_NAME}", "sqs", ensure_dlq)
    ensure(f"S3 versioning on {S3_UPLOAD_BUCKET}", "s3", ensure_bucket_versioning)
    ensure(
        f"S3 public access block on {S3_UPLOAD_BUCKET}",
        "s3",
        lambda s3: ensure_public_access_block(s3, hardened=mode == "hardened"),
    )
    ensure(f"Secrets Manager secret {SECRET_NAME}", "secretsmanager", ensure_secret)
    ensure(f"SNS topic {SNS_TOPIC_NAME}", "sns", ensure_sns_topic)
    ensure(f"CloudWatch log group {LOG_GROUP_NAME}", "logs", ensure_log_group)

    if mode == "vulnerable":
        ensure(f"IAM role {VULNERABLE_ROLE_NAME}", "iam", ensure_overprivileged_role)
        ensure(f"S3 bucket {VULNERABLE_BUCKET}", "s3", ensure_public_exports_bucket)
    else:
        ensure(f"IAM role {VULNERABLE_ROLE_NAME} cleanup", "iam", remove_overprivileged_role)
        ensure(f"S3 bucket {VULNERABLE_BUCKET} cleanup", "s3", remove_public_exports_bucket)


if __name__ == "__main__":
    main()
