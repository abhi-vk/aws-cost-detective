"""Turn findings into a Markdown report (for people) and JSON (for machines)."""

import json
from dataclasses import asdict
from datetime import datetime, timezone

from .scanners import Finding

CHECK_TITLES = {
    "unattached_ebs": "Unattached EBS volumes",
    "unused_eip": "Unused Elastic IPs",
    "old_snapshot": "Snapshots older than 90 days",
    "stopped_instance": "Stopped instances (volumes still billed)",
    "idle_ec2": "Idle EC2 instances (CPU < 5% for 7 days)",
}


def total_monthly(findings: list[Finding]) -> float:
    return round(sum(f.monthly_cost or 0 for f in findings), 2)


def to_markdown(findings: list[Finding], summary: str, account: str, region: str) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# AWS Cost Detective report",
        "",
        f"Account `{account}` · region `{region}` · {now}",
        "",
        f"**{len(findings)} finding(s) · estimated waste ${total_monthly(findings):.2f}/month**",
        "",
        "## Summary",
        "",
        summary,
        "",
    ]
    for check, title in CHECK_TITLES.items():
        group = [f for f in findings if f.check == check]
        if not group:
            continue
        lines += [f"## {title}", "", "| Resource | Detail | $/month | Fix |", "|---|---|---|---|"]
        for f in group:
            cost = f"{f.monthly_cost:.2f}" if f.monthly_cost is not None else "unknown"
            lines.append(f"| `{f.resource_id}` | {f.detail} | {cost} | {f.fix} |")
        lines.append("")
    lines.append("_Costs are estimates from on-demand list prices. Nothing was changed: this tool is read-only._")
    return "\n".join(lines) + "\n"


def to_json(findings: list[Finding]) -> str:
    return json.dumps(
        {"total_monthly_usd": total_monthly(findings), "findings": [asdict(f) for f in findings]},
        indent=2,
    )
