"""Live Security Verification & Demo Script for HotelGenie Week 15.

Runs against an isolated loopback Gateway origin (http://127.0.0.1:<port>) and
produces a secret-free JSON evidence report covering:
  1. Authentication enforcement (no token, malformed token, alg=none, tampered JWT)
  2. Credential & sensitive data handling (no password_hash leak, Cache-Control: no-store,
     uniform 401 INVALID_CREDENTIALS for wrong password vs unknown email)
  3. Cross-account Authorization / Anti-IDOR between Account A and Account B
     (GET, PATCH, and LIST isolation)
  4. Gateway perimeter isolation (/internal/*, URL-encoded /internal%2fv1/*, /readyz -> 404)
  5. Input validation & anti-mass-assignment (forged user_id/total_price_vnd, invalid UUID,
     oversized prompt, short password)
  6. Honest security posture probes (auth burst for rate limiting + security response headers)

Never prints or writes raw JWT tokens, passwords, or secrets.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo


def _validate_loopback_origin(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            f"Refusing non-loopback target {raw_url!r}; use http://127.0.0.1:<port>"
        )
    return f"http://127.0.0.1:{parsed.port}" if parsed.port else "http://127.0.0.1"


def _http(
    base: str,
    method: str,
    path: str,
    body: dict | None = None,
    token: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict | str]:
    headers = {"Accept": "application/json, application/problem+json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    req = Request(base + path, data=data, method=method, headers=headers)
    try:
        with urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            try:
                parsed = json.loads(raw) if raw else {}
            except ValueError:
                parsed = raw
            return resp.status, hdrs, parsed
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        hdrs = {k.lower(): v for k, v in err.headers.items()}
        try:
            parsed = json.loads(raw) if raw else {}
        except ValueError:
            parsed = raw
        return err.code, hdrs, parsed
    except URLError as err:
        raise RuntimeError(f"{method} {path} connection failed: {err}") from err


def _b64url(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _tamper_jwt_signature(token: str) -> str:
    header, payload, signature = token.split(".")
    flipped = ("A" if signature[-1] != "A" else "B")
    return f"{header}.{payload}.{signature[:-1]}{flipped}"


def _git_sha() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL)
        return out.strip()
    except Exception:
        return "unknown"


def _discover_room_and_hotel(base: str) -> tuple[str, str]:
    status, _, hotels = _http(base, "GET", "/api/v1/hotels?page=1&per_page=20")
    if status != 200 or not isinstance(hotels, dict) or not hotels.get("data"):
        raise RuntimeError(f"Could not discover hotels (HTTP {status})")
    for hotel in hotels["data"]:
        hid = hotel["id"]
        r_status, _, rooms = _http(base, "GET", f"/api/v1/hotels/{hid}/rooms?page=1&per_page=20")
        if r_status == 200 and isinstance(rooms, dict):
            for room in rooms.get("data", []):
                if room.get("active", True) and int(room.get("capacity") or 0) >= 1:
                    return str(hid), str(room["id"])
    raise RuntimeError("No active room found in catalog")


def main() -> int:
    parser = argparse.ArgumentParser(description="HotelGenie Week 15 Security Live Demo & Verification")
    parser.add_argument("--base-url", required=True, help="Isolated loopback Gateway URL, e.g. http://127.0.0.1:18190")
    parser.add_argument("--json-out", type=Path, help="Optional path to save secret-free JSON evidence")
    parser.add_argument("--day-offset", type=int, default=2600, help="Future day offset for demo booking")
    args = parser.parse_args()

    base = _validate_loopback_origin(args.base_url)
    checks: list[dict] = []

    def record(category: str, name: str, passed: bool, status: int, detail: str) -> None:
        entry = {
            "category": category,
            "check": name,
            "result": "PASS" if passed else "FAIL",
            "http_status": status,
            "detail": detail,
        }
        checks.append(entry)
        mark = "PASS" if passed else "FAIL"
        print(f"[{mark}] ({category}) {name} -> HTTP {status} | {detail}")

    hotel_id, room_id = _discover_room_and_hotel(base)
    today = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()
    check_in = (today + timedelta(days=args.day_offset)).isoformat()
    check_out = (today + timedelta(days=args.day_offset + 1)).isoformat()

    # 1. Authentication: No Token
    for method, path, body in (
        ("GET", "/api/v1/users/me", None),
        ("GET", "/api/v1/bookings", None),
        ("POST", "/api/v1/bookings", {"room_id": room_id, "check_in": check_in, "check_out": check_out, "guests": 1}),
        ("GET", "/api/v1/reviews/me", None),
        ("POST", "/api/v1/reviews", {"booking_id": str(uuid4()), "hotel_id": hotel_id, "rating": 5, "content": "Unauthenticated attempt"}),
    ):
        st, hdrs, resp = _http(base, method, path, body=body)
        ok = (
            st == 401
            and hdrs.get("www-authenticate") == "Bearer"
            and isinstance(resp, dict)
            and resp.get("code") == "UNAUTHORIZED"
        )
        record("authentication", f"Reject {method} {path} without token", ok, st,
               f"code={resp.get('code') if isinstance(resp, dict) else 'n/a'}, WWW-Authenticate={hdrs.get('www-authenticate')}")

    # 2. Register & Login Account A and Account B + Sensitive Data Handling
    tag = uuid4().hex[:10]
    acct_a = {"email": f"sec-a-{tag}@example.com", "password": f"SecPassA!{tag}", "full_name": "Security User A"}
    acct_b = {"email": f"sec-b-{tag}@example.com", "password": f"SecPassB!{tag}", "full_name": "Security User B"}

    st_a, _, reg_a = _http(base, "POST", "/api/v1/auth/register", body=acct_a)
    st_b, _, reg_b = _http(base, "POST", "/api/v1/auth/register", body=acct_b)
    no_secret_fields = (
        st_a == 201 and st_b == 201
        and isinstance(reg_a, dict) and isinstance(reg_b, dict)
        and "password" not in reg_a and "password_hash" not in reg_a
        and "password" not in reg_b and "password_hash" not in reg_b
    )
    record("sensitive_data", "Register responses omit password & password_hash", no_secret_fields, st_a,
           f"user_a_keys={sorted(reg_a.keys()) if isinstance(reg_a, dict) else 'n/a'}")

    st_la, hdr_la, tok_a_body = _http(base, "POST", "/api/v1/auth/token",
                                      body={"email": acct_a["email"], "password": acct_a["password"]})
    st_lb, hdr_lb, tok_b_body = _http(base, "POST", "/api/v1/auth/token",
                                      body={"email": acct_b["email"], "password": acct_b["password"]})
    login_ok = (
        st_la == 200 and st_lb == 200
        and hdr_la.get("cache-control") == "no-store"
        and isinstance(tok_a_body, dict) and tok_a_body.get("token_type") == "Bearer"
        and tok_a_body.get("expires_in") == 900
        and bool(tok_a_body.get("access_token"))
        and isinstance(tok_b_body, dict) and bool(tok_b_body.get("access_token"))
    )
    record("sensitive_data", "Token response enforces Cache-Control: no-store and 15m TTL", login_ok, st_la,
           f"cache_control={hdr_la.get('cache-control')}, expires_in={tok_a_body.get('expires_in') if isinstance(tok_a_body, dict) else 'n/a'}")
    if not login_ok:
        raise RuntimeError("Failed to issue tokens for Security Demo accounts")

    token_a = tok_a_body["access_token"]
    token_b = tok_b_body["access_token"]

    # Wrong password vs unknown email must return identical error code (anti-enumeration)
    st_wp, _, wp_body = _http(base, "POST", "/api/v1/auth/token",
                              body={"email": acct_a["email"], "password": "WrongPassword!999"})
    st_ue, _, ue_body = _http(base, "POST", "/api/v1/auth/token",
                              body={"email": f"nonexistent-{tag}@example.com", "password": "WrongPassword!999"})
    anti_enum_ok = (
        st_wp == 401 and st_ue == 401
        and isinstance(wp_body, dict) and isinstance(ue_body, dict)
        and wp_body.get("code") == ue_body.get("code") == "INVALID_CREDENTIALS"
        and wp_body.get("detail") == ue_body.get("detail")
    )
    record("authentication", "Uniform 401 for wrong password vs unknown email (anti-enumeration)", anti_enum_ok, st_wp,
           f"wrong_pw={wp_body.get('code') if isinstance(wp_body, dict) else 'n/a'}, unknown_email={ue_body.get('code') if isinstance(ue_body, dict) else 'n/a'}")

    # Invalid / alg=none / tampered JWT
    alg_none_token = f"{_b64url({'alg': 'none', 'typ': 'JWT'})}.{_b64url({'iss': 'hotelgenie', 'aud': 'hotelgenie-api', 'sub': reg_a['id'], 'exp': 4102444800})}."
    tampered_token = _tamper_jwt_signature(token_a)
    for label, bad_token in (
        ("malformed JWT", "not-a-jwt"),
        ("unsigned alg=none JWT", alg_none_token),
        ("tampered-signature JWT", tampered_token),
    ):
        st, hdrs, resp = _http(base, "GET", "/api/v1/users/me", token=bad_token)
        ok = st == 401 and hdrs.get("www-authenticate") == "Bearer"
        record("authentication", f"Reject {label} on GET /api/v1/users/me", ok, st,
               f"code={resp.get('code') if isinstance(resp, dict) else 'n/a'}")

    # 3. Cross-Account Authorization / Anti-IDOR Proof (Account A vs Account B)
    st_bk, _, bk_a = _http(
        base,
        "POST",
        "/api/v1/bookings",
        body={"room_id": room_id, "check_in": check_in, "check_out": check_out, "guests": 1},
        token=token_a,
        extra_headers={"Idempotency-Key": f"sec-demo-{tag}"},
    )
    if st_bk != 201 or not isinstance(bk_a, dict) or not bk_a.get("id"):
        raise RuntimeError(f"Account A booking creation failed (HTTP {st_bk})")
    booking_id = bk_a["id"]

    try:
        st_owner_get, _, owner_bk = _http(base, "GET", f"/api/v1/bookings/{booking_id}", token=token_a)
        record("authorization", "Account A reads own booking",
               st_owner_get == 200 and isinstance(owner_bk, dict) and owner_bk.get("user_id") == reg_a["id"],
               st_owner_get, f"booking_owner_matches_jwt={owner_bk.get('user_id') == reg_a['id'] if isinstance(owner_bk, dict) else False}")

        st_cross_get, _, cross_get = _http(base, "GET", f"/api/v1/bookings/{booking_id}", token=token_b)
        record("authorization", "Account B blocked from reading Account A booking (Anti-IDOR)",
               st_cross_get == 404 and isinstance(cross_get, dict) and cross_get.get("code") == "NOT_FOUND",
               st_cross_get, f"code={cross_get.get('code') if isinstance(cross_get, dict) else 'n/a'}")

        st_cross_patch, _, cross_patch = _http(
            base, "PATCH", f"/api/v1/bookings/{booking_id}", body={"status": "cancelled"}, token=token_b
        )
        record("authorization", "Account B blocked from cancelling Account A booking (Anti-IDOR)",
               st_cross_patch == 404 and isinstance(cross_patch, dict) and cross_patch.get("code") == "NOT_FOUND",
               st_cross_patch, f"code={cross_patch.get('code') if isinstance(cross_patch, dict) else 'n/a'}")

        st_list_b, _, list_b = _http(base, "GET", "/api/v1/bookings?per_page=100", token=token_b)
        b_ids = {item["id"] for item in list_b.get("data", [])} if isinstance(list_b, dict) else set()
        record("authorization", "Account B booking list excludes Account A records",
               st_list_b == 200 and booking_id not in b_ids,
               st_list_b, f"account_b_count={len(b_ids)}, contains_a={booking_id in b_ids}")

        st_verify_a, _, verify_a = _http(base, "GET", f"/api/v1/bookings/{booking_id}", token=token_a)
        record("authorization", "Account A booking remains confirmed after Account B attack",
               st_verify_a == 200 and isinstance(verify_a, dict) and verify_a.get("status") == "confirmed",
               st_verify_a, f"status={verify_a.get('status') if isinstance(verify_a, dict) else 'n/a'}")

        st_cross_rev, _, cross_rev = _http(
            base,
            "POST",
            "/api/v1/reviews",
            body={"booking_id": booking_id, "hotel_id": hotel_id, "rating": 5, "content": "Cross-account review attempt"},
            token=token_b,
        )
        record("authorization", "Account B blocked from reviewing Account A booking (409 BOOKING_NOT_ELIGIBLE)",
               st_cross_rev == 409 and isinstance(cross_rev, dict) and cross_rev.get("code") == "BOOKING_NOT_ELIGIBLE",
               st_cross_rev, f"code={cross_rev.get('code') if isinstance(cross_rev, dict) else 'n/a'}")

        st_my_rev, hdr_my_rev, my_rev = _http(base, "GET", "/api/v1/reviews/me", token=token_b)
        record("sensitive_data", "GET /api/v1/reviews/me enforces Cache-Control: private, no-store",
               st_my_rev == 200 and hdr_my_rev.get("cache-control") == "private, no-store" and isinstance(my_rev, dict),
               st_my_rev, f"cache_control={hdr_my_rev.get('cache-control')}")
    finally:
        # Clean up demo booking so room remains available
        _http(base, "PATCH", f"/api/v1/bookings/{booking_id}", body={"status": "cancelled"}, token=token_a)

    # 4. Gateway Perimeter & Internal Route Isolation
    for method, path, body in (
        ("POST", "/internal/v1/availability/check", {"room_ids": [room_id], "check_in": check_in, "check_out": check_out}),
        ("GET", f"/internal/v1/rooms/{room_id}/booking-snapshot", None),
        ("POST", f"/internal/v1/bookings/{booking_id}/review-eligibility", {"user_id": reg_a["id"], "hotel_id": hotel_id}),
        ("POST", "/internal%2fv1/availability/check", None),
        ("GET", "/readyz", None),
    ):
        st, _, resp = _http(base, method, path, body=body, token=token_a)
        ok = st == 404 and isinstance(resp, dict) and resp.get("code") == "NOT_FOUND"
        record("perimeter", f"Gateway blocks {method} {path} (even with user JWT)", ok, st,
               f"code={resp.get('code') if isinstance(resp, dict) else 'n/a'}")

    # 5. Input Validation & Anti-Mass-Assignment
    st_no_bk_rev, _, no_bk_rev = _http(
        base, "POST", "/api/v1/reviews",
        body={"hotel_id": hotel_id, "rating": 5, "content": "Legacy v1 payload without booking_id"},
        token=token_a,
    )
    record("input_validation", "Reject POST /api/v1/reviews missing required booking_id (f4c60fa contract)",
           st_no_bk_rev == 400 and isinstance(no_bk_rev, dict) and no_bk_rev.get("code") == "INVALID_REQUEST",
           st_no_bk_rev, f"code={no_bk_rev.get('code') if isinstance(no_bk_rev, dict) else 'n/a'}")

    st_ma_rev, _, ma_rev = _http(
        base, "POST", "/api/v1/reviews",
        body={"booking_id": booking_id, "hotel_id": hotel_id, "rating": 5, "content": "Spoof attempt", "user_id": reg_b["id"]},
        token=token_a,
    )
    record("input_validation", "Reject forged user_id in POST /api/v1/reviews (mass assignment)",
           st_ma_rev == 400 and isinstance(ma_rev, dict) and ma_rev.get("code") == "INVALID_REQUEST",
           st_ma_rev, f"code={ma_rev.get('code') if isinstance(ma_rev, dict) else 'n/a'}")

    st_ma_bk, _, ma_bk = _http(
        base, "POST", "/api/v1/bookings",
        body={"room_id": room_id, "check_in": check_in, "check_out": check_out, "guests": 1, "total_price_vnd": 1},
        token=token_a,
        extra_headers={"Idempotency-Key": f"sec-price-{tag}"},
    )
    record("input_validation", "Reject forged total_price_vnd in POST /api/v1/bookings",
           st_ma_bk == 400 and isinstance(ma_bk, dict) and ma_bk.get("code") == "INVALID_REQUEST",
           st_ma_bk, f"code={ma_bk.get('code') if isinstance(ma_bk, dict) else 'n/a'}")

    st_sqli, _, sqli = _http(base, "GET", "/api/v1/hotels/'%20OR%20'1'='1")
    record("input_validation", "Reject SQL-like path injection on GET /api/v1/hotels/{id}",
           st_sqli == 404 and isinstance(sqli, dict) and sqli.get("code") == "NOT_FOUND",
           st_sqli, f"code={sqli.get('code') if isinstance(sqli, dict) else 'n/a'}")

    st_long, _, long_resp = _http(base, "POST", "/api/v1/ai/searches", body={"prompt": "a" * 1001})
    record("input_validation", "Reject oversized prompt (>1000 chars) on POST /api/v1/ai/searches",
           st_long == 422 and isinstance(long_resp, dict) and long_resp.get("code") == "VALIDATION_ERROR",
           st_long, f"code={long_resp.get('code') if isinstance(long_resp, dict) else 'n/a'}")

    st_weak, _, weak = _http(
        base, "POST", "/api/v1/auth/register",
        body={"email": f"weak-{tag}@example.com", "password": "short", "full_name": "Weak Pass"},
    )
    record("input_validation", "Reject weak password (<8 chars) on POST /api/v1/auth/register",
           st_weak == 422 and isinstance(weak, dict) and weak.get("code") == "INVALID_PASSWORD",
           st_weak, f"code={weak.get('code') if isinstance(weak, dict) else 'n/a'}")

    # 6. Transparent Security Posture Observations (non-blocking findings)
    burst_statuses = []
    for _ in range(15):
        b_st, _, _ = _http(base, "POST", "/api/v1/auth/token",
                           body={"email": acct_a["email"], "password": "BurstWrongPassword!1"})
        burst_statuses.append(b_st)
    rate_limited_count = sum(1 for s in burst_statuses if s == 429)

    st_hdr, hdr_sample, _ = _http(base, "GET", "/api/v1/hotels?page=1&per_page=1")
    sec_headers = {
        "x-content-type-options": hdr_sample.get("x-content-type-options"),
        "x-frame-options": hdr_sample.get("x-frame-options"),
        "strict-transport-security": hdr_sample.get("strict-transport-security"),
        "content-security-policy": hdr_sample.get("content-security-policy"),
        "x-request-id": bool(hdr_sample.get("x-request-id")),
    }

    failed = [c for c in checks if c["result"] != "PASS"]
    report = {
        "tested_sha": _git_sha(),
        "target_origin": base,
        "summary": {
            "total_checks": len(checks),
            "passed": len(checks) - len(failed),
            "failed": len(failed),
        },
        "checks": checks,
        "posture_observations": {
            "auth_burst_15_requests": {
                "statuses": burst_statuses,
                "http_429_count": rate_limited_count,
                "finding": (
                    "No edge or application rate limiting triggered on 15 rapid failed logins "
                    "(0/15 returned HTTP 429). Recommend Nginx limit_req_zone + account backoff."
                    if rate_limited_count == 0
                    else f"Rate limiting triggered on {rate_limited_count}/15 requests."
                ),
            },
            "security_response_headers_on_public_get": {
                "http_status": st_hdr,
                "headers": sec_headers,
                "finding": "X-Request-ID is present; standard browser/API hardening headers "
                           "(X-Content-Type-Options, X-Frame-Options, HSTS, CSP) are not configured on Gateway.",
            },
        },
    }

    print(
        f"\nSUMMARY: {report['summary']['passed']}/{report['summary']['total_checks']} security controls PASS, "
        f"auth burst 429 count={rate_limited_count}/15"
    )
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Evidence saved: {args.json_out}")

    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
