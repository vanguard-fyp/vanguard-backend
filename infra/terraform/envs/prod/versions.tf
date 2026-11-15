terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Remote state in the bucket made by ../../bootstrap. Settings come from
  # backend.hcl:  terraform init -backend-config=backend.hcl
  backend "s3" {}
}
