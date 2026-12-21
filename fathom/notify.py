"""Email notifications (SPEC FR-AIM-110..113, §4.26, §5.30).

Mail goes out with ``smtplib`` to the relay named by ``FATHOM_SMTP_*``; without ``FATHOM_SMTP_HOST``
email is off. Three kinds of mail:

- the **daily digest** (overdue loans, low stock, contracts and licences at the 30 / 60 / 90-day
  marks), once a day at ``settings.notify.hour`` server-local time, per recipient filtered by
  inventory role and preferences;
- **damage reports**, sent from a background thread right after the write;
- optional **borrower reminders**, one a day to each person with an email and an overdue loan.

``<data>/inventory/notify.json`` holds the digest state (last day run, marks already mailed);
``<data>/inventory/outbox.jsonl`` logs every send or failure (recipients, subject, error; never a
body or a credential). No email carries a cost, price or licence key.
"""

from __future__ import annotations

import json
import os
import smtplib
import ssl
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from . import contracts, inventory_access, inventory_catalog, people, shelf, stock, users
from .inventory_store import now, shelf_dir
from .project import _atomic_write_json

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows has no fcntl; one process is assumed there
    fcntl = None  # type: ignore[assignment]

MARKS = (30, 60, 90)
TLS_MODES = ("starttls", "ssl", "none")
DAMAGE_TO = ("managers", "technicians", "none")
# Preference → the inventory capability a recipient needs for it to apply at all.
PREF_CAP = {"overdue": "manage", "low_stock": "edit", "expiring": "edit", "damage": "manage"}
OUTBOX_KEEP = 2000
TIMEOUT = 20

_started = False
_start_lock = threading.Lock()
_outbox_lock = threading.Lock()
_stops: List[threading.Event] = []


class NotifyError(Exception):
    pass


# ------------------------------------------------------------------ configuration


def config() -> Dict[str, Any]:
    """The relay from the environment; ``password`` is only read here and never returned by an API."""
    tls = (os.environ.get("FATHOM_SMTP_TLS") or "starttls").strip().lower()
    host = (os.environ.get("FATHOM_SMTP_HOST") or "").strip()
    try:
        port = int(os.environ.get("FATHOM_SMTP_PORT") or (465 if tls == "ssl" else 587))
    except ValueError:
        port = 587
    user = (os.environ.get("FATHOM_SMTP_USER") or "").strip()
    sender = (os.environ.get("FATHOM_SMTP_FROM") or user or (f"fathom@{host}" if host else "")).strip()
    return {"host": host, "port": port, "tls": tls if tls in TLS_MODES else "starttls", "user": user,
            "password": os.environ.get("FATHOM_SMTP_PASSWORD") or "", "from": sender}


def enabled() -> bool:
    return bool(config()["host"])


def public_config() -> Dict[str, Any]:
    c = config()
    return {"enabled": bool(c["host"]), "host": c["host"], "port": c["port"], "tls": c["tls"], "from": c["from"],
            "auth": bool(c["user"])}


def settings() -> Dict[str, Any]:
    return dict(inventory_catalog.settings().get("notify") or {})


def base_url() -> str:
    return (os.environ.get("FATHOM_PUBLIC_URL") or "").strip().rstrip("/")


def link(hash_path: str) -> str:
    b = base_url()
    return f"{b}/assets#/{hash_path}" if b else ""


# ------------------------------------------------------------------ preferences


def allowed(role: str) -> Dict[str, bool]:
    """Which preferences can apply to an inventory role."""
    caps = inventory_access.caps(role)
    return {k: cap in caps for k, cap in PREF_CAP.items()}


def prefs_for(user: Dict[str, Any]) -> Dict[str, bool]:
    """Effective preferences: the stored choice where the role allows it, else the role default (on)."""
    ok = allowed(inventory_access.role_of(user))
    stored = user.get("notify") if isinstance(user.get("notify"), dict) else {}
    return {k: bool(ok[k] and stored.get(k, True)) for k in PREF_CAP}


def recipients(pref: str) -> List[Dict[str, Any]]:
    return [u for u in users.mail_accounts() if prefs_for(u)[pref]]


# ------------------------------------------------------------------ outbox


def outbox_path() -> Path:
    return shelf_dir() / "outbox.jsonl"


def _log(kind: str, to: List[str], subject: str, ok: bool, error: str = "", dry_run: bool = False) -> Dict[str, Any]:
    row: Dict[str, Any] = {"at": now(), "kind": kind, "to": to, "subject": subject, "ok": ok}
    if error:
        row["error"] = error[:300]
    if dry_run:
        row["dry_run"] = True
    path = outbox_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _outbox_lock:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        if path.stat().st_size > OUTBOX_KEEP * 400:
            lines = path.read_text(encoding="utf-8").splitlines()[-OUTBOX_KEEP // 2:]
            tmp = path.with_suffix(".tmp")
            tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            os.replace(tmp, path)
    return row


def outbox(limit: int = 100) -> List[Dict[str, Any]]:
    """The newest ``limit`` outbox rows, newest first."""
    path = outbox_path()
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows[::-1]


# ------------------------------------------------------------------ sending


def _error_text(exc: BaseException) -> str:
    """The failure without anything the relay echoed back that could carry a credential."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return f"authentication failed ({exc.smtp_code})"
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"{type(exc).__name__} ({exc.smtp_code})"
    return f"{type(exc).__name__}: {exc}"[:200]


def send(kind: str, to: List[str], subject: str, body: str) -> Dict[str, Any]:
    """Send one plain-text message and log it; never raises. Returns the outbox row."""
    c = config()
    to = [t for t in to if t]
    subject = " ".join(str(subject).split())[:200]
    if not c["host"]:
        return _log(kind, to, subject, False, "email is off (FATHOM_SMTP_HOST is not set)")
    if not to:
        return _log(kind, to, subject, False, "no recipients")
    msg = EmailMessage()
    msg["From"] = c["from"]
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=(c["from"].rpartition("@")[2] or None))
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(body)
    try:
        ctx = ssl.create_default_context()
        if c["tls"] == "ssl":
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(c["host"], c["port"], timeout=TIMEOUT, context=ctx)
        else:
            smtp = smtplib.SMTP(c["host"], c["port"], timeout=TIMEOUT)
        with smtp:
            smtp.ehlo()
            if c["tls"] == "starttls":
                smtp.starttls(context=ctx)
                smtp.ehlo()
            if c["user"]:
                smtp.login(c["user"], c["password"])
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        return _log(kind, to, subject, False, _error_text(exc))
    return _log(kind, to, subject, True)


def send_test(to: str) -> Dict[str, Any]:
    body = ("This is a test message from Fathom.\n\nIf you can read it, the asset inventory can send "
            "digests, damage reports and reminders to this address.\n")
    return send("test", [to], "Fathom test email", body + _footer())


def _footer() -> str:
    b = base_url()
    lines = ["", "--", "Sent by Fathom asset inventory."]
    if b:
        lines.append(f"Change what you receive: {b}/assets#/me")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ state


def state_path() -> Path:
    return shelf_dir() / "notify.json"


def load_state() -> Dict[str, Any]:
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("sent", {})
    return data


@contextmanager
def _file_lock(blocking: bool) -> Iterator[bool]:
    """Exclusive lock across processes on ``inventory/.notify.lock``; yields False when busy (non-blocking)."""
    path = shelf_dir() / ".notify.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        if fcntl is None:
            yield True
            return
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


# ------------------------------------------------------------------ digest contents


def overdue_loans(today: str) -> List[Dict[str, Any]]:
    cutoff = shelf.overdue_before(today)
    rows = []
    for it in shelf.snapshot()["items"]:
        a = it.get("assignment") or {}
        due = str(a.get("due") or "")
        if it.get("archived") or not a or a.get("kit") or not due or due >= cutoff:
            continue
        rows.append({"id": it["id"], "name": it.get("name") or "", "asset_tag": it.get("asset_tag") or "", "to": a.get("to") or "",
                     "person": a.get("person") or "", "user": a.get("user") or "", "due": due})
    return sorted(rows, key=lambda r: (r["due"], r["name"].lower()))


def low_stock() -> List[Dict[str, Any]]:
    return [{"id": s["id"], "sku": s.get("sku") or "", "description": s.get("description") or "", "on_hand": s.get("on_hand"),
             "uom": s.get("uom") or "each"} for s in stock.list_items() if s.get("low")]


def _days(today: str, day: str) -> int:
    return (datetime.strptime(day, "%Y-%m-%d") - datetime.strptime(today, "%Y-%m-%d")).days


def expiring(today: str, sent: Dict[str, str]) -> List[Dict[str, Any]]:
    """Contracts and licences that crossed a 30 / 60 / 90-day mark not yet mailed: each row carries
    ``mark`` and ``key`` (``<id>@<mark>@<ends>``, so a renewal with a new end date mails again)."""
    rows = []
    for r in contracts.soon(max(MARKS), today):
        left = _days(today, r["ends"])
        mark = min(m for m in MARKS if left <= m)
        key = f"{r['id']}@{mark}@{r['ends']}"
        if key in sent:
            continue
        rows.append(dict(r, days_left=left, mark=mark, key=key))
    return rows


def _line_loan(r: Dict[str, Any]) -> str:
    tag = f"{r['asset_tag']} " if r["asset_tag"] else ""
    url = link(f"assets/{r['id']}")
    return f"  - {tag}{r['name']}: {r['to'] or 'someone'}, due {r['due']}" + (f"\n    {url}" if url else "")


def _line_low(r: Dict[str, Any]) -> str:
    url = link(f"stock/{r['id']}")
    return f"  - {r['sku']} {r['description']}: {r['on_hand']} {r['uom']} on hand" + (f"\n    {url}" if url else "")


def _line_exp(r: Dict[str, Any]) -> str:
    kind = "Licence" if r["kind"] == "licenses" else "Contract"
    url = link(f"contracts/{r['id']}")
    return f"  - {kind} {r['name']}: ends {r['ends']} ({r['days_left']} days)" + (f"\n    {url}" if url else "")


def compose_digest(prefs: Dict[str, bool], parts: Dict[str, List[Dict[str, Any]]], today: str) -> Optional[Dict[str, str]]:
    """Subject and body for one recipient, or None when nothing applies to them."""
    sections = []
    counts = []
    if prefs.get("overdue") and parts["overdue"]:
        sections.append(f"Overdue loans ({len(parts['overdue'])})\n" + "\n".join(_line_loan(r) for r in parts["overdue"]))
        counts.append(f"{len(parts['overdue'])} overdue")
    if prefs.get("low_stock") and parts["low_stock"]:
        sections.append(f"Low stock ({len(parts['low_stock'])})\n" + "\n".join(_line_low(r) for r in parts["low_stock"]))
        counts.append(f"{len(parts['low_stock'])} low stock")
    if prefs.get("expiring") and parts["expiring"]:
        sections.append(f"Contracts and licences ending soon ({len(parts['expiring'])})\n" + "\n".join(_line_exp(r) for r in parts["expiring"]))
        counts.append(f"{len(parts['expiring'])} ending soon")
    if not sections:
        return None
    body = f"Fathom asset inventory, {today}\n\n" + "\n\n".join(sections) + "\n" + _footer()
    return {"subject": "Fathom digest: " + ", ".join(counts), "body": body}


def _reminders(loans: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One reminder per borrower with an email: the person record's, else the linked login's."""
    by_person: Dict[str, Dict[str, Any]] = {}
    accounts = {u["username"]: u for u in users.mail_accounts()}
    for r in loans:
        addr, name, key = "", r["to"], ""
        if r["person"]:
            p = people.get_person(r["person"]) or {}
            addr = str(p.get("email") or "")
            if not addr and p.get("username") in accounts:
                addr = accounts[p["username"]]["email"]
            name, key = p.get("name") or name, r["person"]
        elif r["user"] in accounts:
            addr, key = accounts[r["user"]]["email"], "user:" + r["user"]
        if not addr:
            continue
        slot = by_person.setdefault(key, {"to": addr, "name": name, "items": []})
        slot["items"].append(r)
    out = []
    for slot in by_person.values():
        lines = []
        for r in slot["items"]:
            tag = f"{r['asset_tag']} " if r["asset_tag"] else ""
            lines.append(f"  - {tag}{r['name']}, due {r['due']}")
        n = len(slot["items"])
        body = (f"Hello {slot['name'] or ''},\n\nThe following {'item is' if n == 1 else f'{n} items are'} overdue. "
                "Please return or renew with the AV team.\n\n" + "\n".join(lines) + "\n")
        mine = link("me")
        if mine:
            body += f"\nYour items: {mine}\n"
        out.append({"to": slot["to"], "subject": "Overdue: please return " + ("1 item" if n == 1 else f"{n} items"), "body": body})
    return out


# ------------------------------------------------------------------ the daily run


def _clock() -> datetime:
    return datetime.now()


def due_now(state: Dict[str, Any], at: datetime) -> bool:
    hour = int(settings().get("hour", 7))
    return state.get("last_digest") != at.strftime("%Y-%m-%d") and at.hour >= hour


def run(force: bool = False, dry_run: bool = False, at: Optional[datetime] = None) -> Dict[str, Any]:
    """The daily digest (and borrower reminders when on). Without ``force`` it runs only once a day, at
    or after the configured hour; ``dry_run`` composes the messages without sending or recording them.
    ``{ran, reason?, day, messages: [{kind, to, subject, ok?, error?}], sent, failed}``."""
    at = at or _clock()
    day = at.strftime("%Y-%m-%d")
    out: Dict[str, Any] = {"ran": False, "day": day, "messages": [], "sent": 0, "failed": 0}
    if not dry_run and not enabled():
        out["reason"] = "email is off"
        return out
    with _file_lock(blocking=force or dry_run) as got:
        if not got:
            out["reason"] = "another process is running the digest"
            return out
        state = load_state()
        if not force and not dry_run and not due_now(state, at):
            out["reason"] = "not due"
            return out
        out["ran"] = True
        loans = overdue_loans(day)
        parts = {"overdue": loans, "low_stock": low_stock(), "expiring": expiring(day, state["sent"])}
        msgs: List[Dict[str, Any]] = []
        for u in users.mail_accounts():
            m = compose_digest(prefs_for(u), parts, day)
            if m:
                msgs.append(dict(m, kind="digest", to=u["email"]))
        reminders = bool(settings().get("borrower_reminders")) and state.get("last_reminders") != day
        if reminders:
            msgs.extend(dict(m, kind="reminder") for m in _reminders(loans))
        for m in msgs:
            row = {"kind": m["kind"], "to": [m["to"]], "subject": m["subject"]}
            if dry_run:
                out["messages"].append(dict(row, body=m["body"]))
                continue
            res = send(m["kind"], [m["to"]], m["subject"], m["body"])
            out["messages"].append(dict(row, ok=res["ok"], **({"error": res["error"]} if res.get("error") else {})))
            out["sent" if res["ok"] else "failed"] += 1
        if not dry_run:
            fresh = load_state()
            fresh["last_digest"] = day
            if reminders:
                fresh["last_reminders"] = day
            stamp = now()
            for r in parts["expiring"]:
                fresh["sent"][r["key"]] = stamp
            cut = (at - timedelta(days=400)).strftime("%Y-%m-%d")
            fresh["sent"] = {k: v for k, v in fresh["sent"].items() if str(v)[:10] >= cut}
            _atomic_write_json(state_path(), fresh)
        return out


# ------------------------------------------------------------------ damage


def damage_message(item: Dict[str, Any], note: str, author: str) -> Dict[str, str]:
    tag = f"{item.get('asset_tag')} " if item.get("asset_tag") else ""
    name = item.get("name") or item.get("id") or ""
    lines = [f"{author or 'Someone'} reported damage to {tag}{name}."]
    if note:
        lines += ["", f"Note: {note}"]
    lines += ["", "It is now marked Damaged and In repair."]
    url = link(f"assets/{item.get('id')}")
    if url:
        lines += ["", url]
    return {"subject": f"Damage reported: {tag}{name}".strip(), "body": "\n".join(lines) + "\n" + _footer()}


def damage_recipients() -> List[str]:
    target = settings().get("damage_to", "managers")
    if target == "none":
        return []
    need = "edit" if target == "technicians" else "manage"
    out = []
    for u in users.mail_accounts():
        role = inventory_access.role_of(u)
        stored = u.get("notify") if isinstance(u.get("notify"), dict) else {}
        if need in inventory_access.caps(role) and stored.get("damage", True):
            out.append(u["email"])
    return out


def damage_async(item: Dict[str, Any], note: str, author: str) -> Optional[threading.Thread]:
    """Mail the damage report from a background thread (the request never waits or fails on it)."""
    if not enabled():
        return None
    to = damage_recipients()
    if not to:
        return None
    m = damage_message(item, note, author)
    t = threading.Thread(target=lambda: send("damage", to, m["subject"], m["body"]), name="fathom-notify-damage", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ scheduler


def _tick() -> None:
    try:
        run()
    except Exception as exc:  # noqa: BLE001 - the scheduler must outlive one bad run
        _log("digest", [], "digest run", False, _error_text(exc))


def start_scheduler(interval: float = 60.0, tick: Callable[[], None] = _tick) -> bool:
    """Start the once-a-minute digest thread for this process (idempotent; only when email is on and
    ``FATHOM_NOTIFY_SCHEDULER`` is not ``0``)."""
    global _started
    if not enabled() or os.environ.get("FATHOM_NOTIFY_SCHEDULER", "1") == "0":
        return False
    with _start_lock:
        if _started:
            return False
        _started = True

    stop = threading.Event()
    _stops.append(stop)

    def loop() -> None:
        while not stop.is_set():
            tick()
            stop.wait(interval)

    threading.Thread(target=loop, name="fathom-notify", daemon=True).start()
    return True


def stop_scheduler() -> None:
    """Stop this process's scheduler thread (tests)."""
    global _started
    with _start_lock:
        while _stops:
            _stops.pop().set()
        _started = False
