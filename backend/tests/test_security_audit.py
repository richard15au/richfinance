"""scripts/security-audit.py passes on a hardened lab and fails on a vulnerable one.

Every rule is exercised with a fake client, so no Floci container is needed.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

from azure.core.exceptions import ResourceNotFoundError
from botocore.exceptions import ClientError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "security-audit.py"


def _load_audit():
    spec = importlib.util.spec_from_file_location("security_audit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


audit = _load_audit()

LEAST_PRIVILEGE_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Action": ["s3:GetObject", "s3:PutObject"],
            "Resource": "arn:aws:s3:::richfinance-uploads/*",
        },
        {
            "Effect": "Allow",
            "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage"],
            "Resource": "arn:aws:sqs:us-east-1:000000000000:csv-import-queue",
        },
    ],
}
WILDCARD_POLICY = {
    "Version": "2012-10-17",
    "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}],
}
PUBLIC_BUCKET_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": "*",
            "Action": "s3:GetObject",
            "Resource": "arn:aws:s3:::richfinance-public-exports/*",
        }
    ],
}
SCOPED_BUCKET_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": {"Service": "s3.amazonaws.com"},
            "Action": "sqs:SendMessage",
            "Resource": "arn:aws:sqs:us-east-1:000000000000:csv-import-queue",
        }
    ],
}
BLOCK_ALL = {
    "BlockPublicAcls": True,
    "BlockPublicPolicy": True,
    "IgnorePublicAcls": True,
    "RestrictPublicBuckets": True,
}
REDRIVE_POLICY = json.dumps(
    {
        "deadLetterTargetArn": "arn:aws:sqs:us-east-1:000000000000:csv-import-dlq",
        "maxReceiveCount": 3,
    }
)
MISSING = object()

# The resource names the checks look for, taken from the module so an environment
# override cannot break the fixtures.
BUCKET = audit.S3_UPLOAD_BUCKET
QUEUE = audit.SQS_IMPORT_QUEUE_NAME
CONTAINER = audit.AZURE_REPORTS_CONTAINER
SECRET = audit.SECRET_NAME
PUBLIC_EXPORTS = "richfinance-public-exports"


def client_error(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


class FakeIam:
    """roles: {role_name: {"inline": {policy_name: document}, "attached": {arn: document}}}"""

    def __init__(self, roles: dict | None = None) -> None:
        self.roles = roles or {}
        self.documents = {
            arn: document
            for role in self.roles.values()
            for arn, document in role.get("attached", {}).items()
        }

    def list_roles(self):
        return {"Roles": [{"RoleName": name} for name in self.roles]}

    def list_role_policies(self, RoleName):  # noqa: N803 (boto3 naming)
        return {"PolicyNames": list(self.roles[RoleName].get("inline", {}))}

    def get_role_policy(self, RoleName, PolicyName):  # noqa: N803 (boto3 naming)
        return {"PolicyDocument": self.roles[RoleName]["inline"][PolicyName]}

    def list_attached_role_policies(self, RoleName):  # noqa: N803 (boto3 naming)
        return {
            "AttachedPolicies": [
                {"PolicyArn": arn} for arn in self.roles[RoleName].get("attached", {})
            ]
        }

    def get_policy(self, PolicyArn):  # noqa: N803 (boto3 naming)
        return {"Policy": {"DefaultVersionId": "v1"}}

    def get_policy_version(self, PolicyArn, VersionId):  # noqa: N803 (boto3 naming)
        return {"PolicyVersion": {"Document": self.documents[PolicyArn]}}


class FakeS3:
    """buckets: {name: {public_access_block, policy, versioning}} — any of them may be None."""

    def __init__(self, buckets: dict) -> None:
        self.buckets = buckets

    def list_buckets(self):
        return {"Buckets": [{"Name": name} for name in self.buckets]}

    def get_public_access_block(self, Bucket):  # noqa: N803 (boto3 naming)
        configuration = self.buckets[Bucket].get("public_access_block")
        if configuration is None:
            raise client_error("NoSuchPublicAccessBlockConfiguration", "GetPublicAccessBlock")
        return {"PublicAccessBlockConfiguration": configuration}

    def get_bucket_policy(self, Bucket):  # noqa: N803 (boto3 naming)
        policy = self.buckets[Bucket].get("policy")
        if policy is None:
            raise client_error("NoSuchBucketPolicy", "GetBucketPolicy")
        return {"Policy": json.dumps(policy)}

    def get_bucket_versioning(self, Bucket):  # noqa: N803 (boto3 naming)
        status = self.buckets[Bucket].get("versioning")
        return {"Status": status} if status else {}


class FakeSqs:
    def __init__(self, redrive_policy: str | None) -> None:
        self.redrive_policy = redrive_policy

    def get_queue_url(self, QueueName):  # noqa: N803 (boto3 naming)
        if QueueName != QUEUE:
            raise client_error("AWS.SimpleQueueService.NonExistentQueue", "GetQueueUrl")
        return {"QueueUrl": f"http://localhost:4566/000000000000/{QueueName}"}

    def get_queue_attributes(self, QueueUrl, AttributeNames):  # noqa: N803 (boto3 naming)
        attributes = {"RedrivePolicy": self.redrive_policy} if self.redrive_policy else {}
        return {"Attributes": attributes}


class FakeSecretsManager:
    def __init__(self, names: set[str]) -> None:
        self.names = set(names)

    def describe_secret(self, SecretId):  # noqa: N803 (boto3 naming)
        if SecretId not in self.names:
            raise client_error("ResourceNotFoundException", "DescribeSecret")
        return {"Name": SecretId}


class FakeContainer:
    def __init__(self, public_access) -> None:
        self.public_access = public_access

    def get_container_properties(self):
        if self.public_access is MISSING:
            raise ResourceNotFoundError("container not found")
        return SimpleNamespace(public_access=self.public_access)


class FakeBlobService:
    """public_access: None (private), "blob", "container" or MISSING (no container)."""

    def __init__(self, public_access) -> None:
        self.public_access = public_access

    def get_container_client(self, name):
        assert name == "richfinance-reports"
        return FakeContainer(self.public_access)


def hardened_clients() -> dict:
    return {
        "iam": FakeIam(
            {
                "richfinance-lambda-role": {
                    "inline": {"richfinance-least-privilege-policy": LEAST_PRIVILEGE_POLICY}
                }
            }
        ),
        "s3": FakeS3(
            {
                "richfinance-uploads": {
                    "public_access_block": BLOCK_ALL,
                    "policy": SCOPED_BUCKET_POLICY,
                    "versioning": "Enabled",
                }
            }
        ),
        "sqs": FakeSqs(REDRIVE_POLICY),
        "secretsmanager": FakeSecretsManager({"richfinance/app-secrets"}),
        "blob_service": FakeBlobService(None),
    }


def vulnerable_clients() -> dict:
    return {
        "iam": FakeIam(
            {"richfinance-dev-overprivileged": {"inline": {"wildcard-admin": WILDCARD_POLICY}}}
        ),
        "s3": FakeS3(
            {
                "richfinance-uploads": {
                    "public_access_block": dict(BLOCK_ALL, BlockPublicPolicy=False),
                    "policy": None,
                    "versioning": None,
                },
                "richfinance-public-exports": {
                    "public_access_block": None,
                    "policy": PUBLIC_BUCKET_POLICY,
                    "versioning": None,
                },
            }
        ),
        "sqs": FakeSqs(None),
        "secretsmanager": FakeSecretsManager(set()),
        "blob_service": FakeBlobService("blob"),
    }


def by_check(findings: list) -> dict:
    return {finding.check: finding for finding in findings}


# --- IAM wildcards -----------------------------------------------------------


def test_iam_wildcards_pass_for_the_least_privilege_role():
    finding = audit.check_iam_wildcards(hardened_clients()["iam"])

    assert finding.status == audit.PASS
    assert "1 role(s)" in finding.details


def test_iam_wildcards_pass_without_any_role():
    finding = audit.check_iam_wildcards(FakeIam())

    assert finding.status == audit.PASS
    assert "0 role(s)" in finding.details


def test_iam_wildcards_fail_on_an_inline_wildcard_policy():
    iam = FakeIam({"richfinance-dev-overprivileged": {"inline": {"wildcard": WILDCARD_POLICY}}})

    finding = audit.check_iam_wildcards(iam)

    assert finding.status == audit.FAIL
    assert "richfinance-dev-overprivileged" in finding.details


def test_iam_wildcards_fail_on_an_attached_managed_wildcard_policy():
    attached = {"arn:aws:iam::000000000000:policy/wildcard-admin": WILDCARD_POLICY}
    iam = FakeIam({"richfinance-dev-overprivileged": {"attached": attached}})

    finding = audit.check_iam_wildcards(iam)

    assert finding.status == audit.FAIL
    assert "richfinance-dev-overprivileged" in finding.details


def test_iam_wildcards_read_url_encoded_policy_documents():
    """IAM returns policy documents URL-encoded in real AWS responses."""
    encoded = quote(json.dumps(WILDCARD_POLICY))
    iam = FakeIam({"richfinance-dev-overprivileged": {"inline": {"wildcard": encoded}}})

    assert audit.check_iam_wildcards(iam).status == audit.FAIL


def test_iam_wildcards_fail_on_a_service_wildcard_action():
    iam = FakeIam(
        {
            "richfinance-dev-overprivileged": {
                "inline": {
                    "s3-admin": {
                        "Statement": [
                            {
                                "Effect": "Allow",
                                "Action": "s3:*",
                                "Resource": "arn:aws:s3:::richfinance-uploads/*",
                            }
                        ]
                    }
                }
            }
        }
    )

    assert audit.check_iam_wildcards(iam).status == audit.FAIL


def test_iam_wildcards_ignore_deny_statements():
    iam = FakeIam(
        {
            "richfinance-lambda-role": {
                "inline": {
                    "deny-everything": {
                        "Statement": [
                            {"Effect": "Deny", "Action": "*", "Resource": "*"},
                        ]
                    }
                }
            }
        }
    )

    assert audit.check_iam_wildcards(iam).status == audit.PASS


# --- S3 ----------------------------------------------------------------------


def test_s3_public_access_passes_when_every_bucket_blocks_public_access():
    finding = audit.check_s3_public_access(hardened_clients()["s3"])

    assert finding.status == audit.PASS
    assert "1 bucket(s)" in finding.details


def test_s3_public_access_fails_without_a_public_access_block():
    s3 = FakeS3({"richfinance-public-exports": {"policy": PUBLIC_BUCKET_POLICY}})

    finding = audit.check_s3_public_access(s3)

    assert finding.status == audit.FAIL
    assert "richfinance-public-exports" in finding.details
    assert "public access block missing or disabled" in finding.details


def test_s3_public_access_fails_when_a_block_flag_is_off():
    block = dict(BLOCK_ALL, RestrictPublicBuckets=False)
    s3 = FakeS3({"richfinance-uploads": {"public_access_block": block}})

    finding = audit.check_s3_public_access(s3)

    assert finding.status == audit.FAIL
    assert "richfinance-uploads: public access block missing or disabled" in finding.details


def test_s3_public_access_fails_on_a_wildcard_bucket_policy():
    s3 = FakeS3(
        {"richfinance-uploads": {"public_access_block": BLOCK_ALL, "policy": PUBLIC_BUCKET_POLICY}}
    )

    finding = audit.check_s3_public_access(s3)

    assert finding.status == audit.FAIL
    assert 'richfinance-uploads: bucket policy allows Principal "*"' in finding.details


def test_s3_public_access_accepts_a_scoped_bucket_policy():
    s3 = FakeS3(
        {"richfinance-uploads": {"public_access_block": BLOCK_ALL, "policy": SCOPED_BUCKET_POLICY}}
    )

    assert audit.check_s3_public_access(s3).status == audit.PASS


def test_s3_versioning_passes_when_enabled():
    finding = audit.check_s3_versioning(hardened_clients()["s3"])

    assert finding.status == audit.PASS
    assert "richfinance-uploads" in finding.details


def test_s3_versioning_fails_when_disabled():
    s3 = FakeS3({"richfinance-uploads": {"versioning": None, "public_access_block": BLOCK_ALL}})

    assert audit.check_s3_versioning(s3).status == audit.FAIL


def test_s3_versioning_fails_when_suspended():
    s3 = FakeS3({"richfinance-uploads": {"versioning": "Suspended"}})

    finding = audit.check_s3_versioning(s3)

    assert finding.status == audit.FAIL
    assert "Suspended" in finding.details


# --- SQS ---------------------------------------------------------------------


def test_sqs_dlq_passes_with_a_redrive_policy():
    finding = audit.check_sqs_dlq(FakeSqs(REDRIVE_POLICY))

    assert finding.status == audit.PASS
    assert "csv-import-dlq" in finding.details
    assert "3 receives" in finding.details


def test_sqs_dlq_fails_without_a_redrive_policy():
    finding = audit.check_sqs_dlq(FakeSqs(None))

    assert finding.status == audit.FAIL
    assert "no RedrivePolicy" in finding.details


def test_sqs_dlq_warns_when_the_queue_is_missing():
    class MissingQueue(FakeSqs):
        def get_queue_url(self, QueueName):  # noqa: N803 (boto3 naming)
            raise client_error("AWS.SimpleQueueService.NonExistentQueue", "GetQueueUrl")

    assert audit.check_sqs_dlq(MissingQueue(None)).status == audit.WARN


# --- Secrets Manager ---------------------------------------------------------


def test_secrets_manager_passes_when_the_secret_exists():
    finding = audit.check_secrets_manager(FakeSecretsManager({"richfinance/app-secrets"}))

    assert finding.status == audit.PASS
    assert "richfinance/app-secrets" in finding.details


def test_secrets_manager_warns_when_the_secret_is_missing():
    finding = audit.check_secrets_manager(FakeSecretsManager(set()))

    assert finding.status == audit.WARN
    assert "richfinance/app-secrets" in finding.details


# --- Azure Blob --------------------------------------------------------------


def test_azure_blob_passes_when_the_container_is_private():
    finding = audit.check_azure_blob_public_access(FakeBlobService(None))

    assert finding.status == audit.PASS
    assert "richfinance-reports" in finding.details


def test_azure_blob_fails_on_anonymous_blob_access():
    finding = audit.check_azure_blob_public_access(FakeBlobService("blob"))

    assert finding.status == audit.FAIL
    assert "anonymous blob access" in finding.details


def test_azure_blob_fails_on_anonymous_container_access():
    finding = audit.check_azure_blob_public_access(FakeBlobService("container"))

    assert finding.status == audit.FAIL
    assert "anonymous container access" in finding.details


def test_azure_blob_fails_when_public_access_arrives_as_an_enum():
    finding = audit.check_azure_blob_public_access(FakeBlobService(SimpleNamespace(value="Blob")))

    assert finding.status == audit.FAIL


def test_azure_blob_warns_when_the_container_is_missing():
    assert audit.check_azure_blob_public_access(FakeBlobService(MISSING)).status == audit.WARN


# --- runner + CLI ------------------------------------------------------------


def test_run_checks_is_all_pass_on_a_hardened_lab():
    findings = audit.run_checks(hardened_clients())

    assert [finding.status for finding in findings] == [audit.PASS] * 6


def test_run_checks_reports_every_finding_on_a_vulnerable_lab():
    findings = by_check(audit.run_checks(vulnerable_clients()))

    assert findings["iam-wildcard-policies"].status == audit.FAIL
    assert findings["s3-public-access"].status == audit.FAIL
    assert findings["s3-versioning"].status == audit.FAIL
    assert findings["sqs-dead-letter-queue"].status == audit.FAIL
    assert findings["blob-public-access"].status == audit.FAIL
    assert findings["secrets-manager-inventory"].status == audit.WARN


def test_run_checks_covers_both_clouds():
    clouds = {finding.cloud for finding in audit.run_checks(vulnerable_clients())}

    assert clouds == {"aws", "azure"}


def test_format_table_aligns_the_status_column():
    table = audit.format_table(audit.run_checks(vulnerable_clients()))
    lines = table.splitlines()

    assert lines[0].startswith("STATUS")
    assert "[FAIL]" in table
    assert len({line.index("|") for line in lines}) == 1


def test_main_exits_one_when_a_check_fails(monkeypatch, capsys):
    monkeypatch.setattr(audit, "build_clients", vulnerable_clients)

    assert audit.main([]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_main_exits_zero_when_everything_passes(monkeypatch, capsys):
    monkeypatch.setattr(audit, "build_clients", hardened_clients)

    assert audit.main([]) == 0
    assert "6 PASS, 0 FAIL, 0 WARN" in capsys.readouterr().out


def test_main_prints_json_with_the_json_flag(monkeypatch, capsys):
    monkeypatch.setattr(audit, "build_clients", vulnerable_clients)

    audit.main(["--json"])
    report = json.loads(capsys.readouterr().out)

    assert report["counts"] == {"PASS": 0, "FAIL": 5, "WARN": 1}
    assert {finding["check"] for finding in report["findings"]} >= {"iam-wildcard-policies"}


def test_main_can_be_told_not_to_fail_on_findings(monkeypatch, capsys):
    monkeypatch.setattr(audit, "build_clients", vulnerable_clients)

    assert audit.main(["--no-fail-on-findings"]) == 0
    assert "FAIL" in capsys.readouterr().out


def test_fail_on_findings_defaults_to_on():
    assert audit.parse_args([]).fail_on_findings is True
    assert audit.parse_args(["--no-fail-on-findings"]).fail_on_findings is False
