# AWS Cost Watchdog

Serverless AWS Lambda scanner in `us-east-2` that detects idle resources (stopped EC2 instances and unattached EBS volumes), estimates monthly cost impact, logs execution details to Amazon CloudWatch, and sends notifications via Amazon SNS.

## Components
- **Amazon EventBridge:** Triggers the Lambda function on schedule or on demand.
- **AWS Lambda (`128 MB`):** Runs `lambda_function.py` in `us-east-2` to inspect EC2/EBS state, calculate estimated monthly costs, and publish findings.
- **IAM Least-Privilege Role:** Grants CloudWatch Logs write permissions, read-only `ec2:DescribeInstances` and `ec2:DescribeVolumes` permissions, and `sns:Publish` on the target SNS topic.
- **Amazon CloudWatch Logs:** Captures `START`, `END`, `REPORT`, and scan output logs.
- **Amazon SNS:** Delivers alerts when idle resources are detected (when `SEND_ALERT_WHEN_CLEAN` is `false`).

## Environment Variables
- `EBS_MONTHLY_RATE_PER_GB`: Monthly per-GB rate for unattached EBS estimation (e.g., `0.08`).
- `SCAN_REGION`: Target AWS region to scan (e.g., `us-east-2`).
- `SEND_ALERT_WHEN_CLEAN`: Set to `false` to suppress SNS alerts when zero idle resources are found.
- `SNS_TOPIC_ARN`: ARN of the SNS topic receiving idle resource notifications.

## Setup & Testing
1. Create and confirm the SNS topic subscription in `us-east-2`.
2. Create the least-privilege IAM role and attach it to the Lambda function.
3. Deploy `lambda_function.py` in `us-east-2` with `128 MB` memory and configure the four environment variables above.
4. Test across scenarios:
   - Clean environment (`0` stopped EC2, `0` unattached EBS)
   - Unattached EBS volume (`8 GiB` `gp3`)
   - Stopped `t3.micro` EC2 instance
   - Combined stopped `t3.micro` instance and unattached `8 GiB` `gp3` volume

## Cleanup
Terminate any test EC2 instances, delete any unattached test EBS volumes, and verify the environment is back to zero leftover test resources.
