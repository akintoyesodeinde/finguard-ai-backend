"""Private object storage adapter (local filesystem in dev, private Amazon S3 in AWS sandbox)."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Protocol

import boto3

from app.core.config import get_settings
from app.core.exceptions import ForbiddenError, NotFoundError


class ObjectStoragePort(Protocol):
    def put_tenant_object(
        self,
        organization_id: uuid.UUID,
        category: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> tuple[str, str]:
        """Store bytes under tenant prefix and return (object_key, sha256_checksum)."""
        ...

    def get_tenant_object(
        self,
        organization_id: uuid.UUID,
        object_key: str,
        expected_checksum: str | None = None,
    ) -> bytes:
        """Retrieve tenant-scoped object and verify SHA-256 checksum if provided."""
        ...


def _safe_filename(filename: str) -> str:
    clean = Path(filename).name.replace("..", "_").replace("/", "_").replace("\\", "_")
    return clean or "artifact.bin"


def _tenant_prefix(organization_id: uuid.UUID) -> str:
    return f"tenants/{organization_id}/"


class LocalObjectStorage:
    """Local private storage mirror enforcing tenant path boundaries and checksum integrity."""

    def __init__(self, root_dir: str) -> None:
        self.root = Path(root_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def put_tenant_object(
        self,
        organization_id: uuid.UUID,
        category: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> tuple[str, str]:
        safe_name = _safe_filename(filename)
        checksum = hashlib.sha256(content).hexdigest()
        object_key = f"tenants/{organization_id}/{category}/{uuid.uuid4().hex}_{safe_name}"
        full_path = (self.root / object_key).resolve()
        if not str(full_path).startswith(str(self.root)):
            raise ForbiddenError("Invalid object storage path.")
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(content)
        return object_key, checksum

    def get_tenant_object(
        self,
        organization_id: uuid.UUID,
        object_key: str,
        expected_checksum: str | None = None,
    ) -> bytes:
        if not object_key.startswith(_tenant_prefix(organization_id)):
            raise ForbiddenError("Cross-tenant object access is prohibited.")
        full_path = (self.root / object_key).resolve()
        if not str(full_path).startswith(str(self.root)) or not full_path.exists():
            raise NotFoundError("Requested object does not exist.")
        data = full_path.read_bytes()
        if expected_checksum:
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected_checksum:
                raise ForbiddenError("Stored object failed SHA-256 integrity verification.")
        return data


class S3ObjectStorage:
    """Private Amazon S3 storage adapter with server-side encryption and tenant prefix enforcement."""

    def __init__(self, bucket_name: str, region: str) -> None:
        self.bucket = bucket_name
        self.client = boto3.client("s3", region_name=region)

    def put_tenant_object(
        self,
        organization_id: uuid.UUID,
        category: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> tuple[str, str]:
        safe_name = _safe_filename(filename)
        checksum = hashlib.sha256(content).hexdigest()
        object_key = f"tenants/{organization_id}/{category}/{uuid.uuid4().hex}_{safe_name}"
        self.client.put_object(
            Bucket=self.bucket,
            Key=object_key,
            Body=content,
            ContentType=content_type,
            ServerSideEncryption="AES256",
            Metadata={"sha256": checksum, "organization_id": str(organization_id)},
        )
        return object_key, checksum

    def get_tenant_object(
        self,
        organization_id: uuid.UUID,
        object_key: str,
        expected_checksum: str | None = None,
    ) -> bytes:
        if not object_key.startswith(_tenant_prefix(organization_id)):
            raise ForbiddenError("Cross-tenant S3 object access is prohibited.")
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=object_key)
            data: bytes = resp["Body"].read()
        except Exception as exc:
            raise NotFoundError(f"S3 object not found: {exc}") from exc
        if expected_checksum:
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected_checksum:
                raise ForbiddenError("S3 object failed SHA-256 integrity verification.")
        return data


def get_object_storage() -> ObjectStoragePort:
    settings = get_settings()
    if settings.STORAGE_BACKEND == "s3" and settings.S3_BUCKET_NAME:
        return S3ObjectStorage(settings.S3_BUCKET_NAME, settings.AWS_REGION)
    return LocalObjectStorage(settings.LOCAL_STORAGE_PATH)
