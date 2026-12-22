"""Scanner tests against moto: a fake AWS that runs in memory. No real account, no cost."""

from datetime import datetime, timedelta, timezone

import boto3
import pytest
from moto import mock_aws

from detective import scanners

REGION = "ap-southeast-2"


@pytest.fixture
def aws(monkeypatch):
    # Fake credentials, so a mistake can never reach a real account.
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(k, "testing")
    with mock_aws():
        yield boto3.client("ec2", region_name=REGION), boto3.client("cloudwatch", region_name=REGION)


def _instance(ec2):
    ami = ec2.describe_images()["Images"][0]["ImageId"]
    return ec2.run_instances(ImageId=ami, InstanceType="t3.micro", MinCount=1, MaxCount=1)["Instances"][0]["InstanceId"]


def test_unattached_volume_is_found_with_cost(aws):
    ec2, _ = aws
    ec2.create_volume(AvailabilityZone=f"{REGION}a", Size=100, VolumeType="gp3")

    found = scanners.unattached_volumes(ec2)

    assert len(found) == 1
    assert found[0].monthly_cost == 9.6  # 100 GB x $0.096


def test_attached_volume_is_not_reported(aws):
    ec2, _ = aws
    iid = _instance(ec2)  # its root volume is attached ("in-use")

    assert scanners.unattached_volumes(ec2) == []
    assert iid


def test_only_unassociated_elastic_ip_is_reported(aws):
    ec2, _ = aws
    used = ec2.allocate_address(Domain="vpc")
    ec2.associate_address(AllocationId=used["AllocationId"], InstanceId=_instance(ec2))
    unused = ec2.allocate_address(Domain="vpc")

    found = scanners.unused_elastic_ips(ec2)

    assert [f.resource_id for f in found] == [unused["AllocationId"]]
    assert found[0].monthly_cost == 3.65  # $0.005/hour x 730


def test_snapshot_older_than_90_days_is_reported(aws):
    ec2, _ = aws
    vol = ec2.create_volume(AvailabilityZone=f"{REGION}a", Size=50)
    snap = ec2.create_snapshot(VolumeId=vol["VolumeId"])["SnapshotId"]

    # Pretend "now" is 100 days later instead of waiting 100 days.
    later = datetime.now(timezone.utc) + timedelta(days=100)

    # moto pre-loads public AMI snapshots and (unlike real AWS) returns them for
    # OwnerIds=["self"], so look only at the snapshot this test made.
    def ids(found):
        return {f.resource_id for f in found}

    assert snap in ids(scanners.old_snapshots(ec2, now=later))
    assert snap not in ids(scanners.old_snapshots(ec2))  # brand new: not reported today


def test_snapshot_behind_own_ami_is_not_reported(aws):
    ec2, _ = aws
    image = ec2.create_image(InstanceId=_instance(ec2), Name="my-ami")["ImageId"]
    ami_snaps = {
        m["Ebs"]["SnapshotId"]
        for m in ec2.describe_images(ImageIds=[image])["Images"][0]["BlockDeviceMappings"]
        if "Ebs" in m
    }
    later = datetime.now(timezone.utc) + timedelta(days=100)

    reported = {f.resource_id for f in scanners.old_snapshots(ec2, now=later)}

    assert ami_snaps and not (ami_snaps & reported)


def test_stopped_instance_counts_its_volume_cost(aws):
    ec2, _ = aws
    iid = _instance(ec2)
    ec2.stop_instances(InstanceIds=[iid])

    found = scanners.stopped_instances(ec2)

    assert len(found) == 1 and found[0].resource_id == iid
    assert found[0].monthly_cost > 0


def test_idle_instance_is_reported_busy_one_is_not(aws):
    ec2, cw = aws
    idle, busy = _instance(ec2), _instance(ec2)
    now = datetime.now(timezone.utc)
    for iid, cpu in ((idle, 1.0), (busy, 60.0)):
        cw.put_metric_data(Namespace="AWS/EC2", MetricData=[{
            "MetricName": "CPUUtilization",
            "Dimensions": [{"Name": "InstanceId", "Value": iid}],
            "Timestamp": now - timedelta(days=1),
            "Value": cpu,
        }])

    found = scanners.idle_instances(ec2, cw, now=now)

    assert [f.resource_id for f in found] == [idle]


def test_instance_without_metrics_is_skipped(aws):
    ec2, cw = aws
    _instance(ec2)

    assert scanners.idle_instances(ec2, cw) == []  # no data = no evidence
