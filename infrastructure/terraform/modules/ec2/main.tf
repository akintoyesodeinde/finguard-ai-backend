# FinGuard AI Cost-Optimized EC2 Launch Template & Single Micro Instance
# - Uses lightweight Amazon Linux 2023 x86_64 AMI (low OS RAM overhead for 1 GiB host, SSM agent preinstalled)
# - Enforces Standard CPU credit mode (prevents Unlimited-mode surplus CPU credit overages!)
# - Enforces IMDSv2 strictly; zero SSH key pair or port 22 exposed
# - Minimum practical encrypted EBS root volume (20 GiB gp3, fits within 30 GiB EBS Free Tier)
# - Auto-assigned public IPv4 (NO idle Elastic IP charges when stopped; create_eip optional)

data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

resource "aws_launch_template" "this" {
  name_prefix   = "${var.project_name}-${var.environment}-lt-"
  image_id      = data.aws_ami.al2023.id
  instance_type = var.instance_type

  iam_instance_profile {
    name = var.instance_profile_name
  }

  # Standard CPU credits prevent unexpected Unlimited-mode surplus billing on burstable T3/T3a instances.
  credit_specification {
    cpu_credits = "standard"
  }

  # Enforce IMDSv2 strictly to mitigate SSRF metadata credential theft.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "enabled"
  }

  # Subnet ID is defined here inside network_interfaces (never duplicated at aws_instance level).
  network_interfaces {
    device_index                = 0
    subnet_id                   = var.subnet_id
    associate_public_ip_address = true
    security_groups             = [var.security_group_id]
    delete_on_termination       = true
  }

  # Detailed 1-minute CloudWatch monitoring disabled (avoids extra CloudWatch metric charges).
  monitoring {
    enabled = false
  }

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_size           = var.root_volume_size_gb
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  # Compact idempotent user-data (< 6 KiB raw, safely under AWS EC2's 16 KiB limit); pulls bootstrap files from private S3.
  user_data = base64encode(templatefile(var.user_data_path, {
    project_name            = var.project_name
    environment             = var.environment
    aws_region              = var.aws_region
    s3_bucket_name          = var.s3_bucket_name
    bootstrap_manifest_hash = var.bootstrap_manifest_hash
    dockerhub_owner         = var.dockerhub_owner
    rds_endpoint            = var.rds_endpoint
    rds_port                = var.rds_port
    rds_db_name             = var.rds_db_name
    backend_tag             = var.backend_image_tag
    frontend_tag            = var.frontend_image_tag
    enable_swap             = var.enable_swap_file
  }))

  tag_specifications {
    resource_type = "instance"
    tags = merge(var.tags, {
      Name         = "${var.project_name}-${var.environment}-host"
      DeployTarget = "${var.project_name}-${var.environment}"
    })
  }

  tag_specifications {
    resource_type = "volume"
    tags = merge(var.tags, {
      Name = "${var.project_name}-${var.environment}-root-vol"
    })
  }

  tags = var.tags
}

resource "aws_instance" "this" {
  launch_template {
    id      = aws_launch_template.this.id
    version = "$Latest"
  }

  tags = merge(var.tags, {
    Name         = "${var.project_name}-${var.environment}-host"
    DeployTarget = "${var.project_name}-${var.environment}"
  })
}

# Optional Elastic IP (disabled by default to avoid $0.005/hr idle EIP charges when EC2 is stopped).
resource "aws_eip" "this" {
  count    = var.create_eip ? 1 : 0
  domain   = "vpc"
  instance = aws_instance.this.id

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-eip"
  })
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "subnet_id" { type = string }
variable "security_group_id" { type = string }
variable "instance_profile_name" { type = string }
variable "instance_type" {
  type    = string
  default = "t3a.micro"
}
variable "root_volume_size_gb" {
  type    = number
  default = 20
}
variable "create_eip" {
  type    = bool
  default = false
}
variable "enable_swap_file" {
  type    = bool
  default = true
}
variable "user_data_path" { type = string }
variable "s3_bucket_name" { type = string }
variable "bootstrap_manifest_hash" {
  type    = string
  default = ""
}
variable "dockerhub_owner" { type = string }
variable "rds_endpoint" { type = string }
variable "rds_port" { type = number }
variable "rds_db_name" { type = string }
variable "backend_image_tag" {
  type    = string
  default = "latest"
}
variable "frontend_image_tag" {
  type    = string
  default = "latest"
}
variable "tags" {
  type    = map(string)
  default = {}
}

output "launch_template_id" { value = aws_launch_template.this.id }
output "launch_template_latest_version" { value = aws_launch_template.this.latest_version }
output "instance_id" { value = aws_instance.this.id }
output "public_ip" { value = try(aws_eip.this[0].public_ip, aws_instance.this.public_ip) }
output "private_ip" { value = aws_instance.this.private_ip }
