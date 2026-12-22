"""Approximate monthly prices, used to put a $ figure on each finding.

Why a price table and not the Cost Explorer API? Cost Explorer charges $0.01
per call and only shows past spend; we want "what will this cost if left
running", which list prices answer for free. Figures are on-demand list prices
for ap-southeast-2 (Sydney), USD, checked Dec 2026. They are estimates: check
the AWS pricing page before quoting them as exact.
"""

HOURS_PER_MONTH = 730  # AWS bills a "month" as 730 hours

# EBS volume storage, $ per GB-month
EBS_GB_MONTH = {
    "gp3": 0.096,
    "gp2": 0.12,
    "io1": 0.138,
    "io2": 0.138,
    "st1": 0.054,
    "sc1": 0.018,
    "standard": 0.08,
}

# EBS snapshot storage (standard tier), $ per GB-month.
# Snapshots are incremental, so the volume size is an upper bound.
SNAPSHOT_GB_MONTH = 0.055

# Every public IPv4 address costs $0.005/hour since Feb 2024. An Elastic IP
# that isn't attached to anything is pure waste.
PUBLIC_IPV4_HOUR = 0.005

# EC2 on-demand Linux, $ per hour (common small types only)
EC2_HOUR = {
    "t2.micro": 0.0146,
    "t3.micro": 0.0132,
    "t3.small": 0.0264,
    "t3.medium": 0.0528,
    "t3.large": 0.1056,
    "m5.large": 0.12,
    "c5.large": 0.111,
    "c7i-flex.large": 0.1067,
}


def ebs_monthly(volume_type: str, size_gb: int) -> float:
    return round(EBS_GB_MONTH.get(volume_type, EBS_GB_MONTH["gp3"]) * size_gb, 2)


def snapshot_monthly(size_gb: int) -> float:
    return round(SNAPSHOT_GB_MONTH * size_gb, 2)


def eip_monthly() -> float:
    return round(PUBLIC_IPV4_HOUR * HOURS_PER_MONTH, 2)


def ec2_monthly(instance_type: str) -> float | None:
    """None when the type isn't in the table (the report then says 'unknown')."""
    hourly = EC2_HOUR.get(instance_type)
    return round(hourly * HOURS_PER_MONTH, 2) if hourly is not None else None
