#!/usr/bin/env python3
"""Testscript voor de Kobalt IMAP-verbinding. Alleen standaardbibliotheek, geen MCP.

Eenmalig instellen in PowerShell. Het wachtwoord gaat in de Windows Credential Manager, niet in een bestand:
  python -m pip install keyring
  python -m keyring set kobalt-mail <je-kobalt-adres>
  $env:KOBALT_MAIL_USER = "<je-kobalt-adres>"

Gebruik, in de map van dit script:
  python imap_test.py           alleen lezen: mappen en de laatste 5 berichten
  python imap_test.py --draft   daarnaast een testconcept in de Drafts-map zetten

Logbestand: %LOCALAPPDATA%\\kobalt-mail\\logs\\imap_test.log
Het wachtwoord wordt nergens gelogd.
"""
import argparse
import base64
import email
import email.header
import email.message
import email.utils
import imaplib
import logging
import os
import re
import ssl
import sys
import time
from pathlib import Path

HOST = os.environ.get("KOBALT_IMAP_HOST", "imap.strato.de")
PORT = int(os.environ.get("KOBALT_IMAP_PORT", "993"))
LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "kobalt-mail" / "logs"
LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) (?:"(?P<delim>[^"]*)"|NIL) (?P<name>.+)')


def setup_logging() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(LOG_DIR / "imap_test.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return logging.getLogger("imap_test")


def require_env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise SystemExit(f"Omgevingsvariabele {name} ontbreekt. Zet die eerst in PowerShell.")
    return value


def decode_mailbox_name(raw: str) -> str:
    """Zet IMAP modified UTF-7 mapnamen om naar leesbare tekst (RFC 3501, sectie 5.1.3)."""
    out, i = [], 0
    while i < len(raw):
        c = raw[i]
        if c != "&":
            out.append(c)
            i += 1
            continue
        end = raw.find("-", i)
        if end == -1:
            out.append(raw[i:])
            break
        chunk = raw[i + 1:end]
        if chunk == "":
            out.append("&")
        else:
            b64 = chunk.replace(",", "/")
            b64 += "=" * (-len(b64) % 4)
            out.append(base64.b64decode(b64).decode("utf-16-be"))
        i = end + 1
    return "".join(out)


def decode_header_value(value: str | None) -> str:
    if not value:
        return ""
    return str(email.header.make_header(email.header.decode_header(value)))


KEYRING_SERVICE = "kobalt-mail"


def get_password(user: str) -> str:
    """Haalt het wachtwoord uit de Windows Credential Manager via keyring.

    Bewust geen omgevingsvariabele als fallback: het wachtwoord mag nergens als platte tekst staan.
    Opslaan met: python -m keyring set kobalt-mail <adres>
    """
    try:
        import keyring
    except ImportError:
        raise SystemExit("Pakket keyring ontbreekt. Installeer met: python -m pip install keyring")
    password = keyring.get_password(KEYRING_SERVICE, user)
    if not password:
        raise SystemExit(
            f"Geen wachtwoord in de Credential Manager voor '{user}'. "
            f"Opslaan met: python -m keyring set {KEYRING_SERVICE} {user}"
        )
    return password


def connect() -> imaplib.IMAP4_SSL:
    user = require_env("KOBALT_MAIL_USER")
    password = get_password(user)
    conn = imaplib.IMAP4_SSL(HOST, PORT, ssl_context=ssl.create_default_context())
    conn.login(user, password)
    return conn


def list_folders(conn: imaplib.IMAP4_SSL) -> list[dict]:
    typ, data = conn.list()
    if typ != "OK":
        raise RuntimeError(f"LIST faalde: {data}")
    folders = []
    for line in data:
        if not line:
            continue
        match = LIST_RE.match(line.decode("utf-8", "replace"))
        if not match:
            continue
        raw = match.group("name").strip().strip('"')
        folders.append({
            "raw": raw,
            "name": decode_mailbox_name(raw),
            "flags": match.group("flags").split(),
        })
    return folders


def find_drafts(folders: list[dict]) -> dict | None:
    # Eerst op de speciale vlag \Drafts, dan op naam als de server die niet zet.
    for folder in folders:
        if "\\Drafts" in folder["flags"]:
            return folder
    for folder in folders:
        if folder["name"].lower() in ("drafts", "concepten", "concept"):
            return folder
    return None


def latest_headers(conn: imaplib.IMAP4_SSL, folder_raw: str, count: int = 5) -> list[tuple[str, str, str]]:
    typ, _ = conn.select(f'"{folder_raw}"', readonly=True)
    if typ != "OK":
        raise RuntimeError(f"Map {folder_raw} openen faalde")
    typ, data = conn.search(None, "ALL")
    if typ != "OK":
        raise RuntimeError("SEARCH faalde")
    ids = data[0].split()[-count:]
    rows = []
    for msg_id in reversed(ids):
        typ, fetched = conn.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        if typ != "OK" or not fetched or not isinstance(fetched[0], tuple):
            continue
        headers = email.message_from_bytes(fetched[0][1])
        rows.append((
            decode_header_value(headers.get("From")),
            decode_header_value(headers.get("Subject")),
            decode_header_value(headers.get("Date")),
        ))
    return rows


def save_test_draft(conn: imaplib.IMAP4_SSL, drafts_raw: str, user: str) -> None:
    msg = email.message.EmailMessage()
    msg["From"] = user
    msg["To"] = user
    msg["Subject"] = "IMAP-test concept (mag weg)"
    msg.set_content("Testconcept uit imap_test.py. Mag verwijderd worden.")
    typ, data = conn.append(
        f'"{drafts_raw}"',
        r"(\Draft)",
        imaplib.Time2Internaldate(time.time()),
        msg.as_bytes(),
    )
    if typ != "OK":
        raise RuntimeError(f"APPEND naar Drafts faalde: {data}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Test de Kobalt IMAP-verbinding.")
    parser.add_argument("--draft", action="store_true", help="zet ook een testconcept in Drafts")
    args = parser.parse_args()
    log = setup_logging()
    conn = None
    try:
        user = require_env("KOBALT_MAIL_USER")
        conn = connect()
        log.info("Ingelogd bij %s:%s als %s", HOST, PORT, user)

        folders = list_folders(conn)
        for folder in folders:
            log.info("Map: %s (flags: %s)", folder["name"], " ".join(folder["flags"]))

        drafts = find_drafts(folders)
        if drafts is None:
            log.warning("Geen Drafts-map gevonden. Controleer de mapnamen hierboven.")
        else:
            log.info("Drafts-map: %s", drafts["name"])

        log.info("Laatste 5 berichten in INBOX:")
        for sender, subject, date in latest_headers(conn, "INBOX"):
            log.info("  %s | %s | %s", date, sender, subject)

        if args.draft:
            if drafts is None:
                raise RuntimeError("Geen Drafts-map, dus geen testconcept geplaatst.")
            save_test_draft(conn, drafts["raw"], user)
            log.info("Testconcept staat in %s. Controleer je mailclient.", drafts["name"])

        log.info("Test geslaagd.")
        return 0
    except SystemExit:
        raise
    except Exception:
        log.exception("Test mislukt. Volledige melding staat hierboven en in het logbestand.")
        return 1
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
