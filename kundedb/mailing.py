"""E-mail and phone lists from the ticked customers, and mailto links. Pure."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import quote

from .models import Customer
from .validation import is_valid_email

EMAIL_SEPARATOR = "; "


@dataclass
class EmailList:
    addresses: list[str] = field(default_factory=list)
    no_email: list[Customer] = field(default_factory=list)
    no_consent: list[Customer] = field(default_factory=list)
    invalid: list[Customer] = field(default_factory=list)
    duplicates: int = 0  # the same address for several customers: listed once

    @property
    def text(self) -> str:
        return EMAIL_SEPARATOR.join(self.addresses)

    @property
    def skipped(self) -> int:
        return len(self.no_email) + len(self.no_consent) + len(self.invalid)

    def summary(self) -> str:
        """Norwegian, for the status bar / message box."""
        parts = [f"{len(self.addresses)} adresse(r) kopiert"]
        skipped = []
        if self.no_consent:
            skipped.append(f"{len(self.no_consent)} uten samtykke")
        if self.no_email:
            skipped.append(f"{len(self.no_email)} uten e-post")
        if self.invalid:
            skipped.append(f"{len(self.invalid)} med ugyldig e-post")
        if skipped:
            parts.append(f"hoppet over {self.skipped}: " + ", ".join(skipped))
        if self.duplicates:
            parts.append(f"{self.duplicates} like adresser tatt med én gang")
        return "; ".join(parts) + "."


def email_list(customers: list[Customer]) -> EmailList:
    """Addresses for BCC: only customers with consent and a valid address; each address once."""
    out = EmailList()
    seen: set[str] = set()
    for c in customers:
        address = (c.email or "").strip()
        if not address:
            out.no_email.append(c)
        elif not c.consent_mailings:
            out.no_consent.append(c)
        elif not is_valid_email(address):
            out.invalid.append(c)
        elif address.casefold() in seen:
            out.duplicates += 1
        else:
            seen.add(address.casefold())
            out.addresses.append(address)
    return out


def phone_list(customers: list[Customer]) -> tuple[str, int]:
    """Mobile numbers one per line (as stored, each once) and the number of customers without one."""
    numbers: list[str] = []
    missing = 0
    for c in customers:
        phone = " ".join((c.phone or "").split())
        if not phone:
            missing += 1
        elif phone not in numbers:
            numbers.append(phone)
    return "\n".join(numbers), missing


def mailto_url(c: Customer) -> str | None:
    address = (c.email or "").strip()
    return f"mailto:{quote(address, safe='@.+-_')}" if address else None
