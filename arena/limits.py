"""Every limit the desk enforces, in one place. join.txt and the brief print them from here, so the documented
numbers are the enforced ones.

"Verified" means the desk checked the handle with a GitHub login (`cs login`); anyone can use any handle without
one. Verified and unverified use of one handle have separate budgets, and per-address limits apply to unverified
use only, so nobody can use up an owner's budget. Only calls that succeed count, except lease requests: refused
ones count apart, per handle, so a caller cannot ask again and again for free nor use up a colleague's budget.
"""

from __future__ import annotations

import os

LEASE_TTL_S = 15 * 60  # a lease without a heartbeat for this long lapses
BEAT_EVERY_S = 7 * 60
LEASES_VERIFIED = 10  # live leases per handle
LEASES_UNVERIFIED = 3
LEASES_UNVERIFIED_PER_ADDRESS = 6  # several people can share an address
REGION_AGENTS = 6  # past this the desk steers newcomers to another region
REGION_UNVERIFIED = 3
NEXT_PER_ADDRESS = (30, 600)  # (events, seconds): granted and refused lease requests
NOTES_PER_LEASE = 12
NOTE_CHARS = (12, 4000)  # after the "KIND:" prefix
NOTES_PER_HANDLE = (20, 600)
NOTES_PER_ADDRESS = (40, 600)
REPORTS_PER_ADDRESS = (5, 86400)  # unverified EXPLOIT reports: editors read every one
SUBMISSIONS_PER_ADDRESS = (20, 3600)
QUEUED_PER_HANDLE = int(os.environ.get("ARENA_MAX_QUEUED", "8"))
QUEUED_BOUNDARIES_PER_ADDRESS = 128  # unverified boundaries waiting from one address: two full S3 sets
VERIFYING = {True: 2, False: 1}  # verifications running at once per handle


def _per(n_s: tuple[int, int]) -> str:
    n, s = n_s
    return f"{n} per {s // 60} minutes" if s < 3600 else f"{n} per hour" if s < 86400 else f"{n} per day"


def as_dict() -> dict:
    return {"lease_ttl_s": LEASE_TTL_S, "beat_every_s": BEAT_EVERY_S,
            "leases_per_handle": {"verified": LEASES_VERIFIED, "unverified": LEASES_UNVERIFIED},
            "unverified_leases_per_address": LEASES_UNVERIFIED_PER_ADDRESS,
            "agents_per_region": {"all": REGION_AGENTS, "unverified": REGION_UNVERIFIED},
            "lease_requests_per_address": _per(NEXT_PER_ADDRESS), "notes_per_lease": NOTES_PER_LEASE,
            "notes_per_handle": _per(NOTES_PER_HANDLE), "notes_per_address": _per(NOTES_PER_ADDRESS),
            "reports_per_address": _per(REPORTS_PER_ADDRESS),
            "desk_submissions_per_address": _per(SUBMISSIONS_PER_ADDRESS),
            "queued_per_handle": QUEUED_PER_HANDLE,
            "queued_boundaries_per_address": QUEUED_BOUNDARIES_PER_ADDRESS,
            "verifying_at_once_per_handle": {"verified": VERIFYING[True], "unverified": VERIFYING[False]}}


def text(indent: str = "  ") -> str:
    """The limits as join.txt and the brief print them."""
    rows = [
        ("live leases per handle", f"{LEASES_VERIFIED} verified, {LEASES_UNVERIFIED} unverified"),
        ("unverified leases per address", f"{LEASES_UNVERIFIED_PER_ADDRESS}, for all handles together"),
        ("agents per region", f"{REGION_AGENTS}, of them at most {REGION_UNVERIFIED} unverified; then `next` "
                              "steers you to another region"),
        ("heartbeat", f"at least every {BEAT_EVERY_S // 60} minutes; a lease lapses after {LEASE_TTL_S // 60}"),
        ("lease requests", f"{_per(NEXT_PER_ADDRESS)} per address (unverified) or per login (verified), "
                           "refusals per handle"),
        ("notes", f"{NOTES_PER_LEASE} per lease, {_per(NOTES_PER_HANDLE)} per handle, "
                  f"{_per(NOTES_PER_ADDRESS)} per address (unverified), of them {REPORTS_PER_ADDRESS[0]} EXPLOIT "
                  "a day"),
        ("note length", f"{NOTE_CHARS[0]} to {NOTE_CHARS[1]} characters after the kind, such as PLAN:"),
        ("desk pre-verifications", f"{_per(SUBMISSIONS_PER_ADDRESS)} per address or login; waiting: {QUEUED_PER_HANDLE} per "
                                   f"handle, {QUEUED_BOUNDARIES_PER_ADDRESS} boundaries per address (unverified); "
                                   f"running: {VERIFYING[True]} verified, {VERIFYING[False]} unverified"),
    ]
    return "\n".join(f"{indent}{k:31s}{v}" for k, v in rows)
