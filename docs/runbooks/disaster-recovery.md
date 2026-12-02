# Backup, Disaster Recovery & Cost-Control Teardown Runbook

## Recovery Objectives (Sandbox Target)

- **RPO (Recovery Point Objective):** 24 hours (daily automated logical `mysqldump --single-transaction` + SHA-256 manifest archived to private encrypted S3 `backups/mysql/`).
- **RTO (Recovery Time Objective):** < 30 minutes (re-provision EC2 via Terraform Launch Template, mount persistent gp3 data volume or restore latest SHA-256-verified dump into fresh MySQL 8.4 container).

## 1. Consistent MySQL 8.4 Logical Backup

```powershell
Set-Location c:\Users\LENOVO\FinguardAI\finguard-ai-backend

# Local consistent backup with gzip + SHA-256 verification manifest
.\.venv\Scripts\python.exe scripts\backup_mysql.py --docker-container finguard-mysql

# With encrypted S3 archival (when S3_BUCKET_NAME & AWS IAM role configured)
.\.venv\Scripts\python.exe scripts\backup_mysql.py --docker-container finguard-mysql --upload-s3
```

## 2. Verified Restore Drill (Non-Destructive Target DB)

```powershell
# Verifies SHA-256 checksum before decompressing, restores into separate verification DB,
# and verifies restored table, transaction, and role counts.
.\.venv\Scripts\python.exe scripts\restore_mysql.py `
  --backup-file .\local_storage\backups\finguard_ai_db_<timestamp>.sql.gz `
  --target-db finguard_ai_restore_verify `
  --docker-container finguard-mysql
```

## 3. AWS Sandbox Cost-Control Stop & Full Teardown

> [!IMPORTANT]
> Stop the sandbox EC2 host whenever not actively demonstrating to cut compute charges by ~80%, and run `terraform destroy` when completing evaluation.

```powershell
$env:AWS_PROFILE = "finguard-sandbox"

# Pause EC2 compute (retains persistent EBS MySQL data volume & Elastic IP)
aws ec2 stop-instances --instance-ids <ec2-instance-id>

# Resume EC2 compute for demo
aws ec2 start-instances --instance-ids <ec2-instance-id>

# Complete infrastructure teardown (destroys VPC, EC2, EIP, Cognito, S3 if empty)
Set-Location c:\Users\LENOVO\FinguardAI\finguard-ai-backend\infrastructure\terraform\environments\sandbox
terraform destroy
```
