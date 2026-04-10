"""Deploy Glue jobs from queue."""
import os
import json
import boto3
import yaml


def get_job_files(database, table):
    """Get Python and config file paths."""
    path = f"jobs/{database}/{table}/glue_script"
    if not os.path.exists(path):
        return None, None
    
    py_file = config_file = None
    for file in os.listdir(path):
        if file.endswith('.py'):
            py_file = os.path.join(path, file)
        elif file in ['config.yaml', 'config.yml']:
            config_file = os.path.join(path, file)
    
    return py_file, config_file


def load_config(config_file, database, table):
    """Load and process config file."""
    with open(config_file, 'r') as f:
        content = f.read()
    
    # Substitute variables
    replacements = {
        '${DATABASE_NAME}': database,
        '${TABLE_NAME}': table,
        '${ENVIRONMENT}': os.getenv('ENVIRONMENT', 'PRD'),
        '${AWS_ACCOUNT_ID}': os.getenv('AWS_ACCOUNT_ID', ''),
        '${S3_TABLES_WAREHOUSE}': os.getenv('S3_TABLES_WAREHOUSE', ''),
        '${S3_TABLES_JAR}': os.getenv('S3_TABLES_JAR', '')
    }
    
    for key, value in replacements.items():
        content = content.replace(key, value)
    
    return yaml.safe_load(content)


def build_job_params(config, s3_script_path):
    """Build Glue job parameters."""
    props = config['job_properties']
    
    params = {
        'Role': props['role'],
        'Command': {
            'Name': 'glueetl',
            'ScriptLocation': s3_script_path,
            'PythonVersion': '3'
        },
        'DefaultArguments': config.get('default_arguments', {}),
        'MaxRetries': props.get('max_retries', 0),
        'Timeout': props.get('timeout', 120),
        'GlueVersion': props.get('glue_version', '5.0'),
        'WorkerType': props.get('worker_type', 'G.1X'),
        'NumberOfWorkers': props.get('number_of_workers', 2),
        'ExecutionProperty': {
            'MaxConcurrentRuns': props.get('max_concurrent_runs', 1)
        }
    }
    
    # Only add Connections if the list is not empty
    connections = props.get('connections', [])
    if connections and len(connections) > 0:
        params['Connections'] = {'Connections': connections}
    
    if config.get('extra_jars'):
        params['DefaultArguments']['--extra-jars'] = ','.join(config['extra_jars'])
    
    # Add Python modules if specified in config
    if config.get('python_modules'):
        params['DefaultArguments']['--additional-python-modules'] = ','.join(config['python_modules'])
    
    return params


def get_job_info(glue_client, job_name):
    """Get existing job info if it exists."""
    try:
        response = glue_client.get_job(JobName=job_name)
        return response.get('Job')
    except glue_client.exceptions.EntityNotFoundException:
        return None
    except Exception:
        return None


def needs_update(existing_job, new_params):
    """Check if job needs update by comparing all configs from config.yml."""
    if not existing_job:
        return True
    
    job = existing_job
    
    # Compare all parameters that can be set from config.yml
    
    # Role
    if job.get('Role') != new_params.get('Role'):
        return True
    
    # Glue version
    if job.get('GlueVersion') != new_params.get('GlueVersion'):
        return True
    
    # Worker configuration
    if job.get('WorkerType') != new_params.get('WorkerType'):
        return True
    if job.get('NumberOfWorkers') != new_params.get('NumberOfWorkers'):
        return True
    
    # Script location
    if job.get('Command', {}).get('ScriptLocation') != new_params.get('Command', {}).get('ScriptLocation'):
        return True
    if job.get('Command', {}).get('PythonVersion') != new_params.get('Command', {}).get('PythonVersion'):
        return True
    
    # Execution properties
    if job.get('ExecutionProperty', {}).get('MaxConcurrentRuns') != new_params.get('ExecutionProperty', {}).get('MaxConcurrentRuns'):
        return True
    
    # Timeout and retries
    if job.get('Timeout') != new_params.get('Timeout'):
        return True
    if job.get('MaxRetries') != new_params.get('MaxRetries'):
        return True
    
    # DefaultArguments (all custom arguments, jars, modules)
    existing_args = job.get('DefaultArguments', {})
    new_args = new_params.get('DefaultArguments', {})
    if existing_args != new_args:
        return True
    
    # Connections (JDBC)
    existing_connections = set(job.get('Connections', {}).get('Connections', []))
    new_connections = set(new_params.get('Connections', {}).get('Connections', []))
    if existing_connections != new_connections:
        return True
    
    return False


def deploy_job(glue_client, database, table):
    """Deploy a single Glue job."""
    print(f"\n{'='*60}")
    print(f"DEPLOYING: {database}.{table}")
    print("="*60)
    
    # Check if job still exists in repo
    job_path = f"jobs/{database}/{table}/glue_script"
    if not os.path.exists(job_path):
        print("  Skipped: Job deleted from repository")
        return 'deleted'
    
    # Get files
    py_file, config_file = get_job_files(database, table)
    if not py_file or not config_file:
        print("  Error: Missing .py or config.yaml")
        return False
    
    print(f"  Files: {os.path.basename(py_file)}, {os.path.basename(config_file)}")
    
    # Load config
    try:
        config = load_config(config_file, database, table)
        job_name = config['job_name']
        print(f"  Job name: {job_name}")
    except Exception as e:
        print(f"  Error loading config: {e}")
        return False
    
    # Build S3 path using standardized naming convention
    bucket = os.getenv('GLUE_S3_BUCKET') or os.getenv('S3_BUCKET')
    prefix = os.getenv('GLUE_S3_PREFIX', 'scripts')
    # Use standardized filename: database.table.py
    s3_path = f"s3://{bucket}/{prefix}/{database}.{table}.py"
    print(f"  S3 Script Path: {s3_path}")
    
    try:
        params = build_job_params(config, s3_path)
        
        # Debug: Check if Connections key exists
        if 'Connections' in params:
            print(f"  WARNING: Connections found in params: {params['Connections']}")
            # Remove if empty
            if not params['Connections'].get('Connections'):
                print(f"  Removing empty Connections from params")
                del params['Connections']
        
        existing_job = get_job_info(glue_client, job_name)
        
        if existing_job:
            if needs_update(existing_job, params):
                glue_client.update_job(JobName=job_name, JobUpdate=params)
                print(f"  Updated job")
            else:
                print(f"  Job exists, no update needed")
        else:
            glue_client.create_job(
                Name=job_name,
                Tags=config['job_properties'].get('tags', {}),
                **params
            )
            print(f"  Created job")
        
        return True
    except Exception as e:
        print(f"  Deployment failed: {e}")
        return False


def upload_queue_to_s3(queue):
    """Upload queue to S3."""
    try:
        bucket = os.getenv('GLUE_S3_BUCKET') or os.getenv('S3_BUCKET')
        prefix = os.getenv('GLUE_S3_PREFIX', 'scripts')
        env = os.getenv('ENVIRONMENT', 'PRD')
        
        if not bucket:
            return False
        
        s3 = boto3.client('s3')
        key = f"{prefix}/.deployment-queue/{env}-queue.json"
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=json.dumps(queue, indent=2),
            ContentType='application/json'
        )
        print(f"Queue uploaded to S3")
        return True
    except Exception as e:
        print(f"Queue upload failed: {e}")
        return False


def main():
    print("="*60)
    print("DEPLOY GLUE JOBS")
    print("="*60)
    print(f"Environment: {os.getenv('ENVIRONMENT', 'PRD')}")
    print(f"Region: {os.getenv('AWS_REGION', 'ap-southeast-3')}")
    
    # Load queue
    if not os.path.exists('deployment-queue.json'):
        print("\nNo deployment queue found")
        return 0
    
    with open('deployment-queue.json', 'r') as f:
        queue = json.load(f)
    
    jobs = queue.get('jobs', {})
    if not jobs:
        print("\nNo jobs to deploy")
        return 0
    
    print(f"\nJobs to deploy: {len(jobs)}")
    
    # Create Glue client
    glue = boto3.client('glue', region_name=os.getenv('AWS_REGION', 'ap-southeast-3'))
    
    # Deploy each job
    results = {}
    deleted_count = 0
    for job_key in list(jobs.keys()):
        database, table = job_key.split('/')
        success = deploy_job(glue, database, table)
        
        # Remove from queue if successful or deleted
        if success == 'deleted':
            del queue['jobs'][job_key]
            deleted_count += 1
            results[job_key] = True  # Count as success for summary
        elif success:
            del queue['jobs'][job_key]
            results[job_key] = success
        else:
            results[job_key] = success
    
    # Save queue
    with open('deployment-queue.json', 'w') as f:
        json.dump(queue, f, indent=2)
    
    # Upload to S3
    print(f"\n[Uploading queue to S3]")
    upload_queue_to_s3(queue)
    
    # Summary
    succeeded = sum(results.values())
    failed = len(results) - succeeded
    
    print(f"\n{'='*60}")
    print(f"SUMMARY: {succeeded} succeeded, {failed} failed")
    if deleted_count > 0:
        print(f"         {deleted_count} deleted (skipped)")
    print("="*60)
    
    if failed:
        print("Failed jobs (kept in queue for next run):")
        for job, success in results.items():
            if not success:
                print(f"  - {job}")
        print(f"\nQueue saved with {len(queue['jobs'])} pending job(s)")
        return 1
    
    print("All jobs deployed successfully")
    if deleted_count > 0:
        print(f"Deleted jobs skipped: {deleted_count}")
    print("Queue is now empty")
    return 0


if __name__ == "__main__":
    exit(main())
