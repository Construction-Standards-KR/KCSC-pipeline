"""KCSC API-only acquisition. Writes a private batch of JSON; never renders a viewer."""

import argparse
from collections import Counter
from dataclasses import dataclass
import errno
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import time

from dotenv import dotenv_values
import requests
from requests.adapters import HTTPAdapter
from requests import exceptions as request_errors
from urllib3 import exceptions as http_errors
from urllib3.util.retry import Retry

from source_model import KEYWORD_EXTRACTOR, ORIGIN, Revision, parse_date, standard_code


HERE = Path(__file__).resolve().parent
CODELIST = "https://kcsc.re.kr/OpenApi/CodeList"
CODEVIEWER = "https://kcsc.re.kr/OpenApi/CodeViewer"
REVISION_INFO = ORIGIN + "/api/standardCode/code-info"
REQUEST_FAILURE_TYPES = (
    ("dns", (socket.gaierror,)),
    ("dns", (getattr(http_errors, "NameResolutionError", socket.gaierror),)),
    ("tls_certificate", (ssl.SSLCertVerificationError,)),
    ("tls", (ssl.SSLError, request_errors.SSLError, http_errors.SSLError)),
    ("proxy", (request_errors.ProxyError, http_errors.ProxyError)),
    ("read_timeout", (request_errors.ReadTimeout, http_errors.ReadTimeoutError)),
    ("connect_timeout", (request_errors.ConnectTimeout,)),
    ("connection", (ConnectionError,)),
    ("connection", (http_errors.NewConnectionError,)),
    ("connect_timeout", (http_errors.ConnectTimeoutError,)),
    ("timeout", (TimeoutError, request_errors.Timeout)),
    ("http_retries", (request_errors.RetryError, http_errors.ResponseError)),
    ("invalid_json", (request_errors.JSONDecodeError,)),
    ("connection", (request_errors.ConnectionError,)),
)


class ApiBackpressure(ValueError):
    """Stop the current run rather than repeating a rejected API request."""


class ApiRequestError(ValueError):
    """Request failure with diagnostics that can be copied to public logs."""


@dataclass(frozen=True)
class BatchResult:
    pending: int
    attempted: int
    stopped: bool = False


def read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def key_from_environment():
    key = os.environ.get("KCSC_API_KEY")
    for directory in (HERE, HERE.parent):
        if key:
            break
        config = dotenv_values(directory / ".env", interpolate=False)
        key = config.get("kcsc_api_key") or config.get("KCSC_API_KEY")
    if not key:
        raise ValueError("KCSC_API_KEY is missing")
    return key


def request_failure(url, error):
    if url.startswith(CODEVIEWER + "/"):
        endpoint = "CodeViewer"
    else:
        endpoint = {CODELIST: "CodeList", REVISION_INFO: "code-info"}.get(url, "unknown")

    errors, pending, seen = [], [error], set()
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        errors.append(current)
        context = current.__context__ if not current.__suppress_context__ else None
        pending.extend((current.__cause__ or context, *current.args))
        if isinstance(current, http_errors.MaxRetryError):
            pending.append(current.reason)
        if isinstance(current, http_errors.ProxyError):
            pending.append(current.original_error)

    stage, cause = next(((stage, inner) for stage, types in REQUEST_FAILURE_TYPES for inner in errors
                         if isinstance(inner, types)), ("request", error))
    fields = [f"endpoint={endpoint}", f"stage={stage}", f"error={type(error).__name__}",
              f"cause={type(cause).__name__}"]
    os_errno = next((inner.errno for inner in (cause, *errors) if isinstance(inner, OSError)
                     and not isinstance(inner, ssl.SSLError) and type(inner.errno) is int), None)
    if os_errno is not None:
        fields.append(f"errno={os_errno}")
        name = errno.errorcode.get(os_errno) if stage != "dns" else next(
            (name for name in ("EAI_AGAIN", "EAI_NONAME", "EAI_FAIL") if getattr(socket, name, None) == os_errno),
            None,
        )
        if name:
            fields.append(f"errno_name={name}")
    if isinstance(cause, ssl.SSLCertVerificationError) and type(getattr(cause, "verify_code", None)) is int:
        fields.append(f"verify_code={cause.verify_code}")
    if any(isinstance(inner, http_errors.MaxRetryError) for inner in errors):
        fields.append("retries=exhausted")
    # Never format an exception itself, a request URL, or response content. The key is in the query.
    return "API request failed: " + " ".join(fields)


def get_json(session, url, **params):
    try:
        response = session.get(url, params=params, timeout=(8, 50), allow_redirects=False)
        if response.status_code in (401, 403, 429):
            raise ApiBackpressure(f"API HTTP {response.status_code}")
        if response.status_code != 200:
            raise ValueError(f"API HTTP {response.status_code}")
        return response.json()
    except requests.RequestException as exc:
        raise ApiRequestError(request_failure(url, exc)) from None


def parse_listing(items):
    if not isinstance(items, list):
        raise ValueError("CodeList did not return a list")
    entries = {}
    for row in items:
        if not isinstance(row, dict):
            raise ValueError("Invalid CodeList record")
        kind, number = row.get("codeType"), str(row.get("code", ""))
        if kind not in {"KDS", "KCS"}:
            continue
        if not re.fullmatch(r"\d{6}", number, re.ASCII):
            raise ValueError("Invalid KDS/KCS identifier")
        code = kind + number
        if code in entries or int(row["no"]) <= 0:
            raise ValueError(f"Repeated or invalid CodeList identity: {code}")
        entries[code] = {
            "code": standard_code(code), "source_id": int(row["no"]), "name": str(row.get("name") or code),
            "api_version": row.get("version"), "api_updated_at": row.get("updateDate"),
        }
    if {code[:3] for code in entries} != {"KDS", "KCS"}:
        raise ValueError("KDS or KCS listing missing")
    return dict(sorted(entries.items()))


def select_current(items, listing):
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise ValueError("CodeViewer has no uniquely addressable current body")
    row = items[0]
    if (f"{row.get('codeType')}{row.get('code')}" != listing["code"].replace(" ", "")
            or row.get("no") != listing["source_id"]):
        raise ValueError("CodeViewer returned a different edition than CodeList")
    if not isinstance(row.get("list"), list) or not row["list"]:
        raise ValueError("CodeViewer does not provide body blocks")
    return row


def pick_revision(result, listing):
    rows = result["result"]["docInfo"]
    hits = [row for row in rows if int(row["doc_info_seq"]) == listing["source_id"]]
    if len(hits) != 1 or standard_code(hits[0]["kcsc_cd"]) != listing["code"]:
        raise ValueError("The API revision index cannot verify this edition")
    hit = hits[0]
    applied = hit.get("aplcn_bgng_ymd")
    revision = Revision(listing["code"], listing["source_id"], parse_date(hit["rvsn_ymd"]),
                        hit.get("doc_nm") or listing["name"], parse_date(applied) if applied else None)
    history = sorted(
        {(parse_date(row["rvsn_ymd"]).isoformat(), int(row["doc_info_seq"])) for row in rows},
        reverse=True,
    )
    return revision, [{"revision_date": day, "source_id": identity} for day, identity in history]


def archived_revisions(archive, compact):
    return read(archive / compact[:3] / compact / "index.json", {}).get("revisions", [])


def candidates(listing, archive, attempts, codes, retry_unavailable, *,
               attempted=(), refresh_keywords=False, review_only=False):
    choices = []
    for compact, entry in listing.items():
        if codes and compact not in codes:
            continue
        if (compact, entry["source_id"]) in attempted:
            continue
        attempt = attempts.get(compact, {})
        if review_only and (attempt.get("status") != "compiler_review"
                            or attempt.get("listing", {}).get("source_id") != entry["source_id"]):
            continue
        archived = archived_revisions(archive, compact)
        edition = next((row for row in archived if row.get("source_id") == entry["source_id"]), None)
        if refresh_keywords:
            if edition and edition.get("api_body_sha256") and edition.get("keywords_extractor") != KEYWORD_EXTRACTOR:
                choices.append((0, False, entry))
            continue
        if edition:
            continue
        if attempt.get("listing") == entry and attempt.get("status") in {"api_unavailable", "compiler_review"}:
            if not (retry_unavailable or review_only):
                continue
        count = attempt.get("attempts", 0) if attempt.get("listing") == entry else 0
        choices.append((count, not bool(archived), entry))
    return [entry for _, _, entry in sorted(choices, key=lambda row: (row[0], row[1], row[2]["code"]))]


def fetch(archive, spool, limit, selected, pause, retry_unavailable=False, *,
          attempted=None, refresh_keywords=False, review_only=False):
    if refresh_keywords and review_only:
        raise ValueError("Keyword refresh and conversion-review retries are separate modes")
    key = key_from_environment()
    tracking = read(archive / "_inventory" / "api_tracking.json", {"schema": 1, "books": {}})
    attempts = tracking["books"]
    with requests.Session() as session:
        retry = Retry(total=2, backoff_factor=1, status_forcelist=(500, 502, 503, 504),
                      respect_retry_after_header=False)
        session.mount("https://", HTTPAdapter(max_retries=retry))
        listing = parse_listing(get_json(session, CODELIST, key=key))
        if selected - listing.keys():
            raise ValueError(f"Code not returned by CodeList: {sorted(selected - listing.keys())}")
        pending = candidates(listing, archive, attempts, selected, retry_unavailable,
                             attempted=attempted if attempted is not None else (),
                             refresh_keywords=refresh_keywords, review_only=review_only)
        spool.mkdir(parents=True, exist_ok=True)
        if (spool / "batch.json").exists():
            raise ValueError("Use a new spool directory for each acquisition batch")
        write(spool / "books.json", {"schema": 1, "source": "KCSC OpenAPI CodeList", "books": list(listing.values())})
        snapshots, failures = [], {}
        stopped, processed = False, 0
        for entry in pending[:limit]:
            compact = entry["code"].replace(" ", "")
            prior = attempts.get(compact, {})
            attempt_count = prior.get("attempts", 0) + 1 if prior.get("listing") == entry else 1
            processed += 1
            if attempted is not None:
                attempted.add((compact, entry["source_id"]))
            try:
                if refresh_keywords:
                    edition = next(row for row in archived_revisions(archive, compact) if row["source_id"] == entry["source_id"])
                    revision, history = Revision.from_metadata(edition), []
                else:
                    history_data = get_json(session, REVISION_INFO, docCode=entry["code"])
                    revision, history = pick_revision(history_data, entry)
                body = select_current(get_json(session, f"{CODEVIEWER}/{compact[:3]}/{compact[3:]}", key=key), entry)
                filename = f"{compact}-{revision.key}.json"
                write(spool / filename, {"schema": 1, "revision": revision.metadata(), "listing": entry,
                                         "history": history, "api": body})
                snapshots.append(filename)
                print(f"Fetched {compact} {revision.key}", flush=True)
            except ApiBackpressure as exc:
                failures[compact] = {"listing": entry, "attempts": attempt_count, "status": "retry", "reason": str(exc)}
                stopped = True
                print(f"{compact}: stopping batch ({exc})", flush=True)
                break
            except (ValueError, TypeError, KeyError) as exc:
                reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                status = ("api_unavailable" if reason in {"CodeViewer has no uniquely addressable current body",
                                                         "CodeViewer does not provide body blocks"} else "retry")
                failures[compact] = {"listing": entry, "attempts": attempt_count,
                                     "status": status, "reason": reason}
                detail = f" ({reason})" if isinstance(exc, ApiRequestError) else ""
                print(f"{compact}: {status}{detail}", flush=True)
            finally:
                time.sleep(pause)
    write(spool / "batch.json", {"schema": 1, "snapshots": snapshots, "failures": failures,
                                "refresh_keywords": refresh_keywords})
    print(json.dumps({"listed": dict(Counter(code[:3] for code in listing)),
                      "pending_before_batch": len(pending), "fetched": len(snapshots),
                      "api_failures": len(failures)}, ensure_ascii=False), flush=True)
    return BatchResult(len(pending), processed, stopped)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="Read-only current published data directory")
    parser.add_argument("--spool", type=Path, required=True, help="Private fresh output directory")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--pause", type=float, default=0.7)
    parser.add_argument("--code", action="append", default=[])
    parser.add_argument("--retry-unavailable", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh-keywords", action="store_true")
    mode.add_argument("--review-only", action="store_true")
    args = parser.parse_args()
    if args.limit < 0 or args.pause < 0.3:
        parser.error("Use a non-negative limit and a pause of at least 0.3 seconds")
    try:
        result = fetch(args.archive, args.spool, args.limit,
                       {standard_code(code).replace(" ", "") for code in args.code},
                       args.pause, args.retry_unavailable,
                       refresh_keywords=args.refresh_keywords, review_only=args.review_only)
    except (OSError, ValueError) as exc:
        print(f"API acquisition stopped: {exc}", file=sys.stderr)
        return 1
    return int(result.stopped)


if __name__ == "__main__":
    sys.exit(main())
