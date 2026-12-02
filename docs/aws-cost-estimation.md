# FinGuard AI — AWS Sandbox Cost Estimation & Hidden-Charge Prevention

**Target Region:** `us-east-1` (N. Virginia)  
**Target Budget:** As close to **USD 0.00/month out-of-pocket** as possible  
**Budget Alert Recipient:** `zakinssodeinde123@gmail.com`  
**AWS Budgets Alert Thresholds:** `USD 0.01` (actual), `USD 1.00` (actual), `USD 5.00` (actual), `USD 5.00` (forecasted)

---

## 1. Itemized Monthly Cost Breakdown (730 Hours/Month Continuous Operation)

| AWS Resource | Specification | Scenario A: Free Tier (`t3.micro` + `db.t3.micro` `gp2`) | Scenario B: Requested `t3a.micro` (Non-Free-Tier EC2) | Scenario C: Post-Trial On-Demand (24/7 Full Month) |
|---|---|---:|---:|---:|
| **EC2 Compute (1 instance)** | `t3.micro` (Free Tier) vs `t3a.micro` (Non-Free-Tier), Standard credits | **USD 0.00** (750 hrs Free Tier) | **USD 6.86** (`~USD 0.0094/hr` — draws credits or bills) | `USD 7.59` (`t3.micro`) / `USD 6.86` (`t3a.micro`) |
| **EC2 EBS Root Volume** | `20 GiB gp3` encrypted (SSE-KMS AWS-managed key) | **USD 0.00** (within 30 GiB EBS Free Tier) | **USD 0.00** (within 30 GiB EBS Free Tier) | `USD 1.60` (`USD 0.08/GB-mo`) |
| **EC2 Public IPv4 Address** | Auto-assigned while running (`create_eip = false`) | **USD 0.00** (750 hrs EC2 IPv4 Free Tier) | **USD 0.00** (750 hrs EC2 IPv4 Free Tier) | `USD 3.65` (`USD 0.005/hr`) |
| **RDS MySQL 8.4 Compute** | `db.t3.micro`, Single-AZ, `publicly_accessible = false` | **USD 0.00** (750 hrs RDS Free Tier) | **USD 0.00** (750 hrs RDS Free Tier) | `USD 12.41` (`~USD 0.017/hr`) |
| **RDS Storage** | `20 GiB gp2` (autoscaling disabled: `max_allocated_storage = 0`) | **USD 0.00** (within 20 GiB `gp2` RDS Free Tier) | **USD 0.00** (within 20 GiB `gp2` RDS Free Tier) | `USD 2.30` (`USD 0.115/GB-mo`) |
| **RDS Automated Backups** | `1 day` retention (`< 20 GiB` total) | **USD 0.00** (free up to 100% allocated storage) | **USD 0.00** | **USD 0.00** |
| **RDS Public IPv4** | Disabled (`publicly_accessible = false`) | **USD 0.00** | **USD 0.00** | **USD 0.00** |
| **Amazon S3** | 1 private bucket (`< 100 MB`, `< 1,000` requests/mo) | **USD 0.00** (5 GB Free Tier) | **USD 0.00** | `~USD 0.01` |
| **VPC / Subnets / IGW / SGs** | 0 NAT Gateways, 0 Load Balancers, 0 PrivateLink | **USD 0.00** | **USD 0.00** | **USD 0.00** |
| **IAM + GitHub OIDC** | 3 dedicated roles + 1 OIDC provider | **USD 0.00** | **USD 0.00** | **USD 0.00** |
| **AWS SSM (Session + Run Cmd + Standard Parameters)** | Standard Tier Parameter Store (no Secrets Manager) | **USD 0.00** | **USD 0.00** | **USD 0.00** |
| **AWS Budgets** | 1 notification-only budget (4 email alerts) | **USD 0.00** | **USD 0.00** | **USD 0.00** |
| **Outbound Internet Data Transfer** | `< 1 GB/mo` portfolio demo traffic (100 GB/mo Always Free) | **USD 0.00** | **USD 0.00** | **USD 0.00** |
| **ESTIMATED MONTHLY TOTAL** | | **USD 0.00 / mo** *(within active Free Tier)* | **USD 6.86 / mo** *(drawn from Free Plan credits or billed)* | **USD 26.83 – 27.56 / mo** *(after Free Trial & credits expire)* |

> [!NOTE]
> **AWS Free Plan (Post–July 15, 2025) Credit Burn Projection:**  
> If your account uses the **credit-based AWS Free Plan** (USD 100–200 credits valid up to 6 months) rather than legacy metered monthly quotas, running 24/7 draws **~USD 26.83 – USD 27.56/month** from your promotional credits (~3.6 to 7.2 months of runway on USD 100–200 credits, with **USD 0.00 out-of-pocket** until credits or the 6-month limit expire).  
> Running **on-demand for portfolio demos (~40 hrs/month)** while stopping EC2 and snapping/destroying RDS between long breaks reduces credit consumption to **~USD 3.50 – USD 5.50/month** (mostly fixed EBS storage when EC2 is stopped).

---

## 2. Explicit Cost Savings Made by This Architecture

| Avoided AWS Service / Misconfiguration | Typical Monthly Cost Avoided | How FinGuard AI Avoids It |
|---|---:|---|
| NAT Gateway (1 AZ) | `USD 32.85+ / mo` | EC2 runs in public subnet with strict SG; RDS runs in private subnets with zero internet egress needed. |
| Application Load Balancer (ALB) | `USD 16.43+ / mo` | Same-origin Nginx reverse proxy runs directly in Docker on the EC2 host (`~1.5 MiB` RAM). |
| Multi-AZ RDS MySQL | `USD 14.71+ / mo` | Single-AZ `db.t3.micro` (`multi_az = false`). |
| Amazon RDS `gp3` Storage (`20 GiB`) | `USD 2.30 / mo` | Uses Free-Tier-eligible `gp2` (`20 GiB`) instead of non-Free-Tier `gp3`. |
| Unattached / Idle Elastic IP (EIP) | `USD 3.65 / mo` | `create_eip = false` by default; auto-assigned IPv4 releases when EC2 stops. |
| Public Amazon RDS IPv4 | `USD 3.65 / mo` | `publicly_accessible = false` (private DB subnet group only). |
| AWS Secrets Manager (8 secrets) | `USD 3.20 / mo` | Uses AWS SSM Parameter Store **Standard Tier** (`SecureString`, `USD 0.00/mo`). |
| EC2 `t3a.micro` vs `t3.micro` (Legacy Free Tier) | `USD 6.86 / mo` | Recommends user-approved switch to Free-Tier-eligible `t3.micro`. |
| EC2 T3 Unlimited CPU Credit Overages | Variable (`USD 0.05/vCPU-hr`) | Explicitly enforces `credit_specification { cpu_credits = "standard" }` in Launch Template. |
| RDS Enhanced Monitoring + Performance Insights + Read Replicas | `USD 15+ / mo` | All disabled (`monitoring_interval = 0`, `performance_insights_enabled = false`). |
| Amazon ElastiCache / Amazon MQ / EKS / SageMaker / OpenSearch | `USD 80 – 300+ / mo` | Strictly forbidden and excluded from Terraform. |

---

## 3. Residual & Unexpected Charge Risks to Monitor Actively

1. **Amazon RDS 7-Day Automatic Restart Rule:** Stopping an RDS instance via `aws rds stop-db-instance` pauses compute billing for **at most 7 days**, after which AWS **automatically starts the DB instance again**! See [`docs/aws-resource-cleanup.md`](aws-resource-cleanup.md) for safe long-term shutdown procedures.
2. **Amazon RDS `db.t3.micro` Unlimited CPU Credits:** Unlike EC2 (where we forced `standard` mode), AWS does not allow disabling Unlimited CPU credit mode on `db.t3.micro`. Keep RDS CPU utilization below its **10% baseline** (avoid massive bulk seeding loops or unindexed queries; use `--profile light`).
3. **EBS & RDS Storage While Stopped:** Stopping EC2 or RDS pauses **compute** charges only; `20 GiB` EBS (`USD 1.60/mo` post-trial) and `20 GiB` RDS storage (`USD 2.30/mo` post-trial) remain allocated until destroyed via `terraform destroy`.
4. **Manual RDS Snapshots:** Any manual snapshot kept after deleting an RDS instance bills `USD 0.095/GB-mo` once outside Free Tier backup quotas.
5. **CloudWatch Logs:** We deliberately do **NOT** install the CloudWatch Logs Agent (`json-file` Docker rotation stays local on EC2 with `max-size: 10m`, `max-file: 3`) so paid CloudWatch ingestion/storage cannot accumulate silently.
