import uuid

import boto3
from botocore.config import Config

from app.config import settings
from app.enums import ContentType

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
    expires_in: int = 3600,
    presigned: bool = True,
) -> str:
    ext = extension.lstrip(".")
    key = f"{path}/{uuid.uuid4().hex}.{ext}"

    _s3.put_object(
        Bucket=settings.BUCKET_NAME,
        Key=key,
        Body=data,
        ContentType=content_type.value,
    )

    if not presigned:
        endpoint = settings.AWS_ENDPOINT_URL_S3.rstrip("/")
        return f"{endpoint}/{settings.BUCKET_NAME}/{key}"

    return _s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.BUCKET_NAME, "Key": key},
        ExpiresIn=expires_in,
    )


def upload_pdf_and_get_url(pdf_bytes: bytes, path="tests") -> str:
    return _upload_bytes_and_get_url(
        pdf_bytes,
        path=path,
        extension="pdf",
        content_type=ContentType.PDF,
        expires_in=3600,
        presigned=True,
    )


def upload_image_and_get_url(image_bytes: bytes, path: str = "chapters/images") -> str:
    return _upload_bytes_and_get_url(
        image_bytes,
        path=path,
        extension="png",
        content_type=ContentType.PNG,
        presigned=False,
    )
