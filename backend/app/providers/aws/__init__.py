"""AWS EC2, Security Group, and Lambda provider package."""

from app.core.config import get_aws_region, is_aws_configured
from app.providers.aws.adapter import (
    AwsNotConfiguredError,
    AwsProvider,
    AwsTransport,
    Boto3AwsTransport,
)


def build_aws_provider() -> AwsProvider:
    """Construct the configured AwsProvider (unconfigured until AWS creds/profile exist)."""
    region = get_aws_region()
    if is_aws_configured():
        return AwsProvider(transport=Boto3AwsTransport(region=region), region=region)
    return AwsProvider(transport=None, region=region)


__all__ = [
    "AwsNotConfiguredError",
    "AwsProvider",
    "AwsTransport",
    "Boto3AwsTransport",
    "build_aws_provider",
]
