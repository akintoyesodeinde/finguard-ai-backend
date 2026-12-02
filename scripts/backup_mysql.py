"""Consistent MySQL 8.4 logical backup script with SHA-256 verification and optional S3 archival."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import boto3

from app.core.config import get_settings


def run_backup(
    *,
    output_dir: str = "./backups",
    docker_container: str | None = "finguard-mysql",
    upload_s3: bool = False,
) -> dict[str, str]:
    settings = get_settings()
    parsed = urlparse(settings.DATABASE_SYNC_URL.replace("mysql+pymysql://", "mysql://"))
    db_name = parsed.path.lstrip("/")
    db_user = parsed.username or "finguard_app"
    db_pass = parsed.password or ""
    db_host = parsed.hostname or "127.0.0.1"
    db_port = str(parsed.port or 3306)

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    sql_gz = out_path / f"{db_name}_{ts}.sql.gz"

    if docker_container:
        cmd = [
            "docker",
            "exec",
            "-e",
            f"MYSQL_PWD={db_pass}",
            docker_container,
            "mysqldump",
            f"-u{db_user}",
            "--single-transaction",
            "--routines",
            "--triggers",
            "--set-gtid-purged=OFF",
            "--no-tablespaces",
            db_name,
        ]
    else:
        cmd = [
            "mysqldump",
            f"-h{db_host}",
            f"-P{db_port}",
            f"-u{db_user}",
            f"-p{db_pass}",
            "--single-transaction",
            "--routines",
            "--triggers",
            "--set-gtid-purged=OFF",
            "--no-tablespaces",
            db_name,
        ]

    proc = subprocess.run(cmd, capture_output=True, check=True)
    with gzip.open(sql_gz, "wb") as gz:
        gz.write(proc.stdout)

    checksum = hashlib.sha256(sql_gz.read_bytes()).hexdigest()
    manifest = {
        "database": db_name,
        "backup_file": str(sql_gz),
        "size_bytes": sql_gz.stat().st_size,
        "sha256": checksum,
        "created_at_utc": ts,
    }
    sql_gz.with_suffix(".gz.sha256.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if upload_s3 and settings.S3_BUCKET_NAME:
        s3 = boto3.client("s3", region_name=settings.AWS_REGION)
        key = f"backups/mysql/{sql_gz.name}"
        s3.upload_file(
            str(sql_gz),
            settings.S3_BUCKET_NAME,
            key,
            ExtraArgs={"ServerSideEncryption": "AES256", "Metadata": {"sha256": checksum}},
        )
        manifest["s3_uri"] = f"s3://{settings.S3_BUCKET_NAME}/{key}"

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Consistent MySQL logical backup with SHA-256.")
    parser.add_argument("--output-dir", default="./backups")
    parser.add_argument("--docker-container", default="finguard-mysql")
    parser.add_argument("--upload-s3", action="store_true")
    args = parser.parse_args()
    res = run_backup(
        output_dir=args.output_dir,
        docker_container=args.docker_container or None,
        upload_s3=args.upload_s3,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
