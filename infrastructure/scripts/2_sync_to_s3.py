"""Sync Python scripts to S3 and upload queue."""
import os
import json
import boto3
from datetime import datetime, timezone


def get_s3_config():
    """Get S3 configuration."""
    bucket = os.getenv('GLUE_S3_BUCKET') or os.getenv('S3_BUCKET')
    prefix = os.getenv('GLUE_S3_PREFIX', 'scripts')
    env = os.getenv('ENVIRONMENT', 'PRD')
    return bucket, prefix, env


def sync_python_file_to_s3(database, table, bucket, prefix):
    """Sync only Python file to S3."""
    local_path = f"jobs/{database}/{table}/glue_script"
    
    if not os.path.exists(local_path):
        print(f"  Path not found: {local_path}")
        return False
    
    # Find Python file and rename to database.table.py format
    py_file = None
    target_filename = f"{database}.{table}.py"
    
    for file in os.listdir(local_path):
        if file.endswith('.py'):
            py_file = file
            # Rename if not already in correct format
            if py_file != target_filename:
                old_path = os.path.join(local_path, py_file)
                new_path = os.path.join(local_path, target_filename)
                os.rename(old_path, new_path)
                py_file = target_filename
                print(f"  Renamed: {file} -> {target_filename}")
            break
    
    if not py_file:
        print(f"  No Python file found in {local_path}")
        return False
    
    # Upload only the Python file
    local_file = f"{local_path}/{py_file}"
    s3_key = f"{prefix}/{py_file}"
    
    try:
        s3 = boto3.client('s3')
        s3.upload_file(local_file, bucket, s3_key)
        print(f"  Uploaded: {py_file} -> s3://{bucket}/{s3_key}")
        return True
    except Exception as e:
        print(f"  Upload failed: {e}")
        return False


def upload_queue_to_s3(queue, bucket, env, prefix):
    """Upload queue to S3."""
    key = f"{prefix}/.deployment-queue/{env}-queue.json"
    try:
        s3 = boto3.client('s3')
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=json.dumps(queue, indent=2),
            ContentType='application/json'
        )
        print(f"  Uploaded queue to s3://{bucket}/{key}")
        return True
    except Exception as e:
        print(f"  Queue upload failed: {e}")
        return False


def main():
    print("="*60)
    print("SYNC TO S3")
    print("="*60)
    
    bucket, prefix, env = get_s3_config()
    
    if not bucket:
        print("Error: GLUE_S3_BUCKET not set")
        return 1
    
    print(f"\nTarget: s3://{bucket}/{prefix}")
    print(f"Environment: {env}")
    
    # Load queue
    if not os.path.exists('deployment-queue.json'):
        print("\nNo deployment queue found")
        return 0
    
    with open('deployment-queue.json', 'r') as f:
        queue = json.load(f)
    
    jobs = queue.get('jobs', {})
    if not jobs:
        print("\nNo jobs to sync")
        return 0
    
    # Filter out jobs that don't exist in repo (deleted jobs)
    print(f"\nFiltering jobs...")
    valid_jobs = {}
    skipped_jobs = []
    for job_key in jobs:
        database, table = job_key.split('/')
        local_path = f"jobs/{database}/{table}/glue_script"
        if os.path.exists(local_path):
            valid_jobs[job_key] = jobs[job_key]
        else:
            print(f"  Skipping deleted job: {job_key}")
            skipped_jobs.append(job_key)
    
    # Remove skipped jobs from queue
    if skipped_jobs:
        for job_key in skipped_jobs:
            del queue['jobs'][job_key]
        print(f"  Removed {len(skipped_jobs)} deleted job(s) from queue")
    
    if not valid_jobs:
        print("\nNo valid jobs to sync")
        return 0
    
    print(f"\nSyncing {len(valid_jobs)} job(s):\n")
    
    # Sync each job
    results = {}
    for job_key in valid_jobs:
        database, table = job_key.split('/')
        print(f"[{database}.{table}]")
        results[job_key] = sync_python_file_to_s3(database, table, bucket, prefix)
    
    # Upload queue
    print(f"\n[Queue]")
    queue['last_synced'] = datetime.now(timezone.utc).isoformat()
    upload_queue_to_s3(queue, bucket, env, prefix)
    
    # Save locally
    with open('deployment-queue.json', 'w') as f:
        json.dump(queue, f, indent=2)
    
    # Summary
    succeeded = sum(results.values())
    failed = len(results) - succeeded
    
    print(f"\n{'='*60}")
    print(f"SUMMARY: {succeeded} succeeded, {failed} failed")
    print("="*60)
    
    if failed:
        print("Failed jobs:")
        for job, success in results.items():
            if not success:
                print(f"  - {job}")
        return 1
    
    print("All jobs synced successfully")
    return 0


if __name__ == "__main__":
    exit(main())
