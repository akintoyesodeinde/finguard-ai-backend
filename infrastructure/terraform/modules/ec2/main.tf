data "aws_ami" "ubuntu_24_04" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

resource "aws_launch_template" "this" {
  name_prefix   = "${var.project_name}-${var.environment}-lt-"
  image_id      = data.aws_ami.ubuntu_24_04.id
  instance_type = var.instance_type

  iam_instance_profile {
    name = var.instance_profile_name
  }

  vpc_security_group_ids = [var.security_group_id]

  # Enforce IMDSv2 strictly to prevent SSRF credential theft.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "enabled"
  }

  monitoring {
    enabled = true
  }

  block_device_mappings {
    device_name = "/dev/sda1"

    ebs {
      volume_size           = var.root_volume_size_gb
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  user_data = base64encode(templatefile(var.user_data_path, {
    project_name    = var.project_name
    environment     = var.environment
    aws_region      = var.aws_region
    s3_bucket_name  = var.s3_bucket_name
    log_group_name  = var.log_group_name
    dockerhub_owner = var.dockerhub_owner
    data_mount_path = "/var/lib/finguard-data"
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
  subnet_id = var.subnet_id

  launch_template {
    id      = aws_launch_template.this.id
    version = "$Latest"
  }

  tags = merge(var.tags, {
    Name         = "${var.project_name}-${var.environment}-host"
    DeployTarget = "${var.project_name}-${var.environment}"
  })
}

# Separate persistent encrypted EBS volume for MySQL data, ML artifacts, and local cache
# so instance replacement does not destroy authoritative sandbox state.
resource "aws_ebs_volume" "persistent_data" {
  availability_zone = var.availability_zone
  size              = var.data_volume_size_gb
  type              = "gp3"
  encrypted         = true

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-mysql-data-vol"
  })
}

resource "aws_volume_attachment" "persistent_data" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.persistent_data.id
  instance_id = aws_instance.this.id
}

resource "aws_eip" "this" {
  domain   = "vpc"
  instance = aws_instance.this.id

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-eip"
  })
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "availability_zone" { type = string }
variable "subnet_id" { type = string }
variable "security_group_id" { type = string }
variable "instance_profile_name" { type = string }
variable "instance_type" {
  type    = string
  default = "t3.large"
}
variable "root_volume_size_gb" {
  type    = number
  default = 40
}
variable "data_volume_size_gb" {
  type    = number
  default = 30
}
variable "user_data_path" { type = string }
variable "s3_bucket_name" { type = string }
variable "log_group_name" { type = string }
variable "dockerhub_owner" { type = string }
variable "tags" {
  type    = map(string)
  default = {}
}

output "launch_template_id" { value = aws_launch_template.this.id }
output "instance_id" { value = aws_instance.this.id }
output "public_ip" { value = aws_eip.this.public_ip }
output "data_volume_id" { value = aws_ebs_volume.persistent_data.id }
