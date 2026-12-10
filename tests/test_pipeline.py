import gzip
import json

import pandas as pd
import pytest

import flatten
from flatten import blocked_type, classify_error, is_cross_domain, suspect_blocked_reason
from market import one_year_return
from quality import add_market, missingness, outcome
from scan import check_retry_gap, page_slug, retry_not_before, retry_eligible, robots_decision, scan_order
from universe import parse_constituents
from websites import build_table, normalise_home, yf_symbol


# ---------- websites ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.apple.com", "https://www.apple.com/"),
        ("http://www.Apple.com/us/?x=1#top", "https://www.apple.com/"),
        ("www.3m.com", "https://www.3m.com/"),
        ("https://abc.xyz:443/investor/", "https://abc.xyz/"),
        ("", None),
        (None, None),
        ("nan", None),
        ("ftp://example.com", None),
        ("not a url", None),
    ],
)
def test_normalise_home(raw, expected):
    assert normalise_home(raw) == expected


def test_yf_symbol():
    assert yf_symbol("BRK.B") == "BRK-B"
    assert yf_symbol("AAPL") == "AAPL"


def test_build_table_override_wins_and_missing_stays_blank():
    universe = pd.DataFrame({"ticker": ["A", "B", "C"], "company_id": ["1", "2", "3"]})
    raw = {"A": "https://a.com/about", "B": None, "C": "https://c-old.com"}
    overrides = pd.DataFrame({"ticker": ["C"], "website": ["c.com"], "note": [""]})
    t = build_table(universe, raw, overrides).set_index("ticker")
    assert t.loc["A", "url"] == "https://a.com/" and t.loc["A", "source"] == "yfinance"
    assert t.loc["B", "url"] == "" and t.loc["B", "source"] == ""
    assert t.loc["C", "url"] == "https://c.com/" and t.loc["C", "source"] == "override"


# ---------- universe ----------


def test_parse_constituents_share_classes_share_company_id():
    html = """<table id="constituents"><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th>
    <th>GICS Sub-Industry</th><th>Headquarters Location</th><th>CIK</th></tr>
    <tr><td>GOOGL</td><td>Alphabet Inc. (Class A)</td><td>Communication Services</td><td>Interactive Media</td><td>x</td><td>1652044</td></tr>
    <tr><td>GOOG</td><td>Alphabet Inc. (Class C)</td><td>Communication Services</td><td>Interactive Media</td><td>x</td><td>1652044</td></tr>
    </table>"""
    df = parse_constituents(html)
    assert list(df["ticker"]) == ["GOOG", "GOOGL"]
    assert df["company_id"].nunique() == 1
    assert df["cik"].iloc[0] == "0001652044"


# ---------- scan ----------


def test_robots_decision():
    rules = "User-agent: *\nDisallow: /private\n\nUser-agent: a11ymend\nDisallow: /\n"
    assert robots_decision(200, rules, "https://x.com/")[0] == "disallowed"
    assert robots_decision(200, "User-agent: *\nDisallow: /private\n", "https://x.com/")[0] == "allowed"
    assert robots_decision(200, "User-agent: *\nDisallow: /\n", "https://x.com/")[0] == "disallowed"
    assert robots_decision(404, None, "https://x.com/")[0] == "allowed"
    assert robots_decision(403, None, "https://x.com/")[0] == "allowed"
    assert robots_decision(503, None, "https://x.com/")[0] == "unreachable"
    assert robots_decision(None, None, "https://x.com/")[0] == "unreachable"


def test_scan_order_is_deterministic_and_complete():
    urls = [f"https://s{i}.com/" for i in range(250)]
    a, b = scan_order(urls, "2026-12"), scan_order(list(reversed(urls)), "2026-12")
    assert a == b and sorted(a) == sorted(urls) and a != sorted(urls)


def test_page_slug_and_retry_rules():
    assert page_slug("https://www.Apple.com/") == "www.apple.com"
    assert retry_eligible("failed") and not retry_eligible("scanned") and not retry_eligible("skipped")


def test_retry_waits_two_hours_after_each_first_attempt():
    import datetime as dt

    nb = {"https://a.com/": retry_not_before("2026-12-10T10:00:00+00:00"),
          "https://b.com/": retry_not_before("2026-12-10T11:05:00+00:00")}
    assert nb["https://a.com/"] == dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.timezone.utc)
    with pytest.raises(SystemExit):  # b.com's gap ends at 13:05
        check_retry_gap(nb, dt.datetime(2026, 12, 10, 13, 0, tzinfo=dt.timezone.utc))
    check_retry_gap(nb, dt.datetime(2026, 12, 10, 13, 5, tzinfo=dt.timezone.utc))
    check_retry_gap({}, dt.datetime(2026, 12, 10, 10, 0, tzinfo=dt.timezone.utc))  # nothing to retry


# ---------- flatten ----------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Could not load https://x.com/: HTTP 403 Forbidden", "HTTP_403"),
        ("Could not load https://x.com/: page.goto: Timeout 45000ms exceeded.", "TIMEOUT"),
        ("Could not load https://x.com/: page.goto: net::ERR_NAME_NOT_RESOLVED at https://x.com/", "DNS"),
        ("page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at https://x.com/", "CONNECTION"),
        ("net::ERR_CERT_COMMON_NAME_INVALID", "TLS"),
        ("The site's security policy blocked the accessibility checker. (https://x.com/)", "CSP"),
        ("something else", "OTHER"),
    ],
)
def test_classify_error(message, expected):
    assert classify_error(message) == expected


def test_suspect_blocked_reason():
    assert suspect_blocked_reason("Just a moment...", "", 50, 20).startswith("title:")
    assert suspect_blocked_reason("Home", "Access Denied You don't have permission", 60, 15).startswith("body:")
    assert suspect_blocked_reason("Home", "x" * 10, 10, 12) == "few_elements:12"
    assert suspect_blocked_reason("Client Challenge", "", 0, 14) == "title:client challenge"
    # many elements but nothing visible yet: content not rendered at load
    assert suspect_blocked_reason("Freight | Home", "", 0, 2400) == "empty_render:0"
    assert suspect_blocked_reason("Acme", "x" * 99, 99, 500) == "empty_render:99"
    assert suspect_blocked_reason("Acme", "x" * 100, 100, 500) == ""
    # a long normal page that happens to mention "access denied" somewhere is not flagged
    assert suspect_blocked_reason("Acme | Home", "access denied help article", 20_000, 900) == ""
    assert suspect_blocked_reason("Acme | Home", "Welcome", 5000, 800) == ""


def test_consent_facts():
    from flatten import consent_facts

    assert consent_facts({"status": "ok", "consentDialogs": [{}], "consentDialogViewportShare": 1.0,
                          "probedAt": "T"}) == {"consent_dialog_present": True, "consent_dialog_viewport_share": 1.0,
                                                "consent_dialog_covers_viewport": True, "consent_probe_at": "T"}
    bar = consent_facts({"status": "ok", "consentDialogs": [{}], "consentDialogViewportShare": 0.2})
    assert bar["consent_dialog_present"] and not bar["consent_dialog_covers_viewport"]
    assert consent_facts({"status": "ok", "consentDialogs": [], "consentDialogViewportShare": 0})[
        "consent_dialog_present"] is False
    assert consent_facts({"status": "ok"}) == {}  # older probe without dialog detection
    assert consent_facts({"status": "failed"}) == {}


def test_cross_domain():
    assert not is_cross_domain("https://apple.com/", "https://www.apple.com/us/")
    assert not is_cross_domain("https://www.pg.com/", "https://us.pg.com/")
    assert not is_cross_domain("https://www.aflac.com/", "https://new.aflac.com/insurance-policies")
    assert is_cross_domain("https://brand.com/", "https://www.parentco.com/")
    assert is_cross_domain("https://www.visa.com/", "https://www.visa.co.in/")
    assert is_cross_domain("https://www.americanexpress.com/", "https://americanexpress.bank.in/en-in/")
    assert is_cross_domain("https://www.a.co.in/", "https://www.b.co.in/")
    assert not is_cross_domain("https://a.com/", "")


@pytest.mark.parametrize(
    ("status", "detail", "suspect", "expected"),
    [
        ("failed", "HTTP_403", "", "http_403"),
        ("failed", "HTTP_429", "", "http_429"),
        ("failed", "TIMEOUT", "", "none"),
        ("scanned", "", "title:just a moment", "challenge_page"),
        ("scanned", "", "body:access denied", "challenge_page"),
        ("scanned", "", "few_elements:12", "none"),
        ("scanned", "", "", "none"),
    ],
)
def test_blocked_type(status, detail, suspect, expected):
    assert blocked_type(status, detail, suspect) == expected


def _page(url, status, total=0, **extra):
    page = {
        "url": url, "status": status, "durationMs": 1000, "needsReview": [{}] * 2,
        "summary": {"total": total, "byImpact": {"critical": 0, "serious": total, "moderate": 0, "minor": 0},
                    "byRule": {"color-contrast": total} if total else {}},
    }
    page.update(extra)
    return page


def _report(page, at="2026-12-10T10:00:00.000Z"):
    return {"scannedAt": at, "durationMs": 1500, "tool": {"version": "0.2.0", "axeVersion": "4.14.1"},
            "config": {"tags": ["wcag2a", "wcag2aa"]}, "pages": [page]}


def _probe(url, title="Home", elements=400):
    return {"meta": {"chromiumVersion": "159.0"}, "pages": [
        {"url": url, "status": "ok", "title": title, "bodyTextHead": "", "bodyTextLength": 5000,
         "elementCount": elements, "consent": []}]}


def _write_gz(path, obj):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(obj, f)


@pytest.fixture
def fake_snapshot(tmp_path, monkeypatch):
    """Share classes, a next-day retry that recovers, one that stays blocked, a challenge page,
    a cross-domain redirect, a robots skip and a missing website."""
    monkeypatch.setattr(flatten, "DATA", tmp_path)
    label, date = "2026-12", "2026-12-10"
    scan_dir = tmp_path / "scan" / label
    a1, a2 = tmp_path / "raw" / label / "attempt-1", tmp_path / "raw" / label / "attempt-2"
    for d in (scan_dir, a1, a2, tmp_path / "universe"):
        d.mkdir(parents=True)
    tickers = ["GOOG", "GOOGL", "AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    cids = ["cik-1", "cik-1", "cik-2", "cik-3", "cik-4", "cik-5", "cik-6", "cik-7"]
    urls = ["https://abc.xyz/", "https://abc.xyz/", "https://aaa.com/", "https://bbb.com/", "https://ccc.com/",
            "", "https://eee.com/", "https://fff.com/"]
    pd.DataFrame({"ticker": tickers, "company": tickers, "gics_sector": ["CS"] * 8, "gics_sub_industry": ["x"] * 8,
                  "company_id": cids}).to_csv(tmp_path / "universe" / f"{date}.csv", index=False)
    pd.DataFrame({"ticker": tickers, "company_id": cids, "url": urls}).to_csv(scan_dir / "targets.csv", index=False)
    allowed = ["https://abc.xyz/", "https://aaa.com/", "https://bbb.com/", "https://eee.com/", "https://fff.com/"]
    pd.DataFrame({"url": allowed + ["https://ccc.com/"],
                  "robots_status": ["allowed"] * 5 + ["disallowed"], "robots_detail": [""] * 6}
                 ).to_csv(scan_dir / "robots.csv", index=False)

    _write_gz(a1 / "abc.xyz.json.gz", _report(_page("https://abc.xyz/", "scanned", 3)))
    _write_gz(a1 / "probe-abc.xyz.json.gz", _probe("https://abc.xyz/"))
    _write_gz(a1 / "aaa.com.json.gz", _report(_page("https://aaa.com/", "scanned", 0, finalUrl="https://www.other.com/")))
    _write_gz(a1 / "probe-aaa.com.json.gz", _probe("https://aaa.com/", title="Just a moment...", elements=12))
    _write_gz(a1 / "bbb.com.json.gz", _report(_page("https://bbb.com/", "failed",
              error={"code": "NAVIGATION_FAILED", "message": "Could not load: HTTP 429"})))
    _write_gz(a1 / "eee.com.json.gz", _report(_page("https://eee.com/", "failed",
              error={"code": "NAVIGATION_FAILED", "message": "Could not load: HTTP 403 Forbidden"})))
    _write_gz(a1 / "fff.com.json.gz", _report(_page("https://fff.com/", "scanned", 1)))
    _write_gz(a1 / "probe-fff.com.json.gz", _probe("https://fff.com/"))
    _write_gz(a2 / "bbb.com.json.gz", _report(_page("https://bbb.com/", "scanned", 7), at="2026-12-10T12:30:00.000Z"))
    _write_gz(a2 / "probe-bbb.com.json.gz", _probe("https://bbb.com/"))
    _write_gz(a2 / "eee.com.json.gz", _report(_page("https://eee.com/", "failed",
              error={"code": "NAVIGATION_FAILED", "message": "Could not load: HTTP 403"}), at="2026-12-10T12:30:00.000Z"))

    pd.DataFrame({"order": range(1, 6), "url": allowed}).to_csv(scan_dir / "attempt-1-pages.csv", index=False)
    pd.DataFrame({"order": [1, 2], "url": ["https://bbb.com/", "https://eee.com/"]}).to_csv(
        scan_dir / "attempt-2-pages.csv", index=False)
    (scan_dir / "attempt-2-urls.txt").write_text("https://bbb.com/\nhttps://eee.com/\n")
    meta = {"finished_at": "x", "user_agent": "a11ymend/0.2.0", "tools": {"playwright": "1.65.2", "node": "v22"}}
    (scan_dir / "attempt-1.json").write_text(json.dumps(meta))
    (scan_dir / "attempt-2.json").write_text(json.dumps(meta))
    return label, date, scan_dir


def test_build_joins_every_ticker_and_keeps_both_attempts(fake_snapshot):
    label, date, _ = fake_snapshot
    snap, attempts = flatten.build(label, date)
    df = snap.set_index("ticker")
    assert len(df) == 8
    assert df.loc["GOOG", "status"] == df.loc["GOOGL", "status"] == "scanned"
    assert df.loc["GOOG", "total_issues"] == 3 and df.loc["GOOG", "rule_color-contrast"] == 3
    assert bool(df.loc["GOOG", "primary_ticker"]) and not bool(df.loc["GOOGL", "primary_ticker"])
    assert bool(df.loc["GOOGL", "share_class_duplicate"]) and bool(df.loc["GOOGL", "duplicate_url"])
    # challenge page: suspect, counts blank, cross-domain flagged
    assert (df.loc["AAA", "status"], df.loc["AAA", "blocked_type"]) == ("suspect_blocked", "challenge_page")
    assert pd.isna(df.loc["AAA", "total_issues"]) and bool(df.loc["AAA", "cross_domain_redirect"])
    # 429 on day 1, scanned on day 2
    assert (df.loc["BBB", "status"], df.loc["BBB", "blocked_type"], df.loc["BBB", "attempt_count"]) == ("scanned", "none", 2)
    assert (df.loc["BBB", "attempt1_status"], df.loc["BBB", "attempt1_blocked_type"]) == ("failed", "http_429")
    assert df.loc["BBB", "total_issues"] == 7 and df.loc["BBB", "scan_started_at"] == "2026-12-10T12:30:00Z"
    # 403 on both days
    assert (df.loc["EEE", "status"], df.loc["EEE", "blocked_type"], df.loc["EEE", "attempt_count"]) == ("failed", "http_403", 2)
    assert (df.loc["CCC", "status"], df.loc["CCC", "status_code"], df.loc["CCC", "attempt_count"]) == ("skipped", "ROBOTS_DISALLOWED", 0)
    assert (df.loc["DDD", "status"], df.loc["DDD", "status_code"]) == ("skipped", "NO_WEBSITE")
    assert df.loc["FFF", "attempt_count"] == 1 and df.loc["FFF", "attempt1_blocked_type"] == "none"
    assert df.loc["BBB", "retry_gap_minutes"] == 150 and pd.isna(df.loc["FFF", "retry_gap_minutes"])
    # long file: one row per ticker and attempt (share classes both present)
    assert len(attempts) == 2 + 1 + 2 + 2 + 1  # GOOG, GOOGL, AAA, BBB x2, EEE x2, FFF
    assert list(attempts.loc[attempts["ticker"] == "BBB", "attempt"]) == [1, 2]


def test_build_rejects_retry_inside_two_hour_gap(fake_snapshot):
    label, date, _ = fake_snapshot
    a2 = flatten.DATA / "raw" / label / "attempt-2"
    _write_gz(a2 / "bbb.com.json.gz", _report(_page("https://bbb.com/", "scanned", 7), at="2026-12-10T11:00:00.000Z"))
    with pytest.raises(ValueError, match="gap"):
        flatten.build(label, date)


def test_build_uses_consent_reprobe_for_scanned_last_attempts(fake_snapshot):
    label, date, _ = fake_snapshot
    path = flatten.DATA / "raw" / label / "consent-probe.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for url, share in [("https://abc.xyz/", 1.0), ("https://bbb.com/", 0.2), ("https://aaa.com/", 1.0)]:
            f.write(json.dumps({"url": url, "status": "ok", "consentDialogs": [{}],
                                "consentDialogViewportShare": share, "probedAt": "2026-12-10T18:00:00Z"}) + "\n")
    snap, _ = flatten.build(label, date)
    df = snap.set_index("ticker")
    assert df.loc["GOOG", "consent_dialog_covers_viewport"] == True  # noqa: E712
    assert df.loc["BBB", "consent_dialog_covers_viewport"] == False  # noqa: E712  (retry was scanned)
    assert pd.isna(df.loc["AAA", "consent_dialog_covers_viewport"])  # suspect page: not measured
    assert pd.isna(df.loc["EEE", "consent_dialog_present"])  # failed page


def test_build_fills_consent_from_second_pass_only_where_first_failed(fake_snapshot):
    label, date, _ = fake_snapshot
    raw = flatten.DATA / "raw" / label

    def rec(url, ok, share, at):
        r = {"url": url, "status": "ok" if ok else "failed", "probedAt": at}
        return r | ({"consentDialogs": [{}], "consentDialogViewportShare": share} if ok else {})

    with gzip.open(raw / "consent-probe.jsonl.gz", "wt", encoding="utf-8") as f:
        f.write(json.dumps(rec("https://abc.xyz/", True, 1.0, "2026-12-10T17:00:00Z")) + "\n")
        f.write(json.dumps(rec("https://bbb.com/", False, None, "2026-12-10T17:01:00Z")) + "\n")
    with gzip.open(raw / "consent-probe-2.jsonl.gz", "wt", encoding="utf-8") as f:
        f.write(json.dumps(rec("https://abc.xyz/", True, 0.0, "2026-12-10T19:00:00Z")) + "\n")
        f.write(json.dumps(rec("https://bbb.com/", True, 0.6, "2026-12-10T19:01:00Z")) + "\n")
    df = flatten.build(label, date)[0].set_index("ticker")
    assert df.loc["GOOG", "consent_dialog_viewport_share"] == 1.0  # first successful load wins
    assert df.loc["BBB", "consent_dialog_covers_viewport"] == True  # noqa: E712  (filled by pass 2)
    assert df.loc["BBB", "consent_probe_at"] == "2026-12-10T19:01:00Z"


def test_build_refuses_without_retry(fake_snapshot):
    label, date, scan_dir = fake_snapshot
    (scan_dir / "attempt-2.json").unlink()
    with pytest.raises(SystemExit):
        flatten.build(label, date)


def test_build_rejects_ledger_that_misses_a_page(fake_snapshot):
    label, date, scan_dir = fake_snapshot
    pd.DataFrame({"order": [1], "url": ["https://abc.xyz/"]}).to_csv(scan_dir / "attempt-1-pages.csv", index=False)
    with pytest.raises(ValueError):
        flatten.build(label, date)


# ---------- quality ----------


def test_outcome():
    assert outcome("scanned", "none") == "scanned"
    assert outcome("failed", "http_403") == "blocked"
    assert outcome("suspect_blocked", "challenge_page") == "blocked"
    assert outcome("failed", "none") == "other not measured"
    assert outcome("skipped", "none") == "other not measured"


def test_market_quintiles_and_missingness():
    n = 10
    df = pd.DataFrame({
        "ticker": [f"T{i}" for i in range(n)] + ["T9B"],
        "company_id": [f"c{i}" for i in range(n)] + ["c9"],
        "primary_ticker": [True] * n + [False],
        "gics_sector": ["A"] * 5 + ["B"] * 6,
        "status": ["scanned"] * 7 + ["failed"] * 3 + ["failed"],
    })
    market = pd.DataFrame({"ticker": df["ticker"], "market_cap": [1e9 * (i + 1) for i in range(n)] + [1e10],
                           "return_1y": [0.1] * (n + 1)})
    out = add_market(df, market)
    assert out.set_index("ticker").loc["T0", "cap_quintile"] == 1
    assert out.set_index("ticker").loc["T9", "cap_quintile"] == 5
    assert out.set_index("ticker").loc["T9B", "cap_quintile"] == 5  # share class gets its company's quintile
    out["outcome"] = ["scanned"] * 7 + ["blocked"] * 4
    t = missingness(out[out["primary_ticker"]])
    assert list(t.index) == ["scanned", "blocked"]
    assert t.loc["blocked", "companies"] == 3 and t.loc["blocked", "share in top cap quintile"] == "67%"

# ---------- market ----------


def test_one_year_return():
    import datetime as dt

    idx = pd.date_range("2025-12-01", "2026-12-10", freq="B")
    close = pd.Series(range(100, 100 + len(idx)), index=idx, dtype=float)
    ret, start, end = one_year_return(close, dt.date(2026, 12, 10))
    assert start == "2025-12-10" and end == "2026-12-10"
    assert ret == pytest.approx(close.iloc[-1] / close.loc["2025-12-10"] - 1)
    assert one_year_return(close[close.index > "2026-06-01"], dt.date(2026, 12, 10))[0] is None



# ---------- QA sample ----------


def test_zero_issue_sample_is_seeded_and_only_primary_zero_pages():
    from qa_zeros import zero_issue_sample

    snap = pd.DataFrame({
        "ticker": ["A", "B", "C", "D", "E", "F", "G"],
        "status": ["scanned"] * 6 + ["suspect_blocked"],
        "total_issues": ["0", "0", "0", "4", "0", "0", ""],
        "primary_ticker": ["True", "True", "True", "True", "False", "True", "True"],
    })
    a = zero_issue_sample(snap, 3, "s")
    assert list(a["ticker"]) == list(zero_issue_sample(snap, 3, "s")["ticker"])
    assert set(a["ticker"]) <= {"A", "B", "C", "F"}
    with pytest.raises(ValueError):
        zero_issue_sample(snap, 5, "s")
    fresh = zero_issue_sample(snap, 2, "s2", exclude=set(a["ticker"][:2]))
    assert not set(fresh["ticker"]) & set(a["ticker"][:2])
