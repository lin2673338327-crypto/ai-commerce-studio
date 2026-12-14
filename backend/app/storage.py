"""MinIO 读写、图片头解析、压缩去 EXIF（`FR-INFO-007`、`FR-SYS-030/031`、SPEC-01 §9）。"""

from __future__ import annotations

import io
import logging

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps

from . import config, enums

log = logging.getLogger("app.storage")

_CLIENT = None

# 文件头魔数 → 逻辑格式（AC7：格式以文件头判定，与扩展名无关）
_MAGIC = (
    (b"\xff\xd8\xff", "jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"BM", "bmp"),
    (b"II*\x00", "tiff"),
    (b"MM\x00*", "tiff"),
)


def client():
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = boto3.client(
            "s3",
            endpoint_url=config.settings.minio_endpoint,
            aws_access_key_id=config.settings.minio_access_key,
            aws_secret_access_key=config.settings.minio_secret_key,
            region_name=config.settings.minio_region,
            use_ssl=config.settings.minio_secure,
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path"},  # 本机 MinIO 必须 path-style
                retries={"max_attempts": 2, "mode": "standard"},
                connect_timeout=3,
                read_timeout=15,
            ),
        )
    return _CLIENT


# --------------------------------------------------------------------------- 桶


def ensure_bucket() -> str:
    """确保桶存在且私有（`FR-SYS-030`）。桶名取自 MINIO_BUCKET。"""
    bucket = config.settings.minio_bucket
    s3 = client()
    try:
        s3.head_bucket(Bucket=bucket)
    except ClientError:
        s3.create_bucket(Bucket=bucket)
        log.info("created bucket %s", bucket)
    # 桶必须私有：若已存在 public policy 则删掉
    try:
        s3.get_bucket_policy(Bucket=bucket)
    except ClientError:
        pass
    else:
        s3.delete_bucket_policy(Bucket=bucket)
        log.warning("removed public bucket policy on %s", bucket)
    return bucket


def put_bytes(key: str, data: bytes, content_type: str) -> None:
    client().put_object(
        Bucket=config.settings.minio_bucket,
        Key=key,
        Body=data,
        ContentType=content_type,
    )


def put_file(key: str, fileobj, content_type: str) -> None:
    """从已定位到 0 的临时文件流式上传，不整体读进内存（`FR-GEN-047`）。"""
    fileobj.seek(0, 2)
    size = fileobj.tell()
    fileobj.seek(0)
    client().put_object(
        Bucket=config.settings.minio_bucket,
        Key=key,
        Body=fileobj,
        ContentLength=size,
        ContentType=content_type,
    )


def gen_object_key(task_id: str, image_id: str, output_format: str) -> str:
    """R4：`gen/{task_id}/{image_id}.{jpeg|png}`，后缀必须与真实格式一致。"""
    ext = "png" if output_format == "png" else "jpg"
    return f"gen/{task_id}/{image_id}.{ext}"


def get_object(key: str):
    """返回 boto3 StreamingBody 与元信息；不存在抛 ClientError。"""
    resp = client().get_object(Bucket=config.settings.minio_bucket, Key=key)
    return resp["Body"], resp.get("ContentType"), resp.get("ContentLength")


def delete_object(key: str) -> None:
    client().delete_object(Bucket=config.settings.minio_bucket, Key=key)


def probe() -> bool:
    """`/health` 的 storage 探针：写 1 字节 → 读回 → 立即删除（R8）。"""
    key = "_health/ping"
    s3 = client()
    bucket = config.settings.minio_bucket
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=b"1")
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        ok = body == b"1"
    except (BotoCoreError, ClientError):
        return False
    finally:
        try:
            s3.delete_object(Bucket=bucket, Key=key)
        except Exception:  # noqa: BLE001 - 删除失败不改变探针结果
            log.warning("failed to delete health probe object %s", key)
    return ok


# ------------------------------------------------------------------- 图片预处理


def sniff_format(data: bytes) -> str | None:
    """按文件头判定格式；判定不出返回 None。"""
    if len(data) >= 12:
        head = data[:32]
        # HEIF/HEIC：ftyp box
        if head[4:8] == b"ftyp":
            brand = head[8:12]
            if brand in (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif"):
                return "heif"
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            return "webp"
    for magic, fmt in _MAGIC:
        if data.startswith(magic):
            return fmt
    return None


def mime_of_format(fmt: str) -> str:
    return enums.FORMAT_MIME.get(fmt, "application/octet-stream")


def mime_of_key(key: str) -> str:
    ext = key.rsplit(".", 1)[-1].lower() if "." in key else ""
    return enums.EXT_MIME.get(ext, "application/octet-stream")


def preprocess(data: bytes) -> tuple[str | None, int, int, bytes, bool, bool]:
    """解码 → 压缩（长边 > UPLOAD_LONG_EDGE）→ 去 EXIF/ICC 重新编码。

    返回 (format, width, height, encoded, compressed, decodable)。
    - 文件头不认识 → format=None，调用方记 E-INFO-001（AC7 改名仍能识别/反向被拒）。
    - 文件头认识但解不开 → decodable=False（HEIF 无插件同样记 E-INFO-001，R3）。
    """
    fmt = sniff_format(data)
    if fmt is None:
        return None, 0, 0, b"", False, False
    if fmt == "heif":
        # R3：Pillow 无 HEIF 插件时直接记 E-INFO-001，不静默失败
        return fmt, 0, 0, b"", False, False
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:  # noqa: BLE001
        return fmt, 0, 0, b"", False, False

    img = ImageOps.exif_transpose(img)
    width, height = img.size
    limit = config.settings.upload_long_edge
    compressed = False
    if max(width, height) > limit:
        img = img.copy()
        img.thumbnail((limit, limit), Image.LANCZOS)
        compressed = True

    out = io.BytesIO()
    save_fmt, out_fmt = _save_target(fmt)
    if img.mode != "RGB":
        img = img.convert("RGB")
    # 不传 exif / icc_profile → 整段丢弃（R3、AC-INFO-09）
    if save_fmt == "JPEG":
        img.save(out, format=save_fmt, quality=88, optimize=True)
    else:
        img.save(out, format=save_fmt)
    return out_fmt, img.size[0], img.size[1], out.getvalue(), compressed, True


def _save_target(fmt: str) -> tuple[str, str]:
    """(Pillow save format, 逻辑格式)"""
    if fmt == "jpeg":
        return "JPEG", "jpeg"
    if fmt == "png":
        return "PNG", "png"
    if fmt == "webp":
        return "WEBP", "webp"
    if fmt == "bmp":
        return "BMP", "bmp"
    if fmt == "tiff":
        return "TIFF", "tiff"
    # gif 等：统一落 PNG，避免动图/调色板问题
    return "PNG", "png"
