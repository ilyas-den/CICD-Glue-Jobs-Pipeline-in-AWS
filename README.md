# AWS CI/CD Pipeline
This document outlines the automated CI/CD process for deploying AWS services for Data Platform.

## Overview
The pipeline automates the deployment of AWS services based on the changes in each table folder. Currently, it supports the deployment of AWS Glue jobs under `glue_script` directory. The Glue Jobs will create a table in S3 Tables data catalog.

## Prerequisites
1. Create a variable groups in Azure DevOps for AWS credentials:
   e.g., `AWS-DEV-CREDENTIALS` and `AWS-PRD-CREDENTIALS` with the following variables:
   - `PRD_AWS_ACCOUNT_ID`
   - `PRD_AWS_SERVICE_CONNECTION`
   - `PRD_GLUE_S3_BUCKET`
   - `PRD_S3_TABLES_JAR`
   - `PRD_S3_TABLES_WAREHOUSE`
2. Ensure you have the necessary permissions to create and manage AWS Glue jobs in the target AWS accounts.
3. A Git repository with the required folder structure for AWS Glue jobs.

## Step-by-Step
<b>Step 1: Create a Feature Branch</b>

Create a new feature branch from the `DEV` branch for your changes.
```
git checkout -b feature/your-feature-name dev
```

<b>Step 2: Make Changes</b>

Create or modify the AWS Glue job scripts in the respective table folder under `glue_script`.

Folder Structure:
The jobs must be located under `jobs` with the following path:
`jobs/<database_name>/<table_name>/glue_script/`

- `<database_name>`: Name of the database. It consists of `<business_unit>_<layer>_<database_source>`. E.g., `holdco_bronze_marketing`.
- `<table_name>`: Name of the table. E.g., `customer_data`.

Required Files:
In each `glue_script` directory, ensure the following files are present:
1. `glue_job.py` (Required): The Python script for the AWS Glue job.
2. `config.yml` (Required): The configuration file for the Glue job.
3. `metadata.yml` (Optional): Metadata information for the Glue job.
4. `change.log` (Optional): Log of changes made to the Glue job.

Example:
```
jobs/
└── holdco_bronze_marketing
    └── customer_data
        └── change.log
        └── glue_scripts
            ├── glue_job.py
            ├── config.yml
            └── metadata.yml
```
<b>Step 3: Commit and Push Changes, Test Feature Branch</b>

Commit your changes using a [Conventional Commit](https://www.conventionalcommits.org/en/v1.0.0/) message format (e.g., `feat:`, `fix:`, `chore:`) to clearly describe the update. Then push to your feature branch.
```
git add .
git commit -m "feat(glue): add holdco_bronze_marketing.payroll"
git push origin feature/your-feature-name
```

To test the changes in AWS DEV environment, go to Azure DevOps → Pipelines → Select `dev-glue-pipeline` → Run Pipeline → Select your feature branch → Run.

<b>Step 4: Create a Pull Request</b>

After job working successfully, create a Pull Request (PR) from the feature branch to the `DEV` branch. The `dev-glue-pipeline` pipeline is automatically triggerd and deploy the AWS Glue jobs based on the changes made.

Please include one of the Data Engineering Team members as a reviewer for the PR.

<b>Step 5: Promote to Production</b>

Once the changes are tested and verified in the `DEV` environment, create a PR from `DEV` to `PRD` to promote the changes to the production environment.

Once the PR is approved and merged, the `prd-glue-pipeline` is automatically triggered and the changes are deployed to the PRD AWS environment.