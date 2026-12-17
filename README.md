# US Federal Grants & SBIR Funding Radar — Open-Source CLI, Daily Live Index & n8n Workflow

Track **live US federal grants, SBIR/STTR non-dilutive startup funding, university research grants, and nonprofit cooperative agreements** directly from the official **Grants.gov v1 JSON APIs** (`api.grants.gov/v1/api/search2` + `api.grants.gov/v1/api/fetchOpportunity`) — **zero API keys, zero HTML scraping, zero dependencies**.

- **Daily Auto-Updated Live Index**: Browse [`LIVE-FEDERAL-GRANTS.md`](./LIVE-FEDERAL-GRANTS.md) (refreshed daily at `08:05 UTC` via GitHub Actions).
- **Hosted Cloud API / MCP / Scheduled Runs**: **[US Federal Grants & SBIR Funding Radar on Apify](https://apify.com/zhengheee/us-grants-funding-diff)**
- **Built by**: [Past Light](https://pastlight.dev/)

## Why Join `search2` + `fetchOpportunity`?

The raw Grants.gov search feed omits financial ceilings, total funding pools, cost-sharing requirements, applicant eligibility, and grantor contact emails. This starter automatically hydrates both `synopsis` (open `posted` grants) and `forecast` (`forecasted` upcoming grants) so grant writers, deep-tech startups, research universities, and GovCon BD teams immediately get:

- `award_ceiling_usd`, `award_floor_usd`, `estimated_funding_usd`, `expected_awards`
- `cost_sharing_required` (`true` / `false` / `null`) and `small_business_eligible` (`true` / `false`)
- `days_until_close`, `eligible_applicants`, `funding_categories`, `cfda_numbers`
- `contact_name`, `contact_email`, `contact_phone`, and canonical `opportunity_url`
- Priority scoring (`HIGH` / `MEDIUM` / `LOW`), signal flags (`MEGA_GRANT`, `URGENT_DEADLINE`, `NO_COST_SHARING`, `SMALL_BUSINESS_ELIGIBLE`, `NEWLY_POSTED`), and deterministic `snapshot_sha256` diff fingerprints.

## Quick Start (Zero-Dependency Python 3 CLI)

```bash
python fetch_grants.py --limit 20
```

Filter for small-business-eligible grants with no cost sharing and at least $500K funding ceiling:

```bash
python fetch_grants.py --small-business --no-cost-sharing --min-ceiling 500000 --json
```

Filter specific federal agencies (`HHS`, `NSF`, `DOD`, `DOE`, `USDA`) or keywords (`SBIR`, `cybersecurity`, `AI`, `biotech`):

```bash
python fetch_grants.py --agencies HHS,NSF,DOE --keyword "AI" --limit 25 --out grants-brief.md
```

## Sample JSON Output

```json
{
  "opportunity_id": "363533",
  "opportunity_number": "USDA-NIFA-SBIR-011510",
  "status": "posted",
  "priority": "HIGH",
  "signal_flags": ["OPEN_NOW", "NO_COST_SHARING", "SMALL_BUSINESS_ELIGIBLE", "NEWLY_POSTED"],
  "title": "Small Business Innovation Research and Small Business Technology Transfer Programs Phase I",
  "agency_code": "USDA-NIFA",
  "agency_name": "National Institute of Food and Agriculture",
  "open_date": "2026-12-10",
  "close_date": "2027-02-18",
  "days_until_close": 63,
  "award_ceiling_usd": 175000,
  "estimated_funding_usd": 12500000,
  "cost_sharing_required": false,
  "small_business_eligible": true,
  "contact_email": "sbir@usda.gov",
  "opportunity_url": "https://www.grants.gov/search-results-detail/363533",
  "snapshot_sha256": "a4f9..."
}
```

## Import the 5-Node n8n Alert Workflow

1. Open your n8n workspace -> **Workflows** -> **Import from File** -> select [`n8n-grants-funding-alert.json`](./n8n-grants-funding-alert.json).
2. Configure two environment variables in n8n:
   - `APIFY_API_TOKEN`: your Apify personal token (calls `zhengheee~us-grants-funding-diff`).
   - `ALERT_WEBHOOK_URL`: Slack Incoming Webhook, Discord, Teams, or custom CRM endpoint.
3. Adjust the JSON body inside **Run Apify Federal Grants Diff** (for example `agencies`, `keyword`, `minAwardCeiling`, `onlySmallBusinessEligible`, `onlyNoCostSharing`).
4. Activate the workflow for automated daily `HIGH`-priority federal grant alerts with SHA-256 diff hashes.

## Pair With Post-Award Federal Contracts

Track **pre-award non-dilutive grants** with this repo (`zhengheee/us-grants-funding-diff`) and pair it with **[US Federal Contract Awards & Recompete Radar](https://apify.com/zhengheee/us-govcon-awards-diff)** for post-award federal contracting intelligence.

## License

MIT — see [LICENSE](./LICENSE).
