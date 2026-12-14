"""Storefront domains (blueprint §4.5): a platform subdomain per brand plus verified custom domains.

An agency asks for a custom domain; platform staff approve it (or reject it with a reason) before the agency is shown
the DNS records. Staff adding a domain for a brand approve it as they add it. The domain is proven by a TXT record
`_flyzenia-verify.<domain>` = `flyzenia-verify=<token>` and served by an A record to the edge's IP (or a CNAME to
the edge's host name). The edge (e.g. Caddy on-demand TLS) asks `tls_allowed` before issuing a certificate,
so certificates exist only for verified domains of active brands.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.core import audit
from app.core.config import get_settings
from app.core.db import UnitOfWork
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.jobs import job
from app.core.logging import get_logger
from app.core.runtime import runtime
from app.modules.notifications.service import queue_email
from app.modules.whitelabel.schemas import DnsRecord, DomainOut, DomainRequest

log = get_logger(__name__)

LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
DOMAIN_RE = re.compile(rf"^(?:{LABEL}\.)+[a-z]{{2,63}}$")
VERIFY_PREFIX = "_flyzenia-verify"
GIVE_UP_AFTER = timedelta(days=3)
MOCK_SUFFIXES = (".localhost", ".test")
RESERVED = ("flyzenia.", "localhost")


def normalise(domain: str) -> str:
    d = domain.strip().lower().rstrip(".")
    d = re.sub(r"^https?://", "", d).split("/", 1)[0].split(":", 1)[0]
    if d.startswith("www.") and d.count(".") == 1:
        raise Unprocessable("Give the full host name, e.g. www.example.com")
    if not DOMAIN_RE.match(d) or len(d) > 253:
        raise Unprocessable("That is not a valid host name", extra={"code": "invalid_domain"})
    return d


def txt_name(domain: str) -> str:
    return f"{VERIFY_PREFIX}.{domain}"


def txt_value(token: str) -> str:
    return f"flyzenia-verify={token}"


def platform_domain(code: str) -> str:
    return f"{code}.{get_settings().white_label_base_domain}"


NOT_APPROVED = ("requested", "rejected")


def dns_records(domain: str, token: str) -> list[DnsRecord]:
    """An A record to the edge's IP (when configured) with the CNAME as the alternative, and the TXT proof."""
    settings = get_settings()
    records = [DnsRecord(type="A", name=domain, value=settings.edge_ip)] if settings.edge_ip else []
    records.append(DnsRecord(type="CNAME", name=domain, value=settings.edge_hostname, alternative=bool(records)))
    records.append(DnsRecord(type="TXT", name=txt_name(domain), value=txt_value(token)))
    return records


def _records(r: Any) -> list[DnsRecord]:
    if r.kind == "platform" or r.status in NOT_APPROVED:
        return []
    return dns_records(str(r.domain), r.verification_token)


CERT_EXPIRING = timedelta(days=14)


def certificate_state(r: Any, now: datetime | None = None) -> str:
    """not_applicable (platform or unverified), waiting (no certificate seen yet), active, expiring or error."""
    if r.kind == "platform" or r.status != "verified":
        return "not_applicable"
    now = now or datetime.now(UTC)
    if r.cert_expires_at is not None and r.cert_error is None:
        if r.cert_expires_at <= now:
            return "error"
        return "expiring" if r.cert_expires_at - now < CERT_EXPIRING else "active"
    # The edge issues the certificate on the first visit, so allow an hour after verification.
    settling = r.cert_checked_at is None or r.cert_checked_at - r.verified_at < timedelta(hours=1)
    return "waiting" if settling or not r.cert_error else "error"


def _fields(r: Any) -> dict[str, Any]:
    state = certificate_state(r)
    return dict(id=r.id, domain=str(r.domain), kind=r.kind, status=r.status, is_primary=r.is_primary,
                     verified_at=r.verified_at, last_checked_at=r.last_checked_at, check_attempts=r.check_attempts,
                     last_error=r.last_error, created_at=r.created_at, dns_records=_records(r),
                     certificate=state, certificate_expires_at=r.cert_expires_at, certificate_issuer=r.cert_issuer,
                     certificate_checked_at=r.cert_checked_at,
                     certificate_error=r.cert_error if state in ("error", "waiting") else None,
                     reviewed_at=r.reviewed_at, review_note=r.review_note)


def _out(r: Any) -> DomainOut:
    return DomainOut(**_fields(r))


async def list_domains(uow: UnitOfWork, tenant_id: UUID) -> list[DomainOut]:
    async with uow.system():
        rows = (await uow.execute(
            """select * from public.tenant_domains where tenant_id = :t
               order by is_primary desc, kind, created_at""", {"t": tenant_id})).all()
    return [_out(r) for r in rows]


async def _domain(uow: UnitOfWork, tenant_id: UUID, domain_id: UUID, *, lock: bool = False) -> Any:
    row = (await uow.execute(
        "select * from public.tenant_domains where id = :id and tenant_id = :t" + (" for update" if lock else ""),
        {"id": domain_id, "t": tenant_id})).first()
    if row is None:
        raise NotFound("Domain not found")
    return row


# ------------------------------------------------------------- verification --
async def lookup_txt(name: str) -> list[str]:
    """TXT strings at `name` (empty if none). Mock mode answers for .localhost / .test names only."""
    settings = get_settings()
    if settings.domain_verification == "mock":
        return ["<mock: correctly configured>"] if name.endswith(MOCK_SUFFIXES) else []
    import dns.asyncresolver
    import dns.exception
    import dns.resolver

    try:
        answer = await dns.asyncresolver.resolve(name, "TXT", lifetime=5)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except dns.exception.DNSException as exc:
        raise RuntimeError(f"DNS lookup failed: {type(exc).__name__}") from exc
    return [b"".join(r.strings).decode("utf-8", "replace") for r in answer]


async def check_record(domain: str, token: str) -> str | None:
    """None if the TXT record is published, else why not."""
    try:
        values = await lookup_txt(txt_name(domain))
    except RuntimeError as exc:
        return str(exc)
    if get_settings().domain_verification == "mock" and values:
        return None
    if txt_value(token) in values:
        return None
    found = "has another value" if values else "not found"
    return f"TXT record {txt_name(domain)} {found}"


async def _check(uow: UnitOfWork, row: Any) -> bool:
    problem = await check_record(str(row.domain), row.verification_token)
    now = datetime.now(UTC)
    if problem is None:
        await uow.execute(
            """update public.tenant_domains set status = 'verified', verified_at = :now, last_checked_at = :now,
                      check_attempts = check_attempts + 1, last_error = null where id = :id""",
            {"id": row.id, "now": now})
        log.info("domain_verified", domain=str(row.domain))
        return True
    started = max(row.created_at, row.reviewed_at or row.created_at)
    give_up = now - started > GIVE_UP_AFTER
    await uow.execute(
        """update public.tenant_domains set last_checked_at = :now, check_attempts = check_attempts + 1,
                  last_error = :e, status = case when :give_up then 'failed' else status end where id = :id""",
        {"id": row.id, "now": now, "e": problem[:300], "give_up": give_up})
    return False


async def verify_now(uow: UnitOfWork, tenant_id: UUID, domain_id: UUID) -> DomainOut:
    """Check a custom domain's TXT record now. A failed domain is given another three days."""
    async with uow.system():
        row = await _domain(uow, tenant_id, domain_id, lock=True)
        if row.status == "verified":
            return _out(row)
        if row.status in NOT_APPROVED:
            raise Conflict("Flyzenia has not approved this domain yet", extra={"code": "domain_not_approved"})
        if row.status == "failed":
            await uow.execute("update public.tenant_domains set status = 'pending', created_at = now() where id = :id",
                              {"id": domain_id})
            row = await _domain(uow, tenant_id, domain_id)
        ok = await _check(uow, row)
        row = await _domain(uow, tenant_id, domain_id)
    if ok:
        await audit.record(uow, action="tenant.domain_verified", resource_type="tenant", resource_id=tenant_id,
                           tenant_id=tenant_id, after={"domain": str(row.domain)})
    return _out(row)


@job("tenants.verify_domains")
async def verify_pending() -> str:
    """Every 5 minutes: re-check pending custom domains (backing off as attempts grow)."""
    verified = 0
    async with runtime().db.unit_of_work(None) as uow:
        rows = (await uow.execute(
            """select * from public.tenant_domains where status = 'pending' and kind = 'custom'
                 and (last_checked_at is null
                      or last_checked_at < now() - least(check_attempts, 12) * interval '5 minutes')
               order by last_checked_at nulls first limit 100 for update skip locked""")).all()
        for row in rows:
            verified += await _check(uow, row)
    if rows:
        log.info("verify_domains", checked=len(rows), verified=verified)
    return f"{verified}/{len(rows)} verified"


# ------------------------------------------------------------- certificates --
async def fetch_certificate(domain: str) -> tuple[datetime | None, str | None, str | None]:
    """(expires_at, issuer, error) of the certificate served for `domain` on port 443.
    Mock mode answers for .localhost / .test names with a 90-day certificate."""
    if get_settings().domain_verification == "mock":
        if domain.endswith(MOCK_SUFFIXES):
            return datetime.now(UTC) + timedelta(days=90), "Mock CA", None
        return None, None, "No certificate (mock mode only serves .localhost and .test)"
    import asyncio
    import ssl

    ctx = ssl.create_default_context()
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(domain, 443, ssl=ctx, server_hostname=domain), timeout=10)
    except ssl.SSLCertVerificationError as exc:
        return None, None, f"Certificate not valid: {exc.verify_message}"[:300]
    except (OSError, TimeoutError) as exc:
        return None, None, f"Could not connect over HTTPS: {type(exc).__name__}"[:300]
    try:
        cert = writer.get_extra_info("peercert") or {}
    finally:
        writer.close()
    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), UTC) if "notAfter" in cert else None
    issuer = next((v for rdn in cert.get("issuer", ()) for k, v in rdn if k in ("organizationName", "commonName")),
                  None)
    return expires, issuer, None if expires else "The server sent no certificate"


async def _check_cert(uow: UnitOfWork, row: Any) -> None:
    expires, issuer, error = await fetch_certificate(str(row.domain))
    await uow.execute(
        """update public.tenant_domains set cert_checked_at = now(), cert_expires_at = :x, cert_issuer = :i,
                  cert_error = :e where id = :id""",
        {"id": row.id, "x": expires, "i": issuer[:200] if issuer else None, "e": error})


async def check_certificate_now(uow: UnitOfWork, tenant_id: UUID, domain_id: UUID) -> DomainOut:
    async with uow.system():
        row = await _domain(uow, tenant_id, domain_id, lock=True)
        if row.kind != "custom" or row.status != "verified":
            raise Conflict("Only verified custom domains have a certificate to check", extra={"code": "not_verified"})
        await _check_cert(uow, row)
        return _out(await _domain(uow, tenant_id, domain_id))


@job("tenants.check_certificates")
async def check_certificates() -> str:
    """Daily (and hourly for new domains): record each verified custom domain's certificate expiry."""
    async with runtime().db.unit_of_work(None) as uow:
        rows = (await uow.execute(
            """select * from public.tenant_domains where status = 'verified' and kind = 'custom'
                 and (cert_checked_at is null or cert_checked_at < now() - interval '20 hours'
                      or (cert_expires_at is null and cert_checked_at < now() - interval '1 hour'))
               order by cert_checked_at nulls first limit 200 for update skip locked""")).all()
        for row in rows:
            await _check_cert(uow, row)
    return f"{len(rows)} checked"


# ------------------------------------------------------------------ changes --
async def add_domain(uow: UnitOfWork, tenant_id: UUID, domain: str, *, max_custom: int | None,
                     approved: bool = False) -> DomainOut:
    """The agency asks for a domain (`requested`, shown to platform staff for approval). Staff adding a domain
    for a brand pass `approved`, so the DNS records are shown at once. The agency needs a logo first."""
    assert uow.principal is not None
    d = normalise(domain)
    base = get_settings().white_label_base_domain
    if d == base or d.endswith("." + base) or d.startswith(RESERVED):
        raise Unprocessable("That name is reserved by the platform", extra={"code": "reserved_domain"})
    async with uow.system():
        if not approved:
            brand = (await uow.execute(
                "select display_name, logo_path from public.tenant_branding where tenant_id = :t",
                {"t": tenant_id})).first()
            if brand is None or not brand.logo_path or not (brand.display_name or "").strip():
                raise Conflict("Add your logo and brand name under Theme & settings before asking for a domain",
                               extra={"code": "branding_incomplete"})
        taken = (await uow.execute("select id, status from public.tenant_domains where domain = :d for update",
                                   {"d": d})).first()
        if taken is not None and taken.status != "rejected":
            raise Conflict("That domain is already registered", extra={"code": "domain_taken"})
        if taken is not None:  # a rejected request does not keep the name: ask again or let another brand have it
            await uow.execute("delete from public.tenant_domains where id = :id", {"id": taken.id})
        count = (await uow.execute(
            """select count(*) from public.tenant_domains
               where tenant_id = :t and kind = 'custom' and status <> 'rejected'""",
            {"t": tenant_id})).scalar_one()
        if max_custom is not None and count >= max_custom:
            raise Conflict(f"Your plan allows {max_custom} custom domain(s)", extra={"code": "domain_limit"})
        row = (await uow.execute(
            """insert into public.tenant_domains (tenant_id, domain, kind, status, created_by, reviewed_by,
                                                  reviewed_at)
               values (:t, :d, 'custom', :st, :by, case when :ok then cast(:by as uuid) end,
                       case when :ok then now() end) returning *""",
            {"t": tenant_id, "d": d, "by": uow.principal.user_id, "ok": approved,
             "st": "pending" if approved else "requested"})).first()
    await audit.record(uow, action="tenant.domain_added" if approved else "tenant.domain_requested",
                       resource_type="tenant", resource_id=tenant_id, tenant_id=tenant_id, after={"domain": d})
    return _out(row)


# ----------------------------------------------------------------- approval --
REQUEST_SQL = """
    select d.*, t.code as tenant_code, t.name as tenant_name, t.status::text as tenant_status,
           t.contact_email, b.display_name, b.logo_path, u.email::text as requested_by
    from public.tenant_domains d
    join public.tenants t on t.id = d.tenant_id
    join public.tenant_branding b on b.tenant_id = d.tenant_id
    left join public.user_profiles u on u.id = d.created_by
    where d.kind = 'custom'"""


def _request(r: Any) -> DomainRequest:
    from app.modules.whitelabel.brands import logo_url  # brands imports this module

    return DomainRequest(**_fields(r), tenant_id=r.tenant_id, tenant_code=r.tenant_code, tenant_name=r.tenant_name,
                         tenant_status=r.tenant_status, logo_url=logo_url(r.logo_path), display_name=r.display_name,
                         requested_by=r.requested_by)


async def list_requests(uow: UnitOfWork, status: str | None) -> list[DomainRequest]:
    """Custom domains across every brand, oldest request first (platform staff)."""
    async with uow.system():
        rows = (await uow.execute(
            REQUEST_SQL + " and (cast(:s as text) is null or d.status = :s) order by d.created_at limit 500",
            {"s": status})).all()
    return [_request(r) for r in rows]


async def _review(uow: UnitOfWork, domain_id: UUID) -> Any:
    row = (await uow.execute(REQUEST_SQL + " and d.id = :id for update of d", {"id": domain_id})).first()
    if row is None:
        raise NotFound("Domain not found")
    if row.status != "requested":
        raise Conflict("This domain has already been reviewed", extra={"code": "already_reviewed"})
    return row


async def approve(uow: UnitOfWork, domain_id: UUID, note: str | None) -> DomainRequest:
    """Approve an agency's domain: it moves to `pending` and the agency is emailed the DNS records."""
    assert uow.principal is not None
    async with uow.system():
        row = await _review(uow, domain_id)
        await uow.execute(
            """update public.tenant_domains set status = 'pending', reviewed_by = :by, reviewed_at = now(),
                      review_note = :n, last_error = null where id = :id""",
            {"id": domain_id, "by": uow.principal.user_id, "n": note})
        row = (await uow.execute(REQUEST_SQL + " and d.id = :id", {"id": domain_id})).one()
    records = "\n".join(f"  {r.type:<5} {r.name}  ->  {r.value}" + ("   (or, instead of the A record)"
                                                                  if r.alternative else "")
                         for r in dns_records(str(row.domain), row.verification_token))
    if row.contact_email:
        await queue_email(uow, tenant_id=row.tenant_id, template="domain_approved", recipient=str(row.contact_email),
                          payload={"name": row.tenant_name, "domain": str(row.domain), "records": records},
                          dedupe_key=f"domain-approved:{domain_id}")
    await audit.record(uow, action="tenant.domain_approved", resource_type="tenant", resource_id=row.tenant_id,
                       tenant_id=row.tenant_id, after={"domain": str(row.domain), "note": note})
    return _request(row)


async def reject(uow: UnitOfWork, domain_id: UUID, reason: str) -> DomainRequest:
    """Turn down an agency's domain with a reason they see; they may ask again (or for another name)."""
    assert uow.principal is not None
    async with uow.system():
        row = await _review(uow, domain_id)
        await uow.execute(
            """update public.tenant_domains set status = 'rejected', reviewed_by = :by, reviewed_at = now(),
                      review_note = :n where id = :id""",
            {"id": domain_id, "by": uow.principal.user_id, "n": reason})
        row = (await uow.execute(REQUEST_SQL + " and d.id = :id", {"id": domain_id})).one()
    if row.contact_email:
        await queue_email(uow, tenant_id=row.tenant_id, template="domain_rejected", recipient=str(row.contact_email),
                          payload={"name": row.tenant_name, "domain": str(row.domain), "reason": reason},
                          dedupe_key=f"domain-rejected:{domain_id}:{row.reviewed_at.isoformat()}")
    await audit.record(uow, action="tenant.domain_rejected", resource_type="tenant", resource_id=row.tenant_id,
                       tenant_id=row.tenant_id, after={"domain": str(row.domain), "reason": reason})
    return _request(row)


async def make_primary(uow: UnitOfWork, tenant_id: UUID, domain_id: UUID) -> list[DomainOut]:
    async with uow.system():
        row = await _domain(uow, tenant_id, domain_id, lock=True)
        if row.status != "verified":
            raise Conflict("Only a verified domain can be the primary one", extra={"code": "domain_unverified"})
        await uow.execute("update public.tenant_domains set is_primary = false where tenant_id = :t and is_primary",
                          {"t": tenant_id})
        await uow.execute("update public.tenant_domains set is_primary = true where id = :id", {"id": domain_id})
    await audit.record(uow, action="tenant.domain_primary", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, after={"domain": str(row.domain)})
    return await list_domains(uow, tenant_id)


async def remove_domain(uow: UnitOfWork, tenant_id: UUID, domain_id: UUID) -> list[DomainOut]:
    async with uow.system():
        row = await _domain(uow, tenant_id, domain_id, lock=True)
        if row.kind == "platform":
            raise Conflict("The platform subdomain cannot be removed", extra={"code": "platform_domain"})
        if row.is_primary:
            raise Conflict("Make another domain primary first", extra={"code": "primary_domain"})
        await uow.execute("delete from public.tenant_domains where id = :id", {"id": domain_id})
    await audit.record(uow, action="tenant.domain_removed", resource_type="tenant", resource_id=tenant_id,
                       tenant_id=tenant_id, before={"domain": str(row.domain)})
    return await list_domains(uow, tenant_id)


async def tls_allowed(uow: UnitOfWork, domain: str) -> bool:
    """For the edge's on-demand TLS: only verified domains of active brands get certificates."""
    try:
        d = normalise(domain)
    except Unprocessable:
        return False
    async with uow.system():
        return (await uow.execute(
            """update public.tenant_domains d set tls_requested_at = coalesce(d.tls_requested_at, now())
               from public.tenants t where t.id = d.tenant_id
                 and d.domain = :d and d.status = 'verified' and t.status = 'active'
               returning 1""", {"d": d})).first() is not None

