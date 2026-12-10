from pathlib import Path
import shutil
import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from ncert_platform.core.config import get_settings


class ObjectStorage:
    """S3-compatible object storage with automatic local-disk fallback."""

    def __init__(self, backend: str = "auto", local_root: Path = Path("data/assets")) -> None:
        settings = get_settings()
        self.bucket = settings.minio_bucket
        self.local_root = local_root
        self._use_local = backend == "local"

        if not self._use_local:
            self.client = boto3.client(
                "s3",
                endpoint_url=settings.minio_endpoint,
                aws_access_key_id=settings.minio_access_key,
                aws_secret_access_key=settings.minio_secret_key,
                config=Config(signature_version="s3v4", connect_timeout=2, retries={"max_attempts": 1}),
                region_name="us-east-1",
            )
            if backend == "auto":
                try:
                    self.client.head_bucket(Bucket=self.bucket)
                except ClientError as exc:
                    code = exc.response.get("Error", {}).get("Code", "")
                    if code in {"404", "NoSuchBucket"}:
                        try:
                            self.client.create_bucket(Bucket=self.bucket)
                        except Exception:
                            self._use_local = True
                    else:
                        self._use_local = True
                except Exception:
                    self._use_local = True

    def ensure_bucket(self) -> None:
        if self._use_local:
            self.local_root.mkdir(parents=True, exist_ok=True)
            return
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.client.create_bucket(Bucket=self.bucket)

    def upload_file(self, local_path: Path, object_key: str, content_type: str = "application/pdf") -> str:
        self.ensure_bucket()
        if self._use_local:
            dest = self.local_root / object_key
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local_path, dest)
            return object_key
        self.client.upload_file(
            Filename=str(local_path),
            Bucket=self.bucket,
            Key=object_key,
            ExtraArgs={"ContentType": content_type},
        )
        return object_key

    def upload_bytes(self, data: bytes, object_key: str, content_type: str = "image/png") -> str:
        self.ensure_bucket()
        if self._use_local:
            dest = self.local_root / object_key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return object_key
        self.client.put_object(
            Bucket=self.bucket,
            Key=object_key,
            Body=data,
            ContentType=content_type,
        )
        return object_key

    def object_exists(self, object_key: str) -> bool:
        if self._use_local:
            return (self.local_root / object_key).exists()
        try:
            self.client.head_object(Bucket=self.bucket, Key=object_key)
            return True
        except ClientError:
            return False
