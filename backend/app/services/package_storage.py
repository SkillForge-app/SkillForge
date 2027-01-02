"""BE-10: S3-compatible package storage."""

from typing import Any

from backend.app.core.config import settings
from backend.app.services.package_builder import BuiltPackage


BUCKET_PACKAGES = "skillforge-packages"
DOWNLOAD_TTL_SECONDS = 900


class PackageStorage:
    def __init__(
        self,
        client: Any,
        signing_client: Any | None = None,
    ) -> None:
        self.client = client
        self.signing_client = (
            signing_client if signing_client is not None else client
        )

    @classmethod
    def from_env(cls) -> "PackageStorage":
        import boto3
        from botocore.config import Config

        try:
            settings.validate_storage_settings(required=True)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from None

        client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=30,
            ),
        )

        public_endpoint = settings.S3_PUBLIC_ENDPOINT

        if not public_endpoint:
            return cls(client)

        signing_client = boto3.client(
            "s3",
            endpoint_url=public_endpoint,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=30,
            ),
        )

        return cls(client, signing_client)

    def upload(self, key: str, package: BuiltPackage) -> None:
        self.client.put_object(
            Bucket=BUCKET_PACKAGES,
            Key=key,
            Body=package.data,
            ContentType="application/zip",
            Metadata={
                "sha256": package.checksum,
                "file-count": str(package.file_count),
            },
        )

    def delete(self, key: str) -> None:
        """P2-6: remove one package object. S3 answers success for a key
        that is already gone, so a retry is safe."""
        self.client.delete_object(Bucket=BUCKET_PACKAGES, Key=key)

    def download_url(
        self,
        key: str,
        expires_in: int = DOWNLOAD_TTL_SECONDS,
    ) -> str:
        if not 1 <= expires_in <= DOWNLOAD_TTL_SECONDS:
            raise ValueError("Invalid download URL expiration")

        return str(
            self.signing_client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": BUCKET_PACKAGES,
                    "Key": key,
                },
                ExpiresIn=expires_in,
                HttpMethod="GET",
            )
        )
