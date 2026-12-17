"""Client factories for the local cloud stand-ins (floci for AWS, floci-az for Azure).

Each factory is also a FastAPI dependency, so tests can swap it with
``app.dependency_overrides[cloud.s3_client] = ...``.
"""

import boto3
from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient, ContainerClient
from botocore.client import BaseClient
from botocore.config import Config

from app.config import settings


def _aws_config() -> Config:
    # Path-style addressing and static creds: what local emulators expect.
    return Config(s3={"addressing_style": "path"}, retries={"max_attempts": 2})


def _aws_client(service: str) -> BaseClient:
    return boto3.client(
        service,
        endpoint_url=settings.aws_endpoint_url,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        region_name=settings.aws_default_region,
        config=_aws_config(),
    )


def s3_client() -> BaseClient:
    return _aws_client("s3")


def sqs_client() -> BaseClient:
    return _aws_client("sqs")


def queue_url(client: BaseClient) -> str:
    """URL of the import queue in the SQS client's account."""
    return client.get_queue_url(QueueName=settings.sqs_import_queue_name)["QueueUrl"]


def blob_client() -> BlobServiceClient:
    return BlobServiceClient.from_connection_string(settings.azure_storage_connection_string)


def reports_container(service: BlobServiceClient) -> ContainerClient:
    """Container holding archived reports, created on first use."""
    container = service.get_container_client(settings.azure_reports_container)
    try:
        container.create_container()
    except ResourceExistsError:
        pass
    return container
