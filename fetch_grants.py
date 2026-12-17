import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

GRANTS_SEARCH_URL = "https://api.grants.gov/v1/api/search2"
GRANTS_DETAIL_URL = "https://api.grants.gov/v1/api/fetchOpportunity"
GRANTS_WEB_BASE = "https://www.grants.gov/search-results-detail"
USER_AGENT = "PastLight-FederalGrantsCLI/1.0 (+https://pastlight.dev/)"
APIFY_ACTOR_URL = "https://apify.com/zhengheee/us-grants-funding-diff"
PASTLIGHT_URL = "https://pastlight.dev/"

PRIORITY_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}


def clean_text(val):
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def strip_html(val):
    if not val:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(val))
    return clean_text(html.unescape(text))


def normalize_us_date(raw):
    s = clean_text(raw)
    if not s:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:10]
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def compute_days_until(iso_date, now_dt=None):
    if not iso_date or not re.match(r"^\d{4}-\d{2}-\d{2}$", iso_date):
        return None
    if now_dt is None:
        now_dt = datetime.now(timezone.utc)
    today = datetime(now_dt.year, now_dt.month, now_dt.day, tzinfo=timezone.utc)
    try:
        target = datetime.strptime(iso_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return int((target - today).days)


def parse_usd(raw):
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if raw > 0 else None
    cleaned = re.sub(r"[$,\s]", "", str(raw)).strip()
    if not cleaned or cleaned.lower() == "none":
        return None
    try:
        num = float(cleaned)
    except ValueError:
        return None
    return num if num > 0 else None


def parse_int_or_none(raw):
    num = parse_usd(raw)
    return int(num) if num is not None else None


def compute_snapshot_sha256(record):
    canonical = {
        "opportunity_id": record["opportunity_id"],
        "opportunity_number": record["opportunity_number"],
        "status": record["status"],
        "title": record["title"],
        "agency_code": record["agency_code"],
        "open_date": record["open_date"],
        "close_date": record["close_date"],
        "award_ceiling_usd": record["award_ceiling_usd"],
        "estimated_funding_usd": record["estimated_funding_usd"],
        "cost_sharing_required": record["cost_sharing_required"],
        "cfda_numbers": record["cfda_numbers"],
        "contact_email": record["contact_email"],
    }
    encoded = json.dumps(canonical, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def classify_grant(record, now_dt=None):
    if now_dt is None:
        now_dt = datetime.now(timezone.utc)
    flags = []
    if record["status"] == "posted":
        flags.append("OPEN_NOW")
    if record["status"] == "forecasted":
        flags.append("FORECASTED_UPCOMING")

    ceiling = record["award_ceiling_usd"] or 0
    pool = record["estimated_funding_usd"] or 0
    max_money = max(ceiling, pool)
    if (record["award_ceiling_usd"] is not None and record["award_ceiling_usd"] >= 1000000) or max_money >= 5000000:
        flags.append("MEGA_GRANT")
    if record["cost_sharing_required"] is False:
        flags.append("NO_COST_SHARING")
    if record["small_business_eligible"]:
        flags.append("SMALL_BUSINESS_ELIGIBLE")
    if any(re.search(r"nonprofit|higher education", e, re.I) for e in record["eligible_applicants"]):
        flags.append("UNIVERSITY_OR_NONPROFIT_ELIGIBLE")
    days_left = record["days_until_close"]
    if days_left is not None and 0 <= days_left <= 30:
        flags.append("URGENT_DEADLINE")
    if record["open_date"]:
        try:
            open_dt = datetime.strptime(record["open_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if (now_dt - open_dt).days <= 14:
                flags.append("NEWLY_POSTED")
        except ValueError:
            pass

    priority = "LOW"
    if (
        "MEGA_GRANT" in flags
        or ("OPEN_NOW" in flags and "URGENT_DEADLINE" in flags)
        or ("OPEN_NOW" in flags and "SMALL_BUSINESS_ELIGIBLE" in flags and "NO_COST_SHARING" in flags)
    ):
        priority = "HIGH"
    elif "OPEN_NOW" in flags or "SMALL_BUSINESS_ELIGIBLE" in flags or "NO_COST_SHARING" in flags:
        priority = "MEDIUM"
    return priority, flags


def normalize_opportunity(hit, detail_data=None, now_dt=None):
    if not isinstance(hit, dict):
        return None
    opp_id = clean_text(hit.get("id"))
    opp_num = clean_text(hit.get("number")) or opp_id
    if not opp_id:
        return None

    status = clean_text(hit.get("oppStatus")).lower() or "posted"
    block = None
    if isinstance(detail_data, dict):
        block = detail_data.get("synopsis") or detail_data.get("forecast")
    if not isinstance(block, dict):
        block = {}

    open_date = normalize_us_date(
        hit.get("openDate") or block.get("postingDateStr") or block.get("postingDate")
    )
    close_date = normalize_us_date(
        hit.get("closeDate")
        or block.get("responseDateStr")
        or block.get("responseDate")
        or block.get("estApplicationResponseDateStr")
        or block.get("estApplicationResponseDate")
    )
    days_until_close = compute_days_until(close_date, now_dt)

    award_ceiling = parse_usd(block.get("awardCeiling"))
    award_floor = parse_usd(block.get("awardFloor"))
    estimated_funding = parse_usd(block.get("estimatedFunding"))
    expected_awards = parse_int_or_none(block.get("numberOfAwards"))

    cost_sharing = None
    raw_cs = block.get("costSharing")
    if isinstance(raw_cs, bool):
        cost_sharing = raw_cs
    elif isinstance(raw_cs, str):
        tok = raw_cs.strip().lower()
        if tok in ("y", "yes", "true"):
            cost_sharing = True
        elif tok in ("n", "no", "false"):
            cost_sharing = False

    eligible_applicants = []
    seen_app = set()
    for item in block.get("applicantTypes") or []:
        desc = clean_text(item.get("description") if isinstance(item, dict) else item)
        if desc and desc not in seen_app:
            seen_app.add(desc)
            eligible_applicants.append(desc)

    small_business_eligible = any(
        re.search(r"small business|for profit|unrestricted", e, re.I) for e in eligible_applicants
    )

    funding_categories = []
    seen_cat = set()
    for item in block.get("fundingActivityCategories") or []:
        desc = clean_text(item.get("description") if isinstance(item, dict) else item)
        if desc and desc not in seen_cat:
            seen_cat.add(desc)
            funding_categories.append(desc)

    cfda_numbers = []
    seen_cfda = set()
    for item in hit.get("cfdaList") or []:
        c = clean_text(item)
        if c and c not in seen_cfda:
            seen_cfda.add(c)
            cfda_numbers.append(c)

    raw_desc = block.get("synopsisDesc") or block.get("forecastDesc") or ""
    cleaned_summary = strip_html(raw_desc)
    summary_text = cleaned_summary[:600] if cleaned_summary else None

    top_agency = block.get("topAgencyDetails") if isinstance(block.get("topAgencyDetails"), dict) else {}
    agency_name = clean_text(block.get("agencyName") or hit.get("agency") or top_agency.get("agencyName")) or None
    title_raw = (detail_data.get("opportunityTitle") if isinstance(detail_data, dict) else None) or hit.get("title")

    record = {
        "opportunity_id": opp_id,
        "opportunity_number": opp_num,
        "status": status,
        "priority": "LOW",
        "signal_flags": [],
        "title": clean_text(title_raw) or opp_num,
        "agency_code": clean_text(hit.get("agencyCode") or block.get("agencyCode")) or None,
        "agency_name": agency_name,
        "cfda_numbers": cfda_numbers,
        "funding_categories": funding_categories,
        "open_date": open_date,
        "close_date": close_date,
        "days_until_close": days_until_close,
        "award_ceiling_usd": award_ceiling,
        "award_floor_usd": award_floor,
        "estimated_funding_usd": estimated_funding,
        "expected_awards": expected_awards,
        "cost_sharing_required": cost_sharing,
        "small_business_eligible": small_business_eligible,
        "eligible_applicants": eligible_applicants,
        "contact_name": clean_text(block.get("agencyContactName")) or None,
        "contact_email": clean_text(block.get("agencyContactEmail")) or None,
        "contact_phone": clean_text(block.get("agencyContactPhone") or block.get("agencyPhone")) or None,
        "summary_text": summary_text,
        "opportunity_url": f"{GRANTS_WEB_BASE}/{urllib.parse.quote(opp_id, safe='')}",
    }

    priority, flags = classify_grant(record, now_dt)
    record["priority"] = priority
    record["signal_flags"] = flags
    record["snapshot_sha256"] = compute_snapshot_sha256(record)
    return record


def post_json(url, payload, max_attempts=3, timeout=20):
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    last_err = None
    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code in (429, 500, 502, 503, 504) and attempt < max_attempts:
                time.sleep(0.8 * attempt)
                continue
            raise
        except Exception as err:
            last_err = err
            if attempt < max_attempts:
                time.sleep(0.8 * attempt)
                continue
            raise
    raise RuntimeError(f"Grants.gov request failed: {last_err}")


def fetch_grants(
    statuses=None,
    keyword="",
    agencies=None,
    min_ceiling=0,
    small_business=False,
    no_cost_sharing=False,
    fetch_details=True,
    limit=25,
):
    now_dt = datetime.now(timezone.utc)
    valid_statuses = []
    for s in statuses or ["posted", "forecasted"]:
        tok = clean_text(s).lower()
        if tok in ("posted", "forecasted") and tok not in valid_statuses:
            valid_statuses.append(tok)
    if not valid_statuses:
        valid_statuses = ["posted", "forecasted"]

    clean_agencies = [clean_text(a).upper() for a in (agencies or []) if clean_text(a)]
    clean_keyword = clean_text(keyword)
    capped_limit = max(1, min(200, int(limit)))

    needs_detail_filter = bool(min_ceiling > 0 or small_business or no_cost_sharing)
    should_fetch_details = bool(fetch_details or needs_detail_filter)
    rows = min(100, max(40, capped_limit * 2)) if needs_detail_filter else min(100, capped_limit)

    payload = {
        "rows": rows,
        "startRecordNum": 0,
        "oppStatuses": "|".join(valid_statuses),
        "sortBy": "openDate|desc",
    }
    if clean_keyword:
        payload["keyword"] = clean_keyword
    if clean_agencies:
        payload["agencies"] = "|".join(clean_agencies)

    search_data = post_json(GRANTS_SEARCH_URL, payload)
    raw_hits = (search_data.get("data") or {}).get("oppHits") or []
    deduped = []
    seen = set()
    for hit in raw_hits:
        oid = clean_text(hit.get("id"))
        if not oid or oid in seen:
            continue
        seen.add(oid)
        deduped.append(hit)

    detail_errors = 0

    def enrich_one(hit):
        nonlocal detail_errors
        detail = None
        if should_fetch_details:
            try:
                oid_int = int(str(hit.get("id")))
                resp = post_json(GRANTS_DETAIL_URL, {"opportunityId": oid_int}, max_attempts=2)
                detail = resp.get("data")
            except Exception:
                detail_errors += 1
        return normalize_opportunity(hit, detail, now_dt)

    if should_fetch_details and deduped:
        capped_hits = deduped[: min(80, max(capped_limit * 2, 30))]
        with ThreadPoolExecutor(max_workers=4) as pool:
            records = list(pool.map(enrich_one, capped_hits))
    else:
        records = [normalize_opportunity(h, None, now_dt) for h in deduped]

    filtered = []
    for rec in records:
        if not rec:
            continue
        if min_ceiling > 0:
            max_val = max(rec["award_ceiling_usd"] or 0, rec["estimated_funding_usd"] or 0)
            if max_val < min_ceiling:
                continue
        if small_business and not rec["small_business_eligible"]:
            continue
        if no_cost_sharing and rec["cost_sharing_required"] is not False:
            continue
        filtered.append(rec)

    filtered = filtered[:capped_limit]
    filtered.sort(
        key=lambda r: (
            PRIORITY_RANK.get(r["priority"], 0),
            max(r["award_ceiling_usd"] or 0, r["estimated_funding_usd"] or 0),
            r["open_date"] or "",
        ),
        reverse=True,
    )

    total_pool = sum(
        r["estimated_funding_usd"] for r in filtered if isinstance(r["estimated_funding_usd"], (int, float))
    )
    summary = {
        "returned_records": len(filtered),
        "posted_count": sum(1 for r in filtered if r["status"] == "posted"),
        "forecasted_count": sum(1 for r in filtered if r["status"] == "forecasted"),
        "mega_grant_count": sum(1 for r in filtered if "MEGA_GRANT" in r["signal_flags"]),
        "small_business_eligible_count": sum(1 for r in filtered if r["small_business_eligible"]),
        "no_cost_sharing_count": sum(1 for r in filtered if r["cost_sharing_required"] is False),
        "high_priority_count": sum(1 for r in filtered if r["priority"] == "HIGH"),
        "total_estimated_funding_usd": round(total_pool),
        "detail_fetch_errors": detail_errors,
        "total_matching_upstream": int((search_data.get("data") or {}).get("hitCount") or len(raw_hits)),
        "queried_at_utc": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return {"summary": summary, "records": filtered}


def fmt_usd(val):
    if val is None:
        return "n/a"
    if val >= 1_000_000:
        return f"${val / 1_000_000:.2f}M"
    if val >= 1_000:
        return f"${val / 1_000:.0f}K"
    return f"${val:,.0f}"


def render_markdown(result):
    s = result["summary"]
    lines = [
        "# US Federal Grants & Funding Opportunities Brief",
        "",
        f"- **Queried (UTC)**: `{s['queried_at_utc']}`",
        f"- **Returned**: `{s['returned_records']}` (of `{s['total_matching_upstream']}` upstream matches) | **Posted**: `{s['posted_count']}` | **Forecasted**: `{s['forecasted_count']}`",
        f"- **High Priority**: `{s['high_priority_count']}` | **Mega Grants**: `{s['mega_grant_count']}` | **Small Biz Eligible**: `{s['small_business_eligible_count']}` | **No Cost Sharing**: `{s['no_cost_sharing_count']}`",
        f"- **Combined Estimated Pool**: `{fmt_usd(s['total_estimated_funding_usd'])}`",
        "",
        "| Priority | Status | Agency | Opportunity | Ceiling | Total Pool | Close Date | Days Left | Small Biz | Cost Share |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in result["records"]:
        title_clean = r["title"].replace("|", "/")[:70]
        opp_cell = f"[{r['opportunity_number']}]({r['opportunity_url']}) — {title_clean}"
        days_cell = str(r["days_until_close"]) if r["days_until_close"] is not None else "n/a"
        sb_cell = "Yes" if r["small_business_eligible"] else "No"
        if r["cost_sharing_required"] is False:
            cs_cell = "None"
        elif r["cost_sharing_required"] is True:
            cs_cell = "Required"
        else:
            cs_cell = "n/a"
        lines.append(
            f"| `{r['priority']}` | `{r['status']}` | `{r['agency_code'] or 'n/a'}` | {opp_cell} | {fmt_usd(r['award_ceiling_usd'])} | {fmt_usd(r['estimated_funding_usd'])} | `{r['close_date'] or 'n/a'}` | `{days_cell}` | {sb_cell} | {cs_cell} |"
        )
    lines.extend(
        [
            "",
            "---",
            f"Need hosted scheduling, API webhooks, and instant n8n/MCP integration? Run the hosted Apify Actor: {APIFY_ACTOR_URL}",
            f"Built by Past Light — {PASTLIGHT_URL}",
        ]
    )
    return "\n".join(lines) + "\n"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="fetch_grants.py",
        description="Fetch live US federal grants from official Grants.gov v1 APIs.",
    )
    parser.add_argument("--statuses", default="posted,forecasted")
    parser.add_argument("--keyword", default="")
    parser.add_argument("--agencies", default="")
    parser.add_argument("--min-ceiling", type=int, default=0)
    parser.add_argument("--small-business", action="store_true")
    parser.add_argument("--no-cost-sharing", action="store_true")
    parser.add_argument("--no-details", action="store_true")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--out", default="")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    statuses = [x.strip() for x in args.statuses.split(",") if x.strip()]
    agencies = [x.strip() for x in args.agencies.split(",") if x.strip()]
    result = fetch_grants(
        statuses=statuses,
        keyword=args.keyword,
        agencies=agencies,
        min_ceiling=args.min_ceiling,
        small_business=args.small_business,
        no_cost_sharing=args.no_cost_sharing,
        fetch_details=not args.no_details,
        limit=args.limit,
    )
    output = json.dumps(result, indent=2) + "\n" if args.as_json else render_markdown(result)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(output)
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
