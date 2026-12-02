# AWS Cloud Deployment Architecture & Cost Governance

## Sandbox Single-Host Architecture (Implemented in Terraform IaC)

The AWS Sandbox environment (`infrastructure/terraform/environments/sandbox`) implements a cost-controlled, zero-SSH, zero-static-credentials architecture suitable for live portfolio demonstrations.

```mermaid
flowchart TB
    Internet["Public Internet (HTTPS :443 / HTTP :80)"]
    GH["GitHub Actions (2 Independent Repos)\nOIDC Federation (No Static AWS Keys)"]

    subgraph AWS["AWS Account (us-east-1) — Sandbox VPC 10.42.0.0/16"]
        subgraph PublicSubnet["Public Subnet 10.42.1.0/24"]
            EIP["Elastic IP"]
            EC2["EC2 t3.large (Ubuntu 24.04 LTS)\nIMDSv2 Required | No Port 22 SSH\nDocker Compose Stack (Nginx + SPA + FastAPI + Workers + MySQL + Redis + RabbitMQ)"]
            EBS[("Persistent Encrypted gp3 EBS\n30 GiB /var/lib/finguard-data")]
        end

        S3[("Private Encrypted S3 Bucket\nPublic Access Blocked | Versioned\nModels, Evidence, Reports & Backups")]
        SSM["AWS Systems Manager\nSession Manager + Run Command +\nSecureString Parameter Store"]
        CW["CloudWatch Logs & Alarms\n30-Day Retention | CPU & Status Checks"]
        Cognito["Amazon Cognito User Pool\nOIDC + PKCE Public Client (Optional)"]
        IAM["Least-Privilege IAM Roles\nEC2 Instance Profile + GitHub OIDC Role"]
        Budget["AWS Budgets\n80% Actual / 100% Forecast Email Alerts"]
    end

    Internet --> EIP --> EC2
    EC2 --> EBS
    EC2 --> S3
    EC2 --> SSM
    EC2 --> CW
    EC2 --> Cognito
    GH -->|"OIDC AssumeRoleWithWebIdentity"| IAM
    IAM -->|"ssm:SendCommand (DeployTarget tag)"| SSM -->|"deploy-lock.sh (flock)"| EC2
```

## Future Production Evolution (Multi-AZ Reference)

For regulated production banking workloads beyond sandbox evaluation:
1. Replace containerized MySQL with **Amazon RDS for MySQL 8.4 Multi-AZ** in private isolated subnets + automated PITR snapshots.
2. Replace containerized Redis with **Amazon ElastiCache (Redis) Multi-AZ** with encryption in transit and at rest.
3. Replace containerized RabbitMQ with **Amazon MQ (RabbitMQ)** active/standby broker in private subnets.
4. Place stateless FastAPI & frontend containers behind an **Application Load Balancer (ALB) + AWS WAF** with ACM TLS certificates across 2+ AZs using ECS Fargate or Auto Scaling EC2.
5. Mirror tamper-evident `audit_logs` into an **S3 Object Lock (WORM Compliance Mode)** archive bucket.

## Estimated AWS Sandbox Monthly Cost (`us-east-1`, On-Demand)

| Resource | Specification | Est. Monthly Cost (24/7) | Est. Monthly Cost (Stopped When Idle ~4h/day) |
|---|---|---|---|
| Amazon EC2 | `t3.large` (2 vCPU, 8 GiB RAM, `\$0.0832/hr`) | ~\$60.74 | ~\$10.00 |
| EBS Root Volume | 40 GiB `gp3` encrypted (`\$0.08/GB-mo`) | ~\$3.20 | ~\$3.20 |
| EBS Data Volume | 30 GiB `gp3` encrypted (`\$0.08/GB-mo`) | ~\$2.40 | ~\$2.40 |
| Elastic IP | Attached to running EC2 (`\$0.005/hr`) | ~\$3.65 | ~\$3.65 |
| Amazon S3 | ~5 GB private artifacts/backups + requests | <\$0.50 | <\$0.50 |
| CloudWatch Logs & Alarms | 30-day logs (~2 GB) + 2 metric alarms | ~\$1.50 | ~\$1.00 |
| Amazon Cognito | <50,000 MAU free tier | \$0.00 | \$0.00 |
| AWS SSM & Budgets | Standard tier + 1 cost budget | \$0.00 | \$0.00 |
| **Total Estimated Sandbox Spend** | | **~\$72.00 / month** | **~\$20.75 / month** |

> [!WARNING]
> **AWS Budgets alerts notify via email only — they do NOT automatically stop EC2 instances or terminate spending.** Always stop the EC2 instance when not demonstrating, or run `terraform destroy` when finished with sandbox testing.

## Windows PowerShell AWS CLI / SSO Onboarding & Approval Gate

> [!CAUTION]
> **Provisioning Gate:** Terraform IaC has been formatted and validated offline (`terraform init -backend=false && terraform validate`), and **NO `terraform apply` has been executed**. Before creating any AWS resources, explicitly verify your AWS account identity and review `terraform plan`:

```powershell
# 1. Configure AWS IAM Identity Center (SSO) profile for your sandbox account
aws configure sso --profile finguard-sandbox
aws sso login --profile finguard-sandbox

# 2. Verify active AWS account identity BEFORE any Terraform command
$env:AWS_PROFILE = "finguard-sandbox"
aws sts get-caller-identity

# 3. Copy tfvars template and set your exact 12-digit account ID & budget email
Set-Location c:\Users\LENOVO\FinguardAI\finguard-ai-backend\infrastructure\terraform\environments\sandbox
Copy-Item terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your verified account ID and email

# 4. Initialize and inspect the execution plan (read-only)
terraform init
terraform plan -out=sandbox.tfplan

# 5. ONLY after reviewing every resource and cost estimate:
# terraform apply sandbox.tfplan

# 6. Stop EC2 between demos to reduce compute cost by >80%:
# aws ec2 stop-instances --instance-ids <instance-id> --profile finguard-sandbox

# 7. Full teardown when finished:
# terraform destroy
```
