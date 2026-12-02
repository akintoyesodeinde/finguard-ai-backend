# FinGuard AI — AWS Free Trial & Free Tier Eligibility Verification Guide

**Target Account Email:** `zakinssodeinde123@gmail.com`  
**Target Region:** `us-east-1` (N. Virginia — lowest baseline AWS pricing and broadest Free Tier eligibility)  
**Verification Date:** December 2026 (cross-checked against AWS Free Tier / AWS Free Plan documentation)

> [!WARNING]
> **Critical Finding — `t3a.micro` vs `t3.micro`:**  
> AWS documentation confirms that **`t3a.micro` is NOT eligible for the AWS EC2 Free Tier**, whereas **`t3.micro` IS Free-Tier eligible** (`750 hours/month` on legacy 12-month Free Tier and listed as eligible under the AWS Free Plan). Both provide the exact same hardware profile (`2 vCPU`, `1 GiB RAM`, `x86_64`, Standard CPU credits).  
> In strict compliance with project governance, Terraform retains `ec2_instance_type = "t3a.micro"` as its default variable and **does NOT silently substitute it** — you should explicitly approve setting `ec2_instance_type = "t3.micro"` in `terraform.tfvars` before `terraform apply`.

---

## 1. AWS Free Plan (Post–July 15, 2025) vs Legacy 12-Month AWS Free Tier

Depending on when your AWS account (`zakinssodeinde123@gmail.com`) was created, it operates under one of two AWS programs:

| Program Attribute | AWS Free Plan (Accounts Created On/After July 15, 2025) | Legacy 12-Month AWS Free Tier (Accounts Created Before July 15, 2025) |
|---|---|---|
| Duration | Up to **6 months** OR until promotional credits are exhausted (whichever comes first) | **12 months** from account sign-up date |
| Promotional Credits | Up to **USD 200** (USD 100 sign-up credit + up to USD 100 from 5 onboarding activities) | Metered monthly Free Tier quotas (e.g., 750 hrs EC2, 750 hrs RDS, 30 GB EBS, 20 GB RDS `gp2`) |
| Billing Protection | **Hard spend cap** — Free Plan prevents unexpected charges beyond credits unless manually upgraded to Paid Plan | **No hard cap** — any non-eligible resource or quota overage bills the payment method directly |
| Service Access | Curated subset of Free Plan eligible services & instance types (`t3.micro`, `db.t3.micro`, S3, SSM, VPC, IAM, Budgets) | Full AWS catalog (billable immediately outside Free Tier quotas) |
| Our Rule | **NEVER upgrade from Free Plan to Paid Plan.** | **Strictly use Free Tier eligible SKUs only + AWS Budgets alerts at USD 0.01 / USD 1 / USD 5.** |

---

## 2. Resource-by-Resource Eligibility Audit (`us-east-1`)

| Proposed Resource | Exact Configuration | Free Tier Eligible? | Important Caveats & Guardrails |
|---|---|---:|---|
| **Amazon EC2 (Requested)** | `t3a.micro` (2 vCPU, 1 GiB, x86_64, Standard credits) | **NO** | Bills On-Demand (`~USD 0.0094/hr` ≈ `USD 6.86/mo`) immediately from credits or card. |
| **Amazon EC2 (Recommended Alternative)** | `t3.micro` (2 vCPU, 1 GiB, x86_64, Standard credits) | **YES** | Identical specs (`2 vCPU / 1 GiB / x86_64`); `750 hrs/mo` Free Tier eligible in `us-east-1`. Set `credit_specification { cpu_credits = "standard" }` so burst credits never auto-bill (`USD 0.05/vCPU-hr`). |
| **EC2 Root EBS Volume** | `20 GiB` encrypted `gp3` | **YES** | Legacy Free Tier covers up to `30 GiB` EBS (`gp2`/`gp3`). Encryption via AWS-managed `aws/ebs` key adds `USD 0.00`. |
| **EC2 Public IPv4** | Auto-assigned ephemeral public IP (`create_eip = false`) | **YES (while attached on Free Tier)** | Legacy Free Tier includes `750 hrs/mo` EC2-attached public IPv4. Unattached/idle EIPs ALWAYS bill `USD 0.005/hr` (`USD 3.65/mo`), so `create_eip` defaults to `false`. |
| **EC2 Operating System** | Amazon Linux 2023 AMI (`al2023-ami-2023.*-x86_64`) | **YES** | `USD 0.00` OS license fee; native `amazon-ssm-agent` pre-installed. |
| **Amazon RDS Compute** | `db.t3.micro`, Single-AZ, MySQL `8.4` LTS | **YES** | `750 hrs/mo` Single-AZ Free Tier eligible (`~USD 0.017/hr` On-Demand fallback). **Caveat:** RDS `db.t3.micro` uses Unlimited CPU credits (`USD 0.075/vCPU-hr` if sustained 24h average CPU exceeds 10% baseline) and stopped RDS instances **auto-restart after 7 days**. |
| **Amazon RDS Storage** | **`20 GiB gp2`**, `max_allocated_storage = 0` | **YES** | **CRITICAL:** RDS Free Tier covers `20 GiB gp2` ONLY. `gp3` is **NOT** Free Tier eligible on RDS (`USD 0.115/GB-mo` = `USD 2.30/mo` immediately). Storage autoscaling is strictly disabled (`max_allocated_storage = 0`). |
| **Amazon RDS Automated Backups** | `backup_retention_period = 1` day | **YES** | Free up to 100% of allocated DB storage (`20 GiB`). Manual snapshots retained after deletion bill `USD 0.095/GB-mo`. |
| **Amazon RDS Network** | Private DB Subnet Group (`publicly_accessible = false`) | **YES** | Zero RDS public IPv4 charges (`saves USD 3.65/mo`) + zero internet DB exposure. |
| **Amazon RDS Monitoring** | `monitoring_interval = 0`, `performance_insights_enabled = false` | **YES** | Disables paid Enhanced Monitoring & Performance Insights add-ons. |
| **VPC, Subnets, IGW, Security Groups** | 1 VPC, 1 public subnet, 2 private DB subnets, **0 NAT Gateways**, **0 Load Balancers** | **YES (Always Free)** | Avoids NAT Gateway (`USD 32.85+/mo`) and ALB (`USD 16.43+/mo`). |
| **IAM Roles & GitHub OIDC Provider** | 3 dedicated roles + 1 OIDC identity provider | **YES (Always Free)** | Zero permanent AWS keys; `USD 0.00`. |
| **AWS Systems Manager (SSM)** | Session Manager + Run Command + **Standard** Parameter Store | **YES (Always Free)** | Standard Tier Parameter Store (up to 10,000 params) is `USD 0.00/mo` (vs Secrets Manager `USD 0.40/secret/mo`). |
| **Amazon S3** | 1 private encrypted bucket (ML artifacts, evidence, reports) | **YES** | `5 GB` Standard storage, `20,000 GET`, `2,000 PUT` Free Tier eligible; sandbox usage is `< 100 MB`. |
| **AWS Budgets** | 1 notification-only cost budget (`USD 0.01`, `USD 1.00`, `USD 5.00`) | **YES (Always Free)** | Notification-only budgets cost `USD 0.00/mo`. |

---

## 3. Mandatory Pre-Provisioning Verification Commands (Windows PowerShell)

Run these **read-only** commands in Windows PowerShell using your dedicated `finguard-sandbox` profile BEFORE running `terraform plan` or `terraform apply`:

```powershell
# 1. Verify you are authenticated to the exact intended AWS account (NEVER deploy to the wrong account!)
aws sts get-caller-identity --profile finguard-sandbox

# 2. Verify EC2 t3a.micro vs t3.micro Free Tier flag directly from AWS EC2 API in us-east-1
aws ec2 describe-instance-types `
  --profile finguard-sandbox `
  --region us-east-1 `
  --instance-types t3a.micro t3.micro `
  --query "InstanceTypes[*].{Type:InstanceType,FreeTier:FreeTierEligible,vCPU:VCpuInfo.DefaultVCpus,RAM_MiB:MemoryInfo.SizeInMiB,Arch:ProcessorInfo.SupportedArchitectures[0]}" `
  --output table

# 3. Verify Amazon RDS MySQL 8.4 LTS exact available versions & db.t3.micro support in us-east-1
aws rds describe-db-engine-versions `
  --profile finguard-sandbox `
  --region us-east-1 `
  --engine mysql `
  --engine-version 8.4 `
  --query "DBEngineVersions[*].{Version:EngineVersion,Status:Status}" `
  --output table

aws rds describe-orderable-db-instance-options `
  --profile finguard-sandbox `
  --region us-east-1 `
  --engine mysql `
  --db-instance-class db.t3.micro `
  --query "OrderableDBInstanceOptions[?starts_with(EngineVersion, '8.4')].{Version:EngineVersion,Storage:StorageType,MultiAZ:MultiAZCapable}" `
  --output table

# 4. Check existing Free Tier usage quotas (works if billing/freetier read permission is granted)
aws freetier get-free-tier-usage --profile finguard-sandbox --region us-east-1 --output table

# 5. Check whether GitHub OIDC provider already exists in this AWS account
# (If present, set create_github_oidc_provider = false in terraform.tfvars!)
aws iam list-open-id-connect-providers --profile finguard-sandbox

# 6. Audit existing running resources in us-east-1 that could already be consuming credits
aws ec2 describe-instances --profile finguard-sandbox --region us-east-1 --query "Reservations[*].Instances[*].[InstanceId,InstanceType,State.Name]" --output table
aws rds describe-db-instances --profile finguard-sandbox --region us-east-1 --query "DBInstances[*].[DBInstanceIdentifier,DBInstanceClass,DBInstanceStatus]" --output table
aws ec2 describe-addresses --profile finguard-sandbox --region us-east-1 --output table
aws ec2 describe-nat-gateways --profile finguard-sandbox --region us-east-1 --output table
```

> [!IMPORTANT]
> **Console Check Required for Promotional Credits & Trial Expiration:**  
> AWS does not expose Free Plan promotional credit balance or trial expiration dates via a universal CLI command across all account tiers. Before approving `terraform apply`, sign in to the AWS Console (`zakinssodeinde123@gmail.com`) and verify **Billing and Cost Management → Credits** and **Billing and Cost Management → Free Tier** to confirm:
> 1. Your exact 12-digit AWS Account ID matches `aws sts get-caller-identity`.
> 2. Your Account Plan status (**Free Plan** vs **Legacy Free Tier**).
> 3. Remaining promotional credit balance (in USD) and exact expiration date.
