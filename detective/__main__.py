"""Command line: python -m detective --region ap-southeast-2"""

import argparse
import sys

import boto3

from . import ai, dotenv, report, scanners


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Find idle and orphaned AWS resources and estimate their cost.")
    p.add_argument("--region", default="ap-southeast-2")
    p.add_argument("--output", default="report.md", help="Markdown report path")
    p.add_argument("--json", dest="json_path", help="also write findings as JSON")
    p.add_argument("--fail-over", type=float, metavar="USD",
                   help="exit 1 if estimated waste is above this many $/month (for CI alerts)")
    args = p.parse_args(argv)
    dotenv.load()  # local .env, if there is one

    session = boto3.Session(region_name=args.region)
    account = session.client("sts").get_caller_identity()["Account"]
    findings = scanners.run_all(session.client("ec2"), session.client("cloudwatch"))

    summary, source = ai.summarize(findings)
    md = report.to_markdown(findings, f"{summary}\n\n_Summary: {source}_", account, args.region)
    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(md)
    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as fh:
            fh.write(report.to_json(findings))

    total = report.total_monthly(findings)
    print(f"{len(findings)} finding(s), estimated waste ${total:.2f}/month -> {args.output}")
    if args.fail_over is not None and total > args.fail_over:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
