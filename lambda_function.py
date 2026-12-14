###########################################################################
#
# CS 446 Final Project
#
# AWS Cost Watchdog Project
# Course: CS446
# By: Isaac Calangan
#
# This is the code for the lambda function for the AWS
# Cost Watchdog project.
#
##########################################################################

import json
import os
import time
from datetime import datetime, timezone
import boto3

############################ Lambda Configuration Variables ##############################

# SCAN_REGION is used if it is set.
# If not, it will fall back to Lambda's AWS_REGION, "us-east-2"
SCAN_REGION = os.environ.get("SCAN_REGION") or os.environ.get("AWS_REGION", "us-east-2")

# Target SNS topic ARN to send idle resource alerts
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

# Monthly cost per GB for EBS volumes unattached with a default of $0.08 GB-month
EBS_MONTHLY_RATE_PER_GB = float(os.environ.get("EBS_MONTHLY_RATE_PER_GB", "0.08"))

# True: sends SNS alert, even if zero idle resources are found
SEND_ALERT_WHEN_CLEAN = os.environ.get("SEND_ALERT_WHEN_CLEAN", "false").lower() == "true"


# boto3 clients initalized outside the lambda_handler for the containers to reuse them
ec2_client = boto3.client("ec2", region_name = SCAN_REGION)
sns_client = boto3.client("sns", region_name = SCAN_REGION)

#########################################################################################
# get_stopped_instances()
#
# Instances in the stopped state are queried for EC2 and collects their IDs, name tags,
# instance types, and the estimated monthly computed cost.
#
#########################################################################################
def get_stopped_instances():
	stopped = []

	# Automatically fetches pages if there are many instances
	paginator = ec2_client.get_paginator("describe_instances")

	# Sets a filter for stopped state instances
	filters = [{"Name": "instance-state-name", "Values": ["stopped"]}]

	for page in paginator.paginate(Filters = filters):
		for reservation in page.get("Reservations", []):
			for inst in reservation.get("Instances", []):

				# Looks 'Name' tag if instance has
				name = ""
				for tag in inst.get("Tags", []):
					if tag.get("Key") == "Name":
						name = tag.get("Value", "")
						break

				stopped.append({
					"type": "stopped_ec2",
					"id": inst["InstanceId"],
					"name": name,
					"instance_type": inst.get("InstanceType", "unknown"),
					"estimated_monthly_usd": 0.0
				})
	return stopped

##########################################################################################
# get_unattached_volumes()
#
# Unattached or 'available' EBS volumes are queried for EC2 and then calculates each
# estimated monthly storage cost using the GB * The Monthly Rate Per GB.
#
##########################################################################################
def get_unattached_volumes():
	unattached = []
	paginator = ec2_client.get_paginator("describe_volumes")

	# status == 'available': volums is not attached to any instance
	filters = [{"Name": "status", "Values": ["available"]}]

	for page in paginator.paginate(Filters = filters):
		for vol in page.get("Volumes", []):
			size_gb = vol.get("Size", 0)
			vol_type = vol.get("VolumeType", "gp3")
			est_monthly_cost = round(size_gb * EBS_MONTHLY_RATE_PER_GB, 2)

			unattached.append({
				"type": "unattached_ebs",
				"id": vol["VolumeId"],
				"size_gb": size_gb,
				"volume_type": vol_type,
				"estimated_monthly_usd": est_monthly_cost
			})
	return unattached

###########################################################################################
# build_alert_message()
#
# Formats the summary, timestamp, region, cost, scan duration time, and items lists
# for the stopped EC2 instances and unattached EBS volumes into an easy to read SNS
# message.
#
###########################################################################################
def build_alert_message(stopped_instances, unattached_volumes, total_monthly_usd, duration_ms):
	total_count = len(stopped_instances) + len(unattached_volumes)

	# Summary lines included in every alert message
	lines = [
		"AWS Cost Watchdog - Idle Resource Report",
		f"Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}",
		f"Region: {SCAN_REGION}",
		f"Idle Resources Detected: {total_count}",
		f"Estimated Monthly Cost: ${total_monthly_usd:.2f}",
		f"Scan Duration: {duration_ms:.2f} ms",
		"",
		f"Stopped EC2 Instances ({len(stopped_instances)}):"
	]

	# Goes through each stopped EC2 instance, if the list is empty, then its none
	if stopped_instances:
		for item in stopped_instances:
			label = f" ({item['name']})" if item["name"] else ""
			lines.append(
				f" - {item['id']}{label} [{item['instance_type']}] ->"
				f"${item['estimated_monthly_usd']:.2f}/mo (compute $0 while stopped; attached EBS billed separately)"
			)
	else:
		lines.append(" - None")

	# Each unattached EBS volumes is appended, if the list is empty, then its none
	lines.append("")
	lines.append(f"Unattached EBS Volumes ({len(unattached_volumes)}):")
	if unattached_volumes:
		for item in unattached_volumes:
			lines.append(
				f" - {item['id']} [{item['volume_type']}, {item['size_gb']} GB] ->"
				f"${item['estimated_monthly_usd']:.2f}/mo (@ ${EBS_MONTHLY_RATE_PER_GB}/GB-mo)"
			)
	else:
		lines.append(" - None")

	# Joins all the lines with a newline for an easy to read string for SNS
	return "\n".join(lines)

###########################################################################################
# lambda_handler() function
#
# AWS Lambda main entry point: starts timer, runs EC2 & EBS scans, then it computes
# total monthly cost and the duration in ms. Then, it sends an alert when needed, logs
# in JSON, and it returns HTTP 200.
#
###########################################################################################
def lambda_handler(event, context):

	# Starts timer to get execution time
	start_time = time.perf_counter()

	# Scans for stopped EC2 instances and unattached EBS volumes
	stopped_instances = get_stopped_instances()
	unattached_volumes = get_unattached_volumes()
	all_findings = stopped_instances + unattached_volumes

	# Estimated monthly costs for all findings and records time
	total_monthly_usd = round(sum(item["estimated_monthly_usd"] for item in all_findings), 2)
	duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

	# Publishes an SNS alert if a topic ARN is set and findings exist
	sns_sent = False
	if SNS_TOPIC_ARN and (all_findings or SEND_ALERT_WHEN_CLEAN):
		alert_body = build_alert_message(stopped_instances, unattached_volumes, total_monthly_usd, duration_ms)
		sns_client.publish(
			TopicArn = SNS_TOPIC_ARN,
			Subject = f"AWS Cost Watchdog: {len(all_findings)} Idle Item(s) (${total_monthly_usd: .2f}/mo)",
			Message = alert_body
		)
		sns_sent = True

	# Assemble structured summary
	result = {
		"region": SCAN_REGION,
		"stopped_ec2_count": len(stopped_instances),
		"unattached_ebs_count": len(unattached_volumes),
		"idle_resource_count": len(all_findings),
		"estimated_monthly_usd": total_monthly_usd,
		"scan_duration_ms": duration_ms,
		"sns_alert_sent": sns_sent,
		"findings": all_findings
		}

	# Prints JSON to CloudWatch Logs and returns HTTP 200 payload to caller
	print(json.dumps(result))
	return {
		"statusCode": 200,
		"body": json.dumps(result)
		}