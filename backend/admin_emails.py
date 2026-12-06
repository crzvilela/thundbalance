"""Who is an administrator (docs/ADMIN_ACCESS.md). No address is written in the code: they all come from the server's variables.

* ADMIN_EMAIL: the main administrator (the one of the panel password entry, admin_entry.py).
* ADMIN_EMAILS (optional): more administrators, separated by commas. They enter by the usual login (e-mail verified, or Google) and have the same
  rights in the panel.

A "group" is a text with the addresses separated by commas, the main one first: that is what the modules that only compare addresses receive.
"""
import os
import re

ENV_MORE = "ADMIN_EMAILS"


def parse(value):
    """The addresses of a text (commas, semicolons or spaces), lower case, in order, without repeats."""
    seen = []
    for part in re.split(r"[,;\s]+", str(value or "")):
        part = part.strip().casefold()
        if part and part not in seen:
            seen.append(part)
    return seen


def group(primary=""):
    """The main address first, then the ones of ADMIN_EMAILS: a comma separated text."""
    return ",".join(parse(f"{primary or ''},{os.getenv(ENV_MORE, '')}"))


def primary(value):
    """The first address of a group (the main administrator)."""
    found = parse(value)
    return found[0] if found else ""


def contains(value, email):
    """Is `email` one of the addresses of the group (or the single address) `value`?"""
    address = str(email or "").strip().casefold()
    return bool(address) and address in parse(value)
