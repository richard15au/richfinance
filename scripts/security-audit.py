#!/usr/bin/env python3
"""Prowler-style security posture audit for the local Floci + Floci-AZ lab.

Every rule is a small function that takes an injected AWS/Azure client, so the
checks are unit-testable without Docker (backend/tests/test_security_audit.py):

- IAM roles with wildcard actions or resources
- S3 buckets without a public access block or with a ``Principal: "*"`` policy
- the uploads bucket without versioning
- the CSV import queue without a dead-letter redrive policy
- the Secrets Manager secret inventory
- the Azure reports container open to anonymous blob access

The CLI prints an aligned ``[PASS] | Cloud | Check | Details`` table (or JSON
with ``--json``) and exits 1 when a check FAILs.

Settings come from the environment, defaulting to the local-only values used by
scripts/bootstrap-local-cloud.py.
"""

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import unquote

import boto3
from azure.core.exceptions import AzureError
from azure.storage.blob import BlobServiceClient
from botocore.exceptions import BotoCoreError, ClientError

AWS_ENDPOINT_URL = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566")
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "lokal")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "lokal")
S3_UPLOAD_BUCKET = os.getenv("S3_UPLOAD_BUCKET", "richfinance-uploads")
SQS_IMPORT_QUEUE_NAME = os.getenv("SQS_IMPORT_QUEUE_NAME", "csv-import-queue")
SECRET_NAME = "richfinance/app-secrets"
AZURE_STORAGE_CONNECTION_STRING = os.getenv(
    "AZURE_STORAGE_CONNECTION_STRING",
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://localhost:4577/devstoreaccount1",
)
AZURE_REPORTS_CONTAINER = os.getenv("AZURE_REPORTS_CONTAINER", "richfinance-reports")

PASS, FAIL, WARN = "PASS", "FAIL", "WARN"
PUBLIC_ACCESS_BLOCK_FLAGS = (
    "BlockPublicAcls",
    "BlockPublicPolicy",
    "IgnorePublicAcls",
    "RestrictPublicBuckets",
)
AZURE_PUBLIC_ACCESS_LEVELS = ("blob", "container")


@dataclass(frozen=True)
class Finding:
    cloud: str
    check: str
    status: str
    details: str


# --- IAM ---------------------------------------------------------------------


def check_iam_wildcards(iam) -> Finding:
    """FAIL when any role grants wildcard actions or wildcard resources."""
    check = "iam-wildcard-policies"
    roles: list[str] = []
    offenders: list[str] = []
    try:
        for role in iam.list_roles().get("Roles", []):
            role_name = role["RoleName"]
            roles.append(role_name)
            if any(_grants_wildcard(document) for document in _role_policies(iam, role_name)):
                offenders.append(role_name)
    except (BotoCoreError, ClientError, OSError) as exc:
        return Finding("aws", check, WARN, f"could not read IAM policies ({exc})")

    if offenders:
        return Finding(
            "aws",
            check,
            FAIL,
            f"wildcard action/resource granted to {', '.join(sorted(offenders))}",
        )
    return Finding("aws", check, PASS, f"{len(roles)} role(s) follow least privilege")


def _role_policies(iam, role_name: str) -> list[Any]:
    """Every inline and attached policy document a role carries."""
    documents: list[Any] = [
        iam.get_role_policy(RoleName=role_name, PolicyName=policy_name)["PolicyDocument"]
        for policy_name in iam.list_role_policies(RoleName=role_name).get("PolicyNames", [])
    ]
    for policy in iam.list_attached_role_policies(RoleName=role_name).get("AttachedPolicies", []):
        arn = policy["PolicyArn"]
        version = iam.get_policy(PolicyArn=arn)["Policy"]["DefaultVersionId"]
        documents.append(
            iam.get_policy_version(PolicyArn=arn, VersionId=version)["PolicyVersion"]["Document"]
        )
    return documents


# --- S3 ----------------------------------------------------------------------


def check_s3_public_access(s3) -> Finding:
    """FAIL when a bucket has no public access block or an anonymous policy."""
    check = "s3-public-access"
    buckets: list[str] = []
    problems: list[str] = []
    try:
        buckets = [bucket["Name"] for bucket in s3.list_buckets().get("Buckets", [])]
        for bucket in buckets:
            if not _blocks_public_access(s3, bucket):
                problems.append(f"{bucket}: public access block missing or disabled")
            if _has_public_bucket_policy(s3, bucket):
                problems.append(f'{bucket}: bucket policy allows Principal "*"')
    except (BotoCoreError, ClientError, OSError) as exc:
        return Finding("aws", check, WARN, f"could not read S3 buckets ({exc})")

    if problems:
        return Finding("aws", check, FAIL, "; ".join(problems))
    return Finding("aws", check, PASS, f"{len(buckets)} bucket(s) block public access")


def check_s3_versioning(s3) -> Finding:
    """FAIL when the uploads bucket does not keep object versions."""
    check = "s3-versioning"
    try:
        status = s3.get_bucket_versioning(Bucket=S3_UPLOAD_BUCKET).get("Status")
    except (BotoCoreError, ClientError, OSError) as exc:
        return Finding("aws", check, WARN, f"{S3_UPLOAD_BUCKET}: {exc}")

    if status == "Enabled":
        return Finding("aws", check, PASS, f"{S3_UPLOAD_BUCKET}: versioning enabled")
    return Finding("aws", check, FAIL, f"{S3_UPLOAD_BUCKET}: versioning is {status or 'off'}")


# --- SQS / Secrets Manager ---------------------------------------------------


def check_sqs_dlq(sqs) -> Finding:
    """FAIL when the import queue has no dead-letter redrive policy."""
    check = "sqs-dead-letter-queue"
    try:
        queue_url = sqs.get_queue_url(QueueName=SQS_IMPORT_QUEUE_NAME)["QueueUrl"]
        attributes = sqs.get_queue_attributes(
            QueueUrl=queue_url, AttributeNames=["RedrivePolicy"]
        ).get("Attributes", {})
    except (BotoCoreError, ClientError, OSError) as exc:
        return Finding("aws", check, WARN, f"{SQS_IMPORT_QUEUE_NAME}: {exc}")

    policy = attributes.get("RedrivePolicy")
    if not policy:
        return Finding("aws", check, FAIL, f"{SQS_IMPORT_QUEUE_NAME}: no RedrivePolicy")
    redrive = _as_document(policy)
    return Finding(
        "aws",
        check,
        PASS,
        f"{SQS_IMPORT_QUEUE_NAME}: dead-letters to {redrive.get('deadLetterTargetArn')} "
        f"after {redrive.get('maxReceiveCount')} receives",
    )


def check_secrets_manager(secretsmanager) -> Finding:
    """WARN (not FAIL) when the expected secret is not there."""
    check = "secrets-manager-inventory"
    try:
        secretsmanager.describe_secret(SecretId=SECRET_NAME)
    except (BotoCoreError, ClientError, OSError) as exc:
        return Finding("aws", check, WARN, f"{SECRET_NAME}: not readable ({exc})")
    return Finding("aws", check, PASS, f"{SECRET_NAME}: present")


# --- Azure Blob --------------------------------------------------------------


def check_azure_blob_public_access(blob_service) -> Finding:
    """FAIL when the reports container allows anonymous blob/container reads."""
    check = "blob-public-access"
    try:
        container = blob_service.get_container_client(AZURE_REPORTS_CONTAINER)
        properties = container.get_container_properties()
    except (AzureError, OSError) as exc:
        return Finding("azure", check, WARN, f"{AZURE_REPORTS_CONTAINER}: {exc}")

    access = getattr(properties, "public_access", None)
    # azure-storage-blob hands back a string or an enum carrying ``.value``.
    level = str(getattr(access, "value", access)).lower() if access else "none"
    if level in AZURE_PUBLIC_ACCESS_LEVELS:
        return Finding(
            "azure",
            check,
            FAIL,
            f"{AZURE_REPORTS_CONTAINER}: anonymous {level} access allowed",
        )
    return Finding("azure", check, PASS, f"{AZURE_REPORTS_CONTAINER}: private (access: {level})")


# --- policy document helpers -------------------------------------------------


def _as_document(value: Any) -> dict:
    """Policy documents arrive as dicts, JSON strings or URL-encoded JSON."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return {}
    for candidate in (value, unquote(value)):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def _statements(document: dict) -> list[dict]:
    statements = document.get("Statement") or []
    if isinstance(statements, dict):
        statements = [statements]
    if not isinstance(statements, list):
        return []
    return [statement for statement in statements if isinstance(statement, dict)]


def _allow_statements(document: dict) -> list[dict]:
    return [
        statement
        for statement in _statements(document)
        if str(statement.get("Effect", "")).lower() == "allow"
    ]


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    return [value] if value else []


def _has_wildcard_action(statement: dict) -> bool:
    return any(
        isinstance(action, str) and (action == "*" or action.endswith(":*"))
        for action in _as_list(statement.get("Action"))
    )


def _has_wildcard_resource(statement: dict) -> bool:
    return "*" in _as_list(statement.get("Resource"))


def _grants_wildcard(document: Any) -> bool:
    return any(
        _has_wildcard_action(statement) or _has_wildcard_resource(statement)
        for statement in _allow_statements(_as_document(document))
    )


def _is_wildcard_principal(principal: Any) -> bool:
    if principal == "*":
        return True
    if isinstance(principal, dict):
        return any(_is_wildcard_principal(value) for value in principal.values())
    if isinstance(principal, list):
        return any(_is_wildcard_principal(value) for value in principal)
    return False


def _blocks_public_access(s3, bucket: str) -> bool:
    try:
        configuration = s3.get_public_access_block(Bucket=bucket).get(
            "PublicAccessBlockConfiguration", {}
        )
    except ClientError:
        return False
    return all(configuration.get(flag) for flag in PUBLIC_ACCESS_BLOCK_FLAGS)


def _has_public_bucket_policy(s3, bucket: str) -> bool:
    try:
        policy = s3.get_bucket_policy(Bucket=bucket).get("Policy")
    except ClientError:
        return False
    return any(
        _is_wildcard_principal(statement.get("Principal"))
        for statement in _allow_statements(_as_document(policy))
    )


# --- runner ------------------------------------------------------------------


def run_checks(clients: dict[str, Any]) -> list[Finding]:
    """Run every check against the injected clients."""
    return [
        check_iam_wildcards(clients["iam"]),
        check_s3_public_access(clients["s3"]),
        check_s3_versioning(clients["s3"]),
        check_sqs_dlq(clients["sqs"]),
        check_secrets_manager(clients["secretsmanager"]),
        check_azure_blob_public_access(clients["blob_service"]),
    ]


def build_clients() -> dict[str, Any]:
    """The boto3 / Azure clients the checks are injected with."""
    clients: dict[str, Any] = {
        service: boto3.client(
            service,
            endpoint_url=AWS_ENDPOINT_URL,
            region_name=AWS_REGION,
            aws_access_key_id=AWS_ACCESS_KEY_ID,
            aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
        )
        for service in ("s3", "sqs", "iam", "secretsmanager")
    }
    clients["blob_service"] = BlobServiceClient.from_connection_string(
        AZURE_STORAGE_CONNECTION_STRING
    )
    return clients


def format_table(findings: list[Finding]) -> str:
    """Aligned ``[STATUS] | Cloud | Check | Details`` rows."""
    rows = [("STATUS", "CLOUD", "CHECK", "DETAILS")]
    rows += [
        (f"[{finding.status}]", finding.cloud, finding.check, finding.details)
        for finding in findings
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(4)]
    return "\n".join(
        " | ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
        for row in rows
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit the local Floci (AWS) and Floci-AZ (Azure Blob) lab.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--fail-on-findings",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="exit 1 when any check FAILs (default: on)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    findings = run_checks(build_clients())
    counts = {name: sum(finding.status == name for finding in findings) for name in (PASS, FAIL, WARN)}
    if args.json:
        print(json.dumps({"counts": counts, "findings": [asdict(f) for f in findings]}, indent=2))
    else:
        print(format_table(findings))
        print(f"\n{counts[PASS]} PASS, {counts[FAIL]} FAIL, {counts[WARN]} WARN")
    return 1 if args.fail_on_findings and counts[FAIL] else 0


if __name__ == "__main__":
    sys.exit(main())
