# FinGuard AI Cost-Optimized AWS Networking Module
# - 1 Public Subnet (EC2 + Nginx)
# - 2 Private Database Subnets across 2 AZs (required for RDS subnet group; Single-AZ RDS instance)
# - ZERO NAT Gateways, ZERO Load Balancers, ZERO public SSH or MySQL ports

resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-vpc"
  })
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-igw"
  })
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.this.id
  cidr_block              = var.public_subnet_cidr
  availability_zone       = var.primary_az
  map_public_ip_on_launch = true

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-public-subnet"
    Tier = "public"
  })
}

resource "aws_subnet" "private_db_a" {
  vpc_id                  = aws_vpc.this.id
  cidr_block              = var.private_db_subnet_a_cidr
  availability_zone       = var.primary_az
  map_public_ip_on_launch = false

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-private-db-a"
    Tier = "private-database"
  })
}

resource "aws_subnet" "private_db_b" {
  vpc_id                  = aws_vpc.this.id
  cidr_block              = var.private_db_subnet_b_cidr
  availability_zone       = var.secondary_az
  map_public_ip_on_launch = false

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-private-db-b"
    Tier = "private-database"
  })
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.this.id
  }

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-public-rt"
  })
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# Strictly isolated private route table for RDS subnets (local VPC routing only; no internet route, no NAT Gateway).
resource "aws_route_table" "private_db" {
  vpc_id = aws_vpc.this.id

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-private-db-rt"
  })
}

resource "aws_route_table_association" "private_db_a" {
  subnet_id      = aws_subnet.private_db_a.id
  route_table_id = aws_route_table.private_db.id
}

resource "aws_route_table_association" "private_db_b" {
  subnet_id      = aws_subnet.private_db_b.id
  route_table_id = aws_route_table.private_db.id
}

resource "aws_db_subnet_group" "rds" {
  name        = "${var.project_name}-${var.environment}-rds-subnet-group"
  description = "Private database subnets for FinGuard AI Single-AZ Amazon RDS MySQL 8.4 LTS"
  subnet_ids  = [aws_subnet.private_db_a.id, aws_subnet.private_db_b.id]

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-rds-subnet-group"
  })
}

# EC2 Security Group: ONLY HTTPS (443) and HTTP (80 for TLS redirect / ACME challenge).
# SSH (22), MySQL (3306), Redis (6379), FastAPI (8000) are NEVER publicly exposed.
resource "aws_security_group" "ec2" {
  name        = "${var.project_name}-${var.environment}-ec2-sg"
  description = "FinGuard AI EC2 SG - HTTPS/HTTP only; administration strictly via AWS SSM"
  vpc_id      = aws_vpc.this.id

  ingress {
    description = "HTTPS inbound"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_ingress_cidrs
  }

  ingress {
    description = "HTTP inbound (HTTPS redirect / ACME TLS validation only)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = var.allowed_ingress_cidrs
  }

  egress {
    description = "Outbound HTTPS, Docker Hub, AWS SSM, and private RDS access"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-ec2-sg"
  })
}

# Private RDS Security Group: ONLY TCP 3306 from the FinGuard AI EC2 Security Group.
resource "aws_security_group" "rds" {
  name        = "${var.project_name}-${var.environment}-rds-sg"
  description = "FinGuard AI Private RDS MySQL SG - port 3306 strictly from EC2 SG"
  vpc_id      = aws_vpc.this.id

  ingress {
    description     = "MySQL 8.4 LTS strictly from FinGuard AI EC2 instance"
    from_port       = 3306
    to_port         = 3306
    protocol        = "tcp"
    security_groups = [aws_security_group.ec2.id]
  }

  egress {
    description = "Restricted VPC-local egress"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [var.vpc_cidr]
  }

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-rds-sg"
  })
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "vpc_cidr" { type = string }
variable "public_subnet_cidr" { type = string }
variable "private_db_subnet_a_cidr" { type = string }
variable "private_db_subnet_b_cidr" { type = string }
variable "primary_az" { type = string }
variable "secondary_az" { type = string }
variable "allowed_ingress_cidrs" {
  type    = list(string)
  default = ["0.0.0.0/0"]
}
variable "tags" {
  type    = map(string)
  default = {}
}

output "vpc_id" { value = aws_vpc.this.id }
output "public_subnet_id" { value = aws_subnet.public.id }
output "private_db_subnet_ids" { value = [aws_subnet.private_db_a.id, aws_subnet.private_db_b.id] }
output "db_subnet_group_name" { value = aws_db_subnet_group.rds.name }
output "ec2_security_group_id" { value = aws_security_group.ec2.id }
output "rds_security_group_id" { value = aws_security_group.rds.id }
