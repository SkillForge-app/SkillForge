# Backend review configuration

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| APP_ENV | development | Set to production in production deployments |
| BENCHMARK_JOB_TIMEOUT_SECONDS | 1800 | Benchmark execution timeout |
| PACKAGE_STORAGE_ENABLED | false | Enable object storage |
| S3_ENDPOINT | Required when enabled | Internal storage endpoint |
| S3_ACCESS_KEY | Required when enabled | Storage access credential |
| S3_SECRET_KEY | Required when enabled | Storage secret credential |
| S3_REGION | us-east-1 | Storage region |
| S3_PUBLIC_ENDPOINT | Optional | Public presigned URL endpoint |

Production deployments must use HTTPS for the effective
download endpoint. Internal storage may use HTTP on a
trusted private network.

## Package storage contract

- Bucket: skillforge-packages.
- Maximum package size: 20 MiB.
- Download URL expiration: up to 900 seconds.
- Existing compilation object keys remain unchanged.
- Published skill keys and retention require agreement
  with Data Engineering and DevOps.

## AI integration

The evaluation adapter loads AI modules lazily without
modifying sys.path.

AI must be installed or provided through an explicit
PYTHONPATH configuration.

Dataset releases are resolved from the evaluation package.
Deployment images must include the required dataset files.

Custom dataset paths supplied through job configuration
are rejected.

The benchmark timeout of 1800 seconds is provisional
until performance validation with DevOps.

Design and benchmark jobs do not automatically repeat
paid AI execution after failure.
