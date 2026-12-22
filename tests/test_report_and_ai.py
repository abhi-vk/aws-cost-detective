from detective import ai, report
from detective.scanners import Finding

FINDINGS = [
    Finding("unattached_ebs", "vol-1", "100 GB gp3", 9.6, "delete"),
    Finding("unused_eip", "eipalloc-1", "1.2.3.4", 3.65, "release"),
    Finding("idle_ec2", "i-1", "c9.huge", None, "downsize"),  # unknown price
]


def test_total_ignores_unknown_prices():
    assert report.total_monthly(FINDINGS) == 13.25


def test_markdown_has_total_and_sections():
    md = report.to_markdown(FINDINGS, "summary text", "123456789012", "ap-southeast-2")
    assert "$13.25/month" in md
    assert "## Unattached EBS volumes" in md
    assert "| unknown |" in md


def test_rule_based_summary_ranks_biggest_saving_first():
    text = ai.rule_based_summary(FINDINGS)
    assert text.index("Unattached EBS") < text.index("Unused Elastic IPs")


def test_no_key_means_rule_based(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    _, source = ai.summarize(FINDINGS)
    assert source == "rule-based"


def test_llm_failure_falls_back(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9")  # nothing listens here
    text, source = ai.summarize(FINDINGS)
    assert source == "rule-based"
    assert "AI summary unavailable" in text


def test_prompt_never_contains_resource_ids():
    prompt = ai._prompt(FINDINGS)
    assert "vol-1" not in prompt and "eipalloc-1" not in prompt
