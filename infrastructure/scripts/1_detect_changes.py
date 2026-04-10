"""Detect changed jobs and manage deployment queue."""
import os
import subprocess
import json
from datetime import datetime, timezone


def get_changed_files():
    """Get list of changed files from git."""
    try:
        is_pr = os.getenv('SYSTEM_PULLREQUEST_PULLREQUESTID')
        
        if is_pr:
            target = os.getenv('SYSTEM_PULLREQUEST_TARGETBRANCH', 'PRD')
            source = os.getenv('SYSTEM_PULLREQUEST_SOURCEBRANCH', 'HEAD')
            cmd = f"git diff --name-only origin/{target}...{source}"
        elif prev := os.getenv('BUILD_SOURCEVERSION_PREVIOUS'):
            curr = os.getenv('BUILD_SOURCEVERSION', 'HEAD')
            cmd = f"git diff --name-only {prev} {curr}"
        else:
            cmd = "git diff --name-only HEAD~1 HEAD"
        
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True)
        return [f for f in result.stdout.strip().split('\n') if f]
    except Exception as e:
        print(f"Git error: {e}")
        return []


def filter_job_files(changed_files):
    """Extract job changes from file list."""
    jobs = {}
    for path in changed_files:
        parts = path.split('/')
        if len(parts) >= 4 and parts[0] == 'jobs' and parts[3] == 'glue_script':
            job_key = f"{parts[1]}/{parts[2]}"
            jobs.setdefault(job_key, []).append(path)
    return jobs


def get_deleted_jobs(changed_files):
    """Detect deleted jobs from git diff."""
    try:
        is_pr = os.getenv('SYSTEM_PULLREQUEST_PULLREQUESTID')
        
        if is_pr:
            target = os.getenv('SYSTEM_PULLREQUEST_TARGETBRANCH', 'PRD')
            source = os.getenv('SYSTEM_PULLREQUEST_SOURCEBRANCH', 'HEAD')
            cmd = f"git diff --diff-filter=D --name-only origin/{target}...{source}"
        elif prev := os.getenv('BUILD_SOURCEVERSION_PREVIOUS'):
            curr = os.getenv('BUILD_SOURCEVERSION', 'HEAD')
            cmd = f"git diff --diff-filter=D --name-only {prev} {curr}"
        else:
            cmd = "git diff --diff-filter=D --name-only HEAD~1 HEAD"
        
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True)
        deleted_files = [f for f in result.stdout.strip().split('\n') if f]
        
        # Extract deleted jobs
        deleted_jobs = set()
        for path in deleted_files:
            parts = path.split('/')
            if len(parts) >= 3 and parts[0] == 'jobs':
                job_key = f"{parts[1]}/{parts[2]}"
                deleted_jobs.add(job_key)
        
        return deleted_jobs
    except Exception as e:
        print(f"Error detecting deleted jobs: {e}")
        return set()


def download_queue_from_s3():
    """Download existing queue from S3."""
    try:
        import boto3
        bucket = os.getenv('GLUE_S3_BUCKET') or os.getenv('S3_BUCKET')
        prefix = os.getenv('GLUE_S3_PREFIX', 'scripts')
        env = os.getenv('ENVIRONMENT', 'PRD')
        
        if not bucket:
            return None
        
        s3 = boto3.client('s3')
        key = f"{prefix}/.deployment-queue/{env}-queue.json"
        response = s3.get_object(Bucket=bucket, Key=key)
        queue = json.loads(response['Body'].read())
        print(f"Downloaded queue from S3: {len(queue.get('jobs', {}))} pending job(s)")
        return queue
    except:
        return None


def load_existing_queue():
    """Load queue from local file or S3."""
    if os.path.exists('deployment-queue.json'):
        try:
            with open('deployment-queue.json', 'r') as f:
                return json.load(f)
        except:
            pass
    
    return download_queue_from_s3() or {"jobs": {}, "last_updated": None}


def main():
    print("="*60)
    print("DETECT CHANGES")
    print("="*60)
    
    # Load existing queue
    print("\n[1] Loading existing queue...")
    queue = load_existing_queue()
    existing_jobs = queue.get('jobs', {})
    
    if existing_jobs:
        print(f"Found {len(existing_jobs)} pending job(s) from previous runs")
        for job in existing_jobs:
            print(f"  - {job}")
    else:
        print("No pending jobs from previous runs")
    
    # Detect changes
    print("\n[2] Detecting changes...")
    changed_files = get_changed_files()
    print(f"Changed files: {len(changed_files)}")
    
    new_jobs = filter_job_files(changed_files)
    if new_jobs:
        print(f"New changed jobs: {len(new_jobs)}")
        for job in new_jobs:
            print(f"  - {job}")
    else:
        print("No new job changes")
    
    # Detect deleted jobs
    print("\n[2.5] Detecting deleted jobs...")
    deleted_jobs = get_deleted_jobs(changed_files)
    if deleted_jobs:
        print(f"Deleted jobs: {len(deleted_jobs)}")
        for job in deleted_jobs:
            print(f"  - {job}")
    else:
        print("No deleted jobs")
    
    # Merge queues
    print("\n[3] Merging queues...")
    jobs = existing_jobs.copy()
    added = updated = removed = 0
    
    # Remove deleted jobs from queue
    for job_key in deleted_jobs:
        if job_key in jobs:
            del jobs[job_key]
            removed += 1
            print(f"  Removed: {job_key}")
    
    # Add/update changed jobs
    for job_key, files in new_jobs.items():
        if job_key in jobs:
            if set(files) != set(jobs[job_key]):
                jobs[job_key] = files
                updated += 1
                print(f"  Updated: {job_key}")
        else:
            jobs[job_key] = files
            added += 1
            print(f"  Added: {job_key}")
    
    if not new_jobs and not deleted_jobs and existing_jobs:
        print(f"Keeping {len(existing_jobs)} pending job(s)")
    
    queue['jobs'] = jobs
    queue['last_updated'] = datetime.now(timezone.utc).isoformat()
    
    # Save
    with open('deployment-queue.json', 'w') as f:
        json.dump(queue, f, indent=2)
    
    with open('changed_jobs.json', 'w') as f:
        json.dump({"jobs": jobs, "count": len(jobs)}, f, indent=2)
    
    # Summary
    print(f"\n[4] Summary:")
    print(f"  Total pending: {len(jobs)}")
    print(f"  Added: {added}")
    print(f"  Updated: {updated}")
    print(f"  Removed: {removed}")
    print(f"  Carried over: {len(existing_jobs) - updated - removed}")
    
    print(f"\n##vso[task.setvariable variable=CHANGED_JOBS_COUNT;isOutput=true]{len(jobs)}")
    print("\n" + "="*60)
    print("DETECTION COMPLETE")
    print("="*60)
    return 0


if __name__ == "__main__":
    exit(main())
