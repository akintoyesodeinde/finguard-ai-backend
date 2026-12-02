# FinGuard AI — Safe AWS Sandbox Shutdown, Pause & Full Resource Teardown

Use this runbook to prevent unintended AWS Free Trial credit burn or post-trial billing once a demonstration or testing session finishes.

---

## 1. Short-Term Pause (1 to 6 Days Between Demos)

Stopping EC2 and RDS pauses **compute** billing immediately while preserving your database schema, seeded sandbox data, and SSM parameters.

```powershell
$PROFILE = "finguard-sandbox"
$REGION  = "us-east-1"

# Retrieve current EC2 & RDS identifiers from Terraform outputs
Set-Location c:\Users\LENOVO\FinguardAI\finguard-ai-backend\infrastructure\terraform\environments\sandbox
$EC2_ID = terraform output -raw ec2_instance_id
$RDS_ID = terraform output -raw rds_instance_id

# Stop EC2 instance (releases ephemeral Public IPv4 automatically since create_eip = false)
aws ec2 stop-instances --profile $PROFILE --region $REGION --instance-ids $EC2_ID

# Stop Amazon RDS instance (pauses RDS compute for up to 7 days)
aws rds stop-db-instance --profile $PROFILE --region $REGION --db-instance-identifier $RDS_ID
```

### Resume Before Your Next Demo

```powershell
aws rds start-db-instance --profile $PROFILE --region $REGION --db-instance-identifier $RDS_ID
aws rds wait db-instance-available --profile $PROFILE --region $REGION --db-instance-identifier $RDS_ID

aws ec2 start-instances --profile $PROFILE --region $REGION --instance-ids $EC2_ID
aws ec2 wait instance-running --profile $PROFILE --region $REGION --instance-ids $EC2_ID

# Fetch the newly assigned ephemeral public IPv4 (since create_eip = false)
aws ec2 describe-instances `
  --profile $PROFILE --region $REGION `
  --instance-ids $EC2_ID `
  --query "Reservations[0].Instances[0].PublicIpAddress" --output text
```

> [!CAUTION]
> **Mandatory AWS RDS 7-Day Automatic Restart Warning:**  
> Amazon RDS automatically **restarts** any stopped DB instance after **7 consecutive days** for maintenance! If you do not plan to demo FinGuard AI for more than 6 days, do **NOT** rely on `stop-db-instance` — run **Section 2 (Full Teardown)** below so compute and storage billing drops to **USD 0.00**.

---

## 2. Full Clean Teardown (`terraform destroy` — Drops Ongoing Spend to USD 0.00)

Because the entire infrastructure is codified in Terraform and all FinGuard AI application state is reproducible via `alembic upgrade head` + `seed_sandbox.py --profile light`, full destruction is the safest way to eliminate 100% of ongoing AWS compute, storage, and IPv4 charges.

```powershell
$PROFILE = "finguard-sandbox"
$REGION  = "us-east-1"

Set-Location c:\Users\LENOVO\FinguardAI\finguard-ai-backend\infrastructure\terraform\environments\sandbox

# 1. Disable GitHub CD triggers first (prevents CI pushes from trying to SSM into a destroyed EC2)
gh variable set ENABLE_AWS_SANDBOX_DEPLOY --repo akintoyesodeinde/finguard-ai-backend --env sandbox --body "false"
gh variable set ENABLE_AWS_SANDBOX_DEPLOY --repo akintoyesodeinde/finguard-ai-frontend --env sandbox --body "false"

# 2. Empty the private sandbox S3 bucket if objects exist (or pass -var="force_destroy_sandbox_bucket=true")
$BUCKET = terraform output -raw s3_artifacts_bucket
aws s3 rm "s3://$BUCKET" --recursive --profile $PROFILE --region $REGION

# 3. Review destruction plan before destroying
$env:AWS_PROFILE = $PROFILE
terraform plan -destroy

# 4. Execute clean full Terraform destroy (destroys EC2, Launch Template, RDS, VPC, SGs, S3, IAM roles, Budget)
terraform destroy
```

---

## 3. Post-Teardown Orphaned Resource Verification Checklist

Run this read-only audit after `terraform destroy` to guarantee **zero lingering billable resources** remain in `us-east-1`:

```powershell
$PROFILE = "finguard-sandbox"
$REGION  = "us-east-1"

Write-Host "=== 1. Running/Stopped EC2 Instances ==="
aws ec2 describe-instances --profile $PROFILE --region $REGION `
  --filters "Name=instance-state-name,Values=pending,running,stopping,stopped" `
  --query "Reservations[*].Instances[*].[InstanceId,InstanceType,State.Name]" --output table

Write-Host "=== 2. Unattached EBS Volumes (still bill if orphaned!) ==="
aws ec2 describe-volumes --profile $PROFILE --region $REGION `
  --query "Volumes[*].[VolumeId,Size,VolumeType,State]" --output table

Write-Host "=== 3. Elastic IPs (bill USD 0.005/hr if unattached!) ==="
aws ec2 describe-addresses --profile $PROFILE --region $REGION `
  --query "Addresses[*].[AllocationId,PublicIp,AssociationId]" --output table

Write-Host "=== 4. Amazon RDS Instances ==="
aws rds describe-db-instances --profile $PROFILE --region $REGION `
  --query "DBInstances[*].[DBInstanceIdentifier,DBInstanceClass,DBInstanceStatus]" --output table

Write-Host "=== 5. Manual Amazon RDS Snapshots (bill USD 0.095/GB-mo if retained!) ==="
aws rds describe-db-snapshots --profile $PROFILE --region $REGION --snapshot-type manual `
  --query "DBSnapshots[*].[DBSnapshotIdentifier,AllocatedStorage,Status]" --output table

Write-Host "=== 6. NAT Gateways / Load Balancers ==="
aws ec2 describe-nat-gateways --profile $PROFILE --region $REGION --query "NatGateways[?State!='deleted'].[NatGatewayId,State]" --output table
aws elbv2 describe-load-balancers --profile $PROFILE --region $REGION --query "LoadBalancers[*].[LoadBalancerName,State.Code]" --output table

Write-Host "=== 7. FinGuard SSM Parameters (manually delete SecureStrings if full wipe desired) ==="
aws ssm get-parameters-by-path --profile $PROFILE --region $REGION --path "/finguard-ai/sandbox/" --recursive `
  --query "Parameters[*].Name" --output table
```

If every table above is empty (and any manual RDS snapshots or optional `/finguard-ai/sandbox/*` SSM parameters are cleaned up), ongoing AWS charges for FinGuard AI are **guaranteed USD 0.00/month**.
