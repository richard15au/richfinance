from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Standard Azurite/floci-az development account.
LOCAL_AZURE_CONNECTION_STRING = (
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://localhost:4577/devstoreaccount1"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/richfinance"
    llm_model: str = "ollama/qwen2.5:3b"
    ollama_api_base: str = "http://localhost:11434"
    llm_fallback_enabled: bool = False
    phoenix_collector_endpoint: str = "http://localhost:4317"
    aws_endpoint_url: str = "http://localhost:4566"
    aws_access_key_id: str = "lokal"
    aws_secret_access_key: str = "lokal"
    aws_default_region: str = "us-east-1"
    s3_upload_bucket: str = "richfinance-uploads"
    sqs_import_queue_name: str = "csv-import-queue"
    azure_storage_connection_string: str = LOCAL_AZURE_CONNECTION_STRING
    azure_reports_container: str = "richfinance-reports"


settings = Settings()
