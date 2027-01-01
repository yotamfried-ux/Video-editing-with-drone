#!/usr/bin/env python3
"""Copy the text reports of one pipeline run from the local test bucket to a folder. Usage: save_reports.py RUN_ID FOLDER"""
import os
import sys
from pathlib import Path

import boto3

prefix, folder = f"metadata/diagnostics/{sys.argv[1]}/", Path(sys.argv[2])
s3, bucket = boto3.client("s3", endpoint_url=os.environ["R2_ENDPOINT_URL"], region_name="us-east-1"), os.environ["R2_BUCKET"]
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
    for item in page.get("Contents", []):
        target = folder / item["Key"][len(prefix):]
        target.parent.mkdir(parents=True, exist_ok=True)
        s3.download_file(bucket, item["Key"], str(target))
