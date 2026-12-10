import gzip
import json

import pandas as pd
import pytest

import flatten
from flatten import classify_error, finish_times, is_cross_domain, suspect_blocked_reason
from market import one_year_return
from scan import make_batches, robots_decision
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


def test_make_batches_is_deterministic_and_complete():
    urls = [f"https://s{i}.com/" for i in range(250)]
    a, b = make_batches(urls, "2026-12", 100), make_batches(list(reversed(urls)), "2026-12", 100)
    assert a == b
    assert [len(x) for x in a] == [100, 100, 50]
    assert sorted(sum(a, [])) == sorted(urls)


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
    # a long normal page that happens to mention "access denied" somewhere is not flagged
    assert suspect_blocked_reason("Acme | Home", "access denied help article", 20_000, 900) == ""
    assert suspect_blocked_reason("Acme | Home", "Welcome", 5000, 800) == ""


def test_cross_domain():
    assert not is_cross_domain("https://apple.com/", "https://www.apple.com/us/")
    assert is_cross_domain("https://brand.com/", "https://www.parentco.com/")
    assert not is_cross_domain("https://a.com/", "")


def test_finish_times_maps_path_label_to_remaining_url():
    urls = ["https://a.com/", "https://b.com/", "https://c.com/"]
    log = [
        {"t": "T0", "line": "Scanning 3 pages…"},
        {"t": "T1", "line": "  ✓ /  no issues found"},
        {"t": "T2", "line": "  ✗ https://a.com/  4 issues: 1 serious, 3 moderate"},
        {"t": "T3", "line": "  ! https://c.com/  failed: Could not load"},
    ]
    assert finish_times(urls, log) == {"https://a.com/": "T2", "https://c.com/": "T3", "https://b.com/": "T1"}


def _page(url, status, total=0, **extra):
    page = {
        "url": url, "status": status, "durationMs": 1000, "needsReview": [{}] * 2,
        "summary": {"total": total, "byImpact": {"critical": 0, "serious": total, "moderate": 0, "minor": 0},
                    "byRule": {"color-contrast": total} if total else {}},
    }
    page.update(extra)
    return page


def _report(pages):
    return {"scannedAt": "2026-12-10T10:00:00.000Z", "tool": {"version": "0.2.0", "axeVersion": "4.14.1"},
            "config": {"tags": ["wcag2a", "wcag2aa"]}, "pages": pages}


def _write_gz(path, obj):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(obj, f)


def test_build_snapshot_joins_every_ticker(tmp_path, monkeypatch):
    """End-to-end join on a fake snapshot: share classes, retry, redirect, robots skip, missing site."""
    monkeypatch.setattr(flatten, "DATA", tmp_path)
    label, date = "2026-12", "2026-12-10"
    scan_dir, raw_dir = tmp_path / "scan" / label, tmp_path / "raw" / label
    (scan_dir / "batches").mkdir(parents=True)
    raw_dir.mkdir(parents=True)
    (tmp_path / "universe").mkdir()

    pd.DataFrame({
        "ticker": ["GOOG", "GOOGL", "AAA", "BBB", "CCC", "DDD"],
        "company": ["Alpha C", "Alpha A", "Aaa", "Bbb", "Ccc", "Ddd"],
        "gics_sector": ["CS", "CS", "IT", "IT", "EN", "EN"],
        "gics_sub_industry": ["x"] * 6,
        "company_id": ["cik-1", "cik-1", "cik-2", "cik-3", "cik-4", "cik-5"],
    }).to_csv(tmp_path / "universe" / f"{date}.csv", index=False)
    pd.DataFrame({
        "ticker": ["GOOG", "GOOGL", "AAA", "BBB", "CCC", "DDD"],
        "company_id": ["cik-1", "cik-1", "cik-2", "cik-3", "cik-4", "cik-5"],
        "url": ["https://abc.xyz/", "https://abc.xyz/", "https://aaa.com/", "https://bbb.com/",
                "https://ccc.com/", ""],
    }).to_csv(scan_dir / "targets.csv", index=False)
    pd.DataFrame({
        "url": ["https://abc.xyz/", "https://aaa.com/", "https://bbb.com/", "https://ccc.com/"],
        "robots_status": ["allowed", "allowed", "allowed", "disallowed"],
        "robots_detail": ["", "", "", "rules disallow"],
    }).to_csv(scan_dir / "robots.csv", index=False)

    (scan_dir / "batches" / "batch-001.txt").write_text("https://abc.xyz/\nhttps://aaa.com/\nhttps://bbb.com/\n")
    (scan_dir / "batches" / "retry-001.txt").write_text("https://bbb.com/\n")
    _write_gz(raw_dir / "batch-001.json.gz", _report([
        _page("https://abc.xyz/", "scanned", 3),
        _page("https://aaa.com/", "scanned", 0, finalUrl="https://www.other.com/"),
        _page("https://bbb.com/", "failed", error={"code": "NAVIGATION_FAILED", "message": "HTTP 503"}),
    ]))
    _write_gz(raw_dir / "retry-001.json.gz", _report([
        _page("https://bbb.com/", "failed", error={"code": "NAVIGATION_FAILED", "message": "Timeout 45000ms exceeded"}),
    ]))
    _write_gz(raw_dir / "probe-batch-001.json.gz", {"meta": {"chromiumVersion": "150.0"}, "pages": [
        {"url": "https://abc.xyz/", "status": "ok", "title": "Alphabet", "bodyTextHead": "", "bodyTextLength": 5000,
         "elementCount": 400, "consent": []},
        {"url": "https://aaa.com/", "status": "ok", "title": "Just a moment...", "bodyTextHead": "",
         "bodyTextLength": 40, "elementCount": 12, "consent": []},
    ]})
    (scan_dir / "run.json").write_text(json.dumps({
        "batches": ["batch-001"], "retry_batches": ["retry-001"], "user_agent": "a11ymend/0.2.0",
        "tools": {"playwright": "1.65.2", "node": "v22"},
    }))

    df = flatten.build_snapshot(label, date).set_index("ticker")
    assert len(df) == 6
    assert df.loc["GOOG", "status"] == df.loc["GOOGL", "status"] == "scanned"
    assert df.loc["GOOG", "total_issues"] == 3 and df.loc["GOOG", "rule_color-contrast"] == 3
    assert bool(df.loc["GOOG", "primary_ticker"]) and not bool(df.loc["GOOGL", "primary_ticker"])
    assert bool(df.loc["GOOGL", "share_class_duplicate"]) and bool(df.loc["GOOGL", "duplicate_url"])
    assert df.loc["AAA", "status"] == "suspect_blocked" and bool(df.loc["AAA", "cross_domain_redirect"])
    assert pd.isna(df.loc["AAA", "total_issues"])  # suspect pages carry no counts
    assert df.loc["BBB", "status"] == "failed" and df.loc["BBB", "attempts"] == 2
    assert df.loc["BBB", "error_detail"] == "TIMEOUT"
    assert (df.loc["CCC", "status"], df.loc["CCC", "status_code"]) == ("skipped", "ROBOTS_DISALLOWED")
    assert (df.loc["DDD", "status"], df.loc["DDD", "status_code"]) == ("skipped", "NO_WEBSITE")


def test_final_attempts_rejects_missing_page():
    pages = pd.DataFrame({"url": ["https://a.com/"], "batch": ["batch-001"], "attempt": [1]})
    with pytest.raises(ValueError):
        flatten.final_attempts(pages, {"batch-001": ["https://a.com/", "https://b.com/"]})


# ---------- market ----------


def test_one_year_return():
    import datetime as dt

    idx = pd.date_range("2025-12-01", "2026-12-10", freq="B")
    close = pd.Series(range(100, 100 + len(idx)), index=idx, dtype=float)
    ret, start, end = one_year_return(close, dt.date(2026, 12, 10))
    assert start == "2025-12-10" and end == "2026-12-10"
    assert ret == pytest.approx(close.iloc[-1] / close.loc["2025-12-10"] - 1)
    assert one_year_return(close[close.index > "2026-06-01"], dt.date(2026, 12, 10))[0] is None


def test_finish_times_ignores_ansi_colours():
    log = [{"t": "T1", "line": "  \x1b[31m!\x1b[39m https://a.com/  \x1b[31mfailed: x\x1b[39m"}]
    assert finish_times(["https://a.com/"], log) == {"https://a.com/": "T1"}
