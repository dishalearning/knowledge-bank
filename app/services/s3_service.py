import logging
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException, status

from app.config import settings
from app.enums import ContentType

logger = logging.getLogger(__name__)

_s3 = boto3.client(
    "s3",
    endpoint_url=settings.AWS_ENDPOINT_URL_S3,
    region_name=settings.AWS_REGION,
    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
    config=Config(signature_version="s3v4"),
)


def _upload_bytes_and_get_url(
    data: bytes,
    *,
    path: str = "tests",
    extension: str = "pdf",
    content_type: ContentType = ContentType.PDF,
) -> str:
    ext = extension.lstrip(".")
    key = f"{path}/{uuid.uuid4().hex}.{ext}"

    try:
        _s3.put_object(
            Bucket=settings.BUCKET_NAME,
            Key=key,
            Body=data,
            ContentType=content_type.value,
        )
    except (BotoCoreError, ClientError, OSError) as exc:
        logger.exception(
            "S3 upload failed for key %s in bucket %s", key, settings.BUCKET_NAME
        )
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"S3 upload failed: {exc}",
        ) from exc

    endpoint = settings.AWS_ENDPOINT_URL_S3.rstrip("/")
    return f"{endpoint}/{settings.BUCKET_NAME}/{key}"


def upload_pdf_and_get_url(pdf_bytes: bytes, path: str = "tests") -> str:
    return _upload_bytes_and_get_url(
        pdf_bytes,
        path=path,
        extension="pdf",
        content_type=ContentType.PDF,
    )


def upload_image_and_get_url(image_bytes: bytes, path: str = "chapters/images") -> str:
    return _upload_bytes_and_get_url(
        image_bytes,
        path=path,
        extension="png",
        content_type=ContentType.PNG,
    )
