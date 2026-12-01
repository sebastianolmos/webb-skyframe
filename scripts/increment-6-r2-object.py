"""Read and write collector/catalog objects through Cloudflare's bucket-scoped S3 API."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


def client():
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    access_key = os.environ.get("AWS_ACCESS_KEY_ID", "").strip()
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip()
    if not account or not access_key or not secret_key:
        raise RuntimeError("CLOUDFLARE_ACCOUNT_ID, AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY are required")
    return boto3.client(
        "s3",
        endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 4, "mode": "standard"}),
    )


def valid_key(key: str) -> None:
    if not key.startswith(("catalog/", "collector/", "photo/", "observation/", "sky/", "orbit/")) or ".." in Path(key).parts or "\\" in key:
        raise ValueError("R2 key has an unrecognized object prefix or path traversal")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("get", "put"))
    parser.add_argument("--key", required=True)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--content-type")
    parser.add_argument("--allow-missing", action="store_true")
    args = parser.parse_args()

    try:
        valid_key(args.key)
        bucket = os.environ.get("WEBB_SKYFRAME_R2_BUCKET", "").strip() or "webb-skyframe-bucket"
        if not bucket:
            raise RuntimeError("WEBB_SKYFRAME_R2_BUCKET cannot be empty")
        s3 = client()
        if args.operation == "get":
            try:
                response = s3.get_object(Bucket=bucket, Key=args.key)
            except ClientError as error:
                code = str(error.response.get("Error", {}).get("Code", ""))
                status = int(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
                if args.allow_missing and (code in {"NoSuchKey", "NotFound", "404"} or status == 404):
                    return 0
                raise
            args.file.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary_name = tempfile.mkstemp(prefix=f".{args.file.name}.", suffix=".tmp", dir=args.file.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    while chunk := response["Body"].read(1024 * 1024):
                        stream.write(chunk)
                    stream.flush()
                    os.fsync(stream.fileno())
                Path(temporary_name).replace(args.file)
            except BaseException:
                Path(temporary_name).unlink(missing_ok=True)
                raise
        else:
            if not args.file.is_file():
                raise FileNotFoundError(args.file)
            content_type = args.content_type or ("application/x-ndjson" if args.file.suffix.lower() == ".jsonl" else "application/json; charset=utf-8")
            with args.file.open("rb") as stream:
                s3.put_object(Bucket=bucket, Key=args.key, Body=stream, ContentType=content_type)
        print(json.dumps({"result": "PASS", "operation": args.operation, "key": args.key, "bucket": bucket}))
        return 0
    except Exception as error:
        print(f"R2 {args.operation} failed for {args.key}: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
