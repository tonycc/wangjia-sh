"""生产对象存储运维工具：连通性检查、镜像复制与单对象读写。

由 object-storage.sh 挂载进 API 镜像执行，只依赖镜像内已有的 boto3。
位置（location）是一组同前缀环境变量：<NAME>_ENDPOINT / _BUCKET / _SECRET_ID /
_SECRET_KEY，可选 _REGION 与 _ADDRESSING_STYLE（默认 virtual，COS 要求）。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import uuid
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Location:
    client: Any
    bucket: str


def _require(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise SystemExit(f"ERROR: {name} is required")
    return value


def open_location(name: str) -> Location:
    import boto3
    from botocore.config import Config

    endpoint = _require(f"{name}_ENDPOINT")
    region = os.environ.get(f"{name}_REGION", "")
    if not region:
        match = re.search(r"//cos\.([a-z0-9-]+)\.myqcloud\.com", endpoint)
        region = match.group(1) if match else "us-east-1"
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=_require(f"{name}_SECRET_ID"),
        aws_secret_access_key=_require(f"{name}_SECRET_KEY"),
        config=Config(
            s3={"addressing_style": os.environ.get(f"{name}_ADDRESSING_STYLE") or "virtual"},
            # 新版 boto3 默认附加的 CRC 尾部校验并非所有 S3 兼容服务都支持。
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )
    return Location(client=client, bucket=_require(f"{name}_BUCKET"))


def list_objects(location: Location, prefix: str = "") -> dict[str, dict[str, Any]]:
    """返回 {去掉 prefix 的 key: 列表条目}。"""
    found: dict[str, dict[str, Any]] = {}
    paginator = location.client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=location.bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            found[item["Key"][len(prefix) :]] = item
    return found


def _is_current(source: dict[str, Any], target: dict[str, Any]) -> bool:
    if source["Size"] != target["Size"]:
        return False
    source_etag, target_etag = source["ETag"].strip('"'), target["ETag"].strip('"')
    if "-" not in source_etag and "-" not in target_etag:
        return source_etag == target_etag
    # 分片上传的 ETag 不是内容哈希，退回到修改时间。
    return target["LastModified"] >= source["LastModified"]


def mirror(
    source: Location,
    target: Location,
    *,
    source_prefix: str = "",
    target_prefix: str = "",
    skip_existing: bool = False,
    require_empty: bool = False,
    require_source: bool = False,
    verify: bool = False,
) -> int:
    """增量复制，保留 Content-Type 与元数据；从不删除目标对象。返回复制数量。"""
    from botocore.exceptions import ClientError

    existing = list_objects(target, target_prefix)
    if require_empty and existing:
        raise SystemExit(f"ERROR: target bucket {target.bucket} is not empty")
    items = list_objects(source, source_prefix)
    if require_source and not items:
        raise SystemExit(f"ERROR: no objects found under {source.bucket}/{source_prefix}")
    copied = 0
    for key, item in items.items():
        current = existing.get(key)
        if current is not None and (skip_existing or _is_current(item, current)):
            continue
        try:
            opened = source.client.get_object(Bucket=source.bucket, Key=source_prefix + key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") not in {"NoSuchKey", "404"}:
                raise
            print(f"warning: object disappeared while copying: {key}", file=sys.stderr)
            continue
        extra: dict[str, Any] = {
            "ContentType": opened.get("ContentType") or "application/octet-stream"
        }
        if opened.get("Metadata"):
            extra["Metadata"] = opened["Metadata"]
        target.client.upload_fileobj(
            opened["Body"], target.bucket, target_prefix + key, ExtraArgs=extra
        )
        copied += 1

    if verify:
        result = list_objects(target, target_prefix)
        # skip_existing 时目标可能已有更新的同名对象，只要求存在。
        bad = [
            key
            for key, item in items.items()
            if key not in result or (not skip_existing and result[key]["Size"] != item["Size"])
        ]
        if bad:
            raise SystemExit(f"ERROR: {len(bad)} objects failed verification, first: {bad[0]}")
    print(f"Mirrored {copied} of {len(items)} objects to {target.bucket}/{target_prefix}")
    return copied


def check(location: Location) -> None:
    """写入、读取、列出并删除一个探针对象。"""
    key = f"ops/storage-check/{uuid.uuid4().hex}.txt"
    payload = b"storage-check"
    location.client.put_object(
        Bucket=location.bucket, Key=key, Body=payload, ContentType="text/plain"
    )
    try:
        opened = location.client.get_object(Bucket=location.bucket, Key=key)
        if opened["Body"].read() != payload:
            raise SystemExit("ERROR: storage check read back unexpected content")
        if "" not in list_objects(location, key):
            raise SystemExit("ERROR: storage check object is not listed")
    finally:
        location.client.delete_object(Bucket=location.bucket, Key=key)
    print(f"Storage check passed for {location.bucket}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    command = commands.add_parser("check")
    command.add_argument("location")

    command = commands.add_parser("mirror")
    command.add_argument("source")
    command.add_argument("target")
    command.add_argument("--source-prefix", default="")
    command.add_argument("--target-prefix", default="")
    command.add_argument("--skip-existing", action="store_true")
    command.add_argument("--require-empty", action="store_true")
    command.add_argument("--require-source", action="store_true")
    command.add_argument("--verify", action="store_true")

    for name in ("upload", "download"):
        command = commands.add_parser(name)
        command.add_argument("location")
        command.add_argument("key")
        command.add_argument("file")
    for name in ("stat", "delete"):
        command = commands.add_parser(name)
        command.add_argument("location")
        command.add_argument("key")

    args = parser.parse_args(argv)
    if args.command == "mirror":
        mirror(
            open_location(args.source),
            open_location(args.target),
            source_prefix=args.source_prefix,
            target_prefix=args.target_prefix,
            skip_existing=args.skip_existing,
            require_empty=args.require_empty,
            require_source=args.require_source,
            verify=args.verify,
        )
        return

    location = open_location(args.location)
    if args.command == "check":
        check(location)
    elif args.command == "upload":
        location.client.upload_file(args.file, location.bucket, args.key)
    elif args.command == "download":
        location.client.download_file(location.bucket, args.key, args.file)
    elif args.command == "stat":
        head = location.client.head_object(Bucket=location.bucket, Key=args.key)
        print(f"{args.key} {head['ContentLength']} bytes {head.get('ContentType', '')}")
    else:
        location.client.delete_object(Bucket=location.bucket, Key=args.key)


if __name__ == "__main__":
    main()
