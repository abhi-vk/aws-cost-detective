# Read-only IAM role the weekly scan assumes through GitHub OIDC.
# The GitHub OIDC provider already exists in this account (made by the
# eks-gitops-platform project), and there can only be one per account,
# so it's read with a data source instead of being created again.
terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "s3" {
    bucket       = "eks-gitops-tfstate-179923444604"
    key          = "aws-cost-detective/terraform.tfstate"
    region       = "ap-southeast-2"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "ap-southeast-2"
  default_tags {
    tags = { Project = "aws-cost-detective", ManagedBy = "terraform" }
  }
}

data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

resource "aws_iam_role" "scan" {
  name = "cost-detective-readonly"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = data.aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          # Immutable-ID format GitHub uses: repo:<owner>@<owner_id>/<repo>@<repo_id>:ref:...
          "token.actions.githubusercontent.com:sub" = "repo:abhi-vk@97803980/aws-cost-detective@1507328984:ref:refs/heads/main"
        }
      }
    }]
  })

  max_session_duration = 3600
}

# Only the read calls the scanner makes. Describe* and GetMetricStatistics
# don't support resource-level permissions, so Resource must be "*".
# There is no write, delete or modify action here at all.
resource "aws_iam_role_policy" "read_only" {
  name = "cost-detective-read"
  role = aws_iam_role.scan.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "ec2:DescribeVolumes",
        "ec2:DescribeAddresses",
        "ec2:DescribeSnapshots",
        "ec2:DescribeInstances",
        "ec2:DescribeImages", # to skip snapshots that back our own AMIs
        "cloudwatch:GetMetricStatistics",
      ]
      Resource = "*"
    }]
  })
}

output "role_arn" {
  value = aws_iam_role.scan.arn
}
