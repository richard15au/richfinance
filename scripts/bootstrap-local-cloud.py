#!/usr/bin/env python3
"""Create the local cloud resources the app expects on floci / floci-az.

Idempotent: run it as often as you like. Values come from the environment and
default to the local-only settings in backend/env.example.txt.
"""

import os

import boto3
from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobServiceClient
from botocore.exceptions import ClientError

AWS_ENDPOINT_URL = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566")
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "lokal")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "lokal")
S3_UPLOAD_BUCKET = os.getenv("S3_UPLOAD_BUCKET", "richfinance-uploads")
SQS_IMPORT_QUEUE_NAME = os.getenv("SQS_IMPORT_QUEUE_NAME", "csv-import-queue")
AZURE_STORAGE_CONNECTION_STRING = os.getenv(
    "AZURE_STORAGE_CONNECTION_STRING",
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://localhost:4577/devstoreaccount1",
)
AZURE_REPORTS_CONTAINER = os.getenv("AZURE_REPORTS_CONTAINER", "richfinance-reports")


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


def aws_client(service_name: str):
    return boto3.client(
        service_name,
        endpoint_url=AWS_ENDPOINT_URL,
        region_name=AWS_REGION,
        aws_access_key_id=AWS_ACCESS_KEY_ID,
        aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
    )


def main() -> None:
    ensure_bucket(aws_client("s3"))
    ensure_queue(aws_client("sqs"))

    service = BlobServiceClient.from_connection_string(AZURE_STORAGE_CONNECTION_STRING)
    ensure_container(service)


if __name__ == "__main__":
    main()
