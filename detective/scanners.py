"""The checks. Each one takes boto3 clients and returns a list of Findings.

Everything here is READ-ONLY (Describe*/Get* calls). The tool never deletes or
changes anything; it reports and a human decides.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import pricing


@dataclass
class Finding:
    check: str               # which check found it, e.g. "unattached_ebs"
    resource_id: str         # vol-..., eipalloc-..., i-..., snap-...
    detail: str              # one human-readable line
    monthly_cost: float | None  # estimated USD/month, None if unknown
    fix: str                 # what to do about it


def _name(tags) -> str:
    for tag in tags or []:
        if tag["Key"] == "Name":
            return f" ({tag['Value']})"
    return ""


def unattached_volumes(ec2) -> list[Finding]:
    """EBS volumes in 'available' state: attached to nothing, still billed."""
    findings = []
    pages = ec2.get_paginator("describe_volumes").paginate(
        Filters=[{"Name": "status", "Values": ["available"]}]
    )
    for page in pages:
        for v in page["Volumes"]:
            findings.append(Finding(
                check="unattached_ebs",
                resource_id=v["VolumeId"] + _name(v.get("Tags")),
                detail=f"{v['Size']} GB {v['VolumeType']}, not attached to any instance",
                monthly_cost=pricing.ebs_monthly(v["VolumeType"], v["Size"]),
                fix="Snapshot it if the data matters, then delete the volume.",
            ))
    return findings


def unused_elastic_ips(ec2) -> list[Finding]:
    """Elastic IPs with no association: $3.65/month each for nothing."""
    findings = []
    for a in ec2.describe_addresses()["Addresses"]:
        if "AssociationId" not in a:
            findings.append(Finding(
                check="unused_eip",
                resource_id=a.get("AllocationId", a["PublicIp"]) + _name(a.get("Tags")),
                detail=f"Elastic IP {a['PublicIp']} is not associated with anything",
                monthly_cost=pricing.eip_monthly(),
                fix="Release the address if nothing needs this fixed IP.",
            ))
    return findings


def _snapshots_used_by_own_amis(ec2) -> set[str]:
    """Snapshots behind this account's AMIs. Deleting one would break the AMI."""
    used = set()
    for image in ec2.describe_images(Owners=["self"])["Images"]:
        for m in image.get("BlockDeviceMappings", []):
            if "Ebs" in m and "SnapshotId" in m["Ebs"]:
                used.add(m["Ebs"]["SnapshotId"])
    return used


def old_snapshots(ec2, days: int = 90, now: datetime | None = None) -> list[Finding]:
    """Snapshots this account owns that are older than `days` and not behind an AMI."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    in_use = _snapshots_used_by_own_amis(ec2)
    findings = []
    pages = ec2.get_paginator("describe_snapshots").paginate(OwnerIds=["self"])
    for page in pages:
        for s in page["Snapshots"]:
            if s["StartTime"] < cutoff and s["SnapshotId"] not in in_use:
                age = (now - s["StartTime"]).days
                findings.append(Finding(
                    check="old_snapshot",
                    resource_id=s["SnapshotId"] + _name(s.get("Tags")),
                    detail=f"{s['VolumeSize']} GB, {age} days old",
                    monthly_cost=pricing.snapshot_monthly(s["VolumeSize"]),
                    fix="Delete it if no backup policy needs it, or move it to the archive tier.",
                ))
    return findings


def stopped_instances(ec2) -> list[Finding]:
    """Stopped instances: no compute charge, but their EBS volumes still bill."""
    findings = []
    pages = ec2.get_paginator("describe_instances").paginate(
        Filters=[{"Name": "instance-state-name", "Values": ["stopped"]}]
    )
    for page in pages:
        for r in page["Reservations"]:
            for i in r["Instances"]:
                vol_ids = [m["Ebs"]["VolumeId"] for m in i.get("BlockDeviceMappings", []) if "Ebs" in m]
                cost = 0.0
                if vol_ids:
                    for v in ec2.describe_volumes(VolumeIds=vol_ids)["Volumes"]:
                        cost += pricing.ebs_monthly(v["VolumeType"], v["Size"])
                findings.append(Finding(
                    check="stopped_instance",
                    resource_id=i["InstanceId"] + _name(i.get("Tags")),
                    detail=f"{i['InstanceType']} stopped, {len(vol_ids)} EBS volume(s) still billed",
                    monthly_cost=round(cost, 2),
                    fix="Terminate it if it's no longer needed (snapshot the volumes first).",
                ))
    return findings


def idle_instances(ec2, cloudwatch, days: int = 7, cpu_threshold: float = 5.0,
                   now: datetime | None = None) -> list[Finding]:
    """Running instances whose average CPU stayed under the threshold for `days`.

    No CloudWatch data (e.g. a brand-new instance) means "not enough evidence",
    so the instance is skipped rather than reported.
    """
    now = now or datetime.now(timezone.utc)
    findings = []
    pages = ec2.get_paginator("describe_instances").paginate(
        Filters=[{"Name": "instance-state-name", "Values": ["running"]}]
    )
    for page in pages:
        for r in page["Reservations"]:
            for i in r["Instances"]:
                stats = cloudwatch.get_metric_statistics(
                    Namespace="AWS/EC2",
                    MetricName="CPUUtilization",
                    Dimensions=[{"Name": "InstanceId", "Value": i["InstanceId"]}],
                    StartTime=now - timedelta(days=days),
                    EndTime=now,
                    Period=86400,  # one data point per day
                    Statistics=["Average", "Maximum"],
                )["Datapoints"]
                if not stats:
                    continue
                avg = sum(p["Average"] for p in stats) / len(stats)
                peak = max(p["Maximum"] for p in stats)
                if avg < cpu_threshold:
                    findings.append(Finding(
                        check="idle_ec2",
                        resource_id=i["InstanceId"] + _name(i.get("Tags")),
                        detail=f"{i['InstanceType']} running, CPU avg {avg:.1f}% / peak {peak:.1f}% over {days} days",
                        monthly_cost=pricing.ec2_monthly(i["InstanceType"]),
                        fix="Stop or downsize it (e.g. a smaller or burstable type), or schedule it off-hours.",
                    ))
    return findings


def run_all(ec2, cloudwatch) -> list[Finding]:
    return (
        unattached_volumes(ec2)
        + unused_elastic_ips(ec2)
        + old_snapshots(ec2)
        + stopped_instances(ec2)
        + idle_instances(ec2, cloudwatch)
    )
