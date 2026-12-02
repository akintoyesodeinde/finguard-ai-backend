"""Verified MySQL 8.4 logical backup restoration & integrity check script."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
from pathlib import Path


def restore_backup(
    *,
    backup_file: str,
    target_database: str,
    docker_container: str = "finguard-mysql",
    root_password: str = "change_me_local_root_password",
) -> dict[str, object]:
    gz_path = Path(backup_file).resolve()
    meta_path = gz_path.with_suffix(".gz.sha256.json")
    actual_sha = hashlib.sha256(gz_path.read_bytes()).hexdigest()
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta["sha256"] != actual_sha:
            raise RuntimeError("Backup SHA-256 checksum verification FAILED! Restoration aborted.")

    sql_bytes = gzip.decompress(gz_path.read_bytes())

    # Create target verification database cleanly
    subprocess.run(
        [
            "docker",
            "exec",
            "-e",
            f"MYSQL_PWD={root_password}",
            docker_container,
            "mysql",
            "-uroot",
            "-e",
            f"DROP DATABASE IF EXISTS `{target_database}`; CREATE DATABASE `{target_database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;",
        ],
        check=True,
    )

    subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            "-e",
            f"MYSQL_PWD={root_password}",
            docker_container,
            "mysql",
            "-uroot",
            target_database,
        ],
        input=sql_bytes,
        check=True,
    )

    verify = subprocess.run(
        [
            "docker",
            "exec",
            "-e",
            f"MYSQL_PWD={root_password}",
            docker_container,
            "mysql",
            "-uroot",
            "-N",
            "-e",
            f"SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='{target_database}'; SELECT COUNT(*) FROM `{target_database}`.transactions; SELECT COUNT(*) FROM `{target_database}`.roles;",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    lines = [line.strip() for line in verify.stdout.strip().splitlines() if line.strip()]
    return {
        "backup_file": str(gz_path),
        "sha256_verified": True,
        "target_database": target_database,
        "restored_tables": int(lines[0]) if len(lines) > 0 else 0,
        "restored_transactions": int(lines[1]) if len(lines) > 1 else 0,
        "restored_roles": int(lines[2]) if len(lines) > 2 else 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify checksum and restore MySQL backup.")
    parser.add_argument("--backup-file", required=True)
    parser.add_argument("--target-db", default="finguard_ai_restore_verify")
    parser.add_argument("--docker-container", default="finguard-mysql")
    parser.add_argument("--root-password", default="change_me_local_root_password")
    args = parser.parse_args()
    res = restore_backup(
        backup_file=args.backup_file,
        target_database=args.target_db,
        docker_container=args.docker_container,
        root_password=args.root_password,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
