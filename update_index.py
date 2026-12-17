import argparse
import os
import sys

from fetch_grants import APIFY_ACTOR_URL, PASTLIGHT_URL, fetch_grants, fmt_usd


def build_live_index(limit=30):
    result = fetch_grants(
        statuses=["posted", "forecasted"],
        fetch_details=True,
        limit=limit,
    )
    s = result["summary"]
    records = result["records"]

    lines = [
        "# Live US Federal Grants & SBIR Funding Index (Grants.gov)",
        "",
        "Automatically refreshed daily at **08:05 UTC** directly from official `api.grants.gov/v1/api/search2` + `api.grants.gov/v1/api/fetchOpportunity` APIs (zero API keys, zero HTML scraping).",
        "",
        f"- **Last Refreshed (UTC)**: `{s['queried_at_utc']}`",
        f"- **Active Upstream Opportunities**: `{s['total_matching_upstream']}`",
        f"- **Snapshot Coverage**: `{s['returned_records']}` top opportunities (`{s['posted_count']}` posted, `{s['forecasted_count']}` forecasted)",
        f"- **High Priority**: `{s['high_priority_count']}` | **Mega Grants (>= $1M ceiling or >= $5M pool)**: `{s['mega_grant_count']}`",
        f"- **Small Business Eligible**: `{s['small_business_eligible_count']}` | **No Cost Sharing**: `{s['no_cost_sharing_count']}`",
        f"- **Combined Estimated Funding Pool (Top {s['returned_records']})**: `{fmt_usd(s['total_estimated_funding_usd'])}`",
        "",
        f"> Need agency/keyword filtering, hosted cron runs, MCP tool calls, or automated Slack/CRM webhook pipelines? Run the hosted Apify Actor: **[{APIFY_ACTOR_URL}]({APIFY_ACTOR_URL})**",
        "",
        "## Latest Open & Forecasted Federal Grants",
        "",
        "| Priority | Status | Agency | Opportunity & Title | Award Ceiling | Total Pool | Close Date | Days Left | Small Biz | Cost Share | Contact | SHA-256 (12) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    for r in records:
        safe_title = r["title"].replace("|", "/").replace("\n", " ")[:68]
        opp_link = f"[{r['opportunity_number']}]({r['opportunity_url']}) — {safe_title}"
        days_str = str(r["days_until_close"]) if r["days_until_close"] is not None else "n/a"
        sb_str = "Yes" if r["small_business_eligible"] else "No"
        if r["cost_sharing_required"] is False:
            cs_str = "None"
        elif r["cost_sharing_required"] is True:
            cs_str = "Required"
        else:
            cs_str = "n/a"
        contact = r["contact_email"] or r["contact_name"] or "n/a"
        contact = contact.replace("|", "/")[:36]
        lines.append(
            f"| `{r['priority']}` | `{r['status']}` | `{r['agency_code'] or 'n/a'}` | {opp_link} | {fmt_usd(r['award_ceiling_usd'])} | {fmt_usd(r['estimated_funding_usd'])} | `{r['close_date'] or 'n/a'}` | `{days_str}` | {sb_str} | {cs_str} | `{contact}` | `{r['snapshot_sha256'][:12]}` |"
        )

    lines.extend(
        [
            "",
            "## Priority Signal Definitions",
            "",
            "- `MEGA_GRANT`: Single award ceiling >= $1M or total program estimated funding >= $5M.",
            "- `URGENT_DEADLINE`: Active deadline closing within 30 days.",
            "- `NO_COST_SHARING`: No matching-funds / cost-sharing requirement.",
            "- `SMALL_BUSINESS_ELIGIBLE`: Eligible applicant list includes small businesses, for-profit organizations, or unrestricted applicants.",
            "- `NEWLY_POSTED`: Opened within the past 14 days.",
            "",
            "---",
            f"Hosted API & n8n Actor: {APIFY_ACTOR_URL} | Past Light: {PASTLIGHT_URL}",
        ]
    )
    return "\n".join(lines) + "\n"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="update_index.py",
        description="Regenerate LIVE-FEDERAL-GRANTS.md from official Grants.gov v1 APIs.",
    )
    parser.add_argument("--output", default="LIVE-FEDERAL-GRANTS.md")
    parser.add_argument("--limit", type=int, default=30)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    content = build_live_index(limit=args.limit)
    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(content)
    sys.stdout.write(f"Wrote {args.output} ({len(content)} bytes)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
