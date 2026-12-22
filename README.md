# AWS Cost Detective

An AI-assisted AWS waste scanner. It finds idle and orphaned resources, puts a $/month estimate on each one, and writes a plain-English summary of what to fix first. It runs every week in GitHub Actions with **read-only** AWS access through OIDC, so no AWS keys are stored anywhere.

> Inspired by Abhishek Veeramalla's **AI Cloud Cost Detective** (Azure). This is my own rebuild for AWS: a CLI and scheduled scan rather than a web app, with read-only OIDC access, tests against a mocked AWS, and a hardened container.

## What it checks

| Check | Why it's waste | How it's detected |
|---|---|---|
| Unattached EBS volumes | Billed per GB even when attached to nothing | `describe_volumes`, status `available` |
| Unused Elastic IPs | Every public IPv4 costs $0.005/hour (about $3.65/month) | `describe_addresses` with no association |
| Old snapshots | Kept long after anyone needs them | Owned by the account, older than 90 days, **not** behind one of its AMIs |
| Stopped instances | No compute charge, but their volumes still bill | `describe_instances`, state `stopped` |
| Idle EC2 | Paying for compute nobody uses | CloudWatch average CPU < 5% over 7 days (no data = skipped, not guessed) |

Costs come from a small on-demand price table for ap-southeast-2 ([detective/pricing.py](detective/pricing.py)). I didn't use the Cost Explorer API: it charges $0.01 per call and shows past spend, while this tool estimates what idle resources will keep costing.

## Architecture

```
GitHub Actions (weekly cron / Run workflow)
   │ OIDC token (sub = this repo, main branch only)
   ▼
AWS STS ──► role cost-detective-readonly (Describe* + GetMetricStatistics only)
   │
   ▼
python -m detective
   ├─ scanners.py  read-only boto3 calls: EC2, EBS, EIP, snapshots, CloudWatch
   ├─ pricing.py   $/month estimate per finding
   ├─ ai.py        summary from an LLM (default Groq gpt-oss-120b; any OpenAI-compatible API)
   │               └─ no key / API down → rule-based summary, the report still works
   └─ report.py    report.md + report.json
   ▼
Job summary on the run page + report artifact (kept 30 days)
```

## Design decisions

| Decision | Why |
|---|---|
| **Read-only, never deletes** | Deleting a volume or snapshot can't be undone. The tool reports; a human decides |
| **OIDC, no stored keys** | Credentials last 1 hour. The role trusts only this repo's `main`, matched on immutable owner/repo IDs |
| **Least privilege** | 6 read actions, nothing else. They need `Resource: "*"` because Describe calls don't support resource-level permissions |
| **LLM is optional** | Any failure (no key, quota, network) falls back to a deterministic summary. A broken AI never breaks the report |
| **Privacy** | Only check names, details and costs go to the LLM. Resource IDs and the account ID never leave the runner |
| **Snapshots behind AMIs are skipped** | Deleting one would break the AMI, so it isn't waste |
| **Tested without AWS** | [moto](https://github.com/getmoto/moto) fakes EC2 and CloudWatch in memory: 17 tests, no account, no cost |

## CI/CD

- **ci.yml** (every PR and merge): `pytest` → build the image → **Trivy** scan, failing on fixable HIGH/CRITICAL (action pinned to a commit SHA).
- **scan.yml** (Mondays 09:00 IST, or the Run workflow button): OIDC → scan → report in the job summary and as an artifact.

The container is multi-stage, runs as a non-root user (uid 10001) and is **229 MB**.

## Measured (22 Dec 2026)

| | Result |
|---|---|
| Image size vs a naive build (`python:3.12`, single stage, root) | **1.7 GB → 229 MB (−87%)** |
| Scan time, real account, 5 checks | **about 5 s** (3 runs: 5.6 / 4.7 / 4.6 s) |
| Tests | **17**, all against mocked AWS, no credentials |
| IAM permissions the scan needs | **6 read-only actions**, 0 write |
| AWS keys stored in GitHub | **0** (OIDC, 1-hour credentials) |
| Real-account validation | planted 2 resources, found both **plus 1 forgotten instance**: $4.52/month |

## Run it

```powershell
python -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest                      # 17 tests, no AWS needed
.venv\Scripts\python -m detective --region ap-southeast-2 --json report.json
```

With Docker (uses your local AWS profile, read-only):

```powershell
docker build -t aws-cost-detective .
docker run --rm -v ${HOME}\.aws:/home/detective/.aws:ro -v ${PWD}:/reports aws-cost-detective
```

AI summary (optional): copy `.env.example` to `.env` and fill in `LLM_API_KEY` and `LLM_MODEL` (Groq's free tier needs no card; Hugging Face's free credits now require one). `.env` is gitignored and dockerignored; in CI the key comes from the `LLM_API_KEY` repo secret, which always wins over the file. Any OpenAI-compatible provider works. `--fail-over 50` exits with code 1 when the waste is above $50/month, which can turn the weekly scan into an alert.

The read-only role is in [infra/main.tf](infra/main.tf) (`terraform init && terraform apply`). It reuses the account's existing GitHub OIDC provider.

## Sample report (real scan, 22 Dec 2026)

To test it on a real account, I planted two known pieces of waste (a 1 GB unattached volume and an unused Elastic IP) and ran the scanner. It found both, **plus one I hadn't planted**: a forgotten stopped t3.micro whose volume was still being billed.

```
3 finding(s), estimated waste $4.52/month
```

| Check | Resource | Detail | $/month |
|---|---|---|---|
| Unused Elastic IP | `eipalloc-0ba5… (cost-detective-test)` | not associated with anything | 3.65 |
| Stopped instance | `i-08b6… (Linux_machine)` | t3.micro stopped, 1 EBS volume still billed | 0.77 |
| Unattached EBS | `vol-077e… (cost-detective-test)` | 1 GB gp3, not attached | 0.10 |

Rule-based summary: *"Fix in this order: 1. Unused Elastic IPs ($3.65) 2. Stopped instances ($0.77) 3. Unattached EBS volumes ($0.10)."*

The planted resources were deleted after the scan. The dollar amounts are small because this is a personal learning account; the same checks on a team account with dozens of forgotten volumes and IPs add up fast.
