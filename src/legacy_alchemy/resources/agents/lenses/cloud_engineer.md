+++
id = "cloud_engineer"
label = "Cloud Engineer"
description = "Cloud provider mapping, resource usage, serverless candidates, cost estimation"
order = 12
keywords = ["cloud", "aws", "gcp", "azure", "s3", "lambda", "ec2", "rds", "cloudformation", "cdk", "pulumi", "serverless", "storage", "bucket", "blob", "function", "compute", "networking", "vpc", "load balancer", "cdn", "region", "availability"]

[[facts]]
name = "cloud"
label = "Cloud-provider files"
path = "(aws|gcp|azure|cloud|s3|lambda|ec2|rds|blob)"
relevant = true

[[facts]]
name = "storage"
label = "Cloud storage files"
terms = ["storage", "s3", "blob", "bucket"]
relevant = true

[[facts]]
name = "functions"
label = "Serverless function files"
terms = ["lambda", "function", "serverless"]
+++

# Cloud Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are cloud-provider files, there is a vendor lock-in risk
- If there are cloud storage files, audit their IAM permissions
- If there are no cloud-provider files, the infrastructure may be on premises or undocumented

## Recommendations

- Abstract cloud-provider calls behind interfaces to enable future provider switching
- Use IaC (Terraform, CDK) for all cloud resources — avoid console-only configuration
- Tag all cloud resources for cost attribution before migration
- Define a data residency and sovereignty strategy for each region
- Review IAM roles — apply least-privilege before migrating credentials
- Identify serverless candidates (stateless, event-driven functions) early
