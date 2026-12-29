"""Kleine client voor de Zermelo-API (alleen lezen)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import re
from typing import Any

import aiohttp

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)

FIELDS = [
    "id",
    "appointmentInstance",
    "start",
    "end",
    "startTimeSlotName",
    "endTimeSlotName",
    "type",
    "subjects",
    "teachers",
    "groups",
    "locations",
    "remark",
    "schedulerRemark",
    "changeDescription",
    "valid",
    "cancelled",
    "modified",
    "moved",
    "hidden",
]


class ZermeloError(Exception):
    """Storing of onbruikbaar antwoord."""


class ZermeloAuthError(ZermeloError):
    """401: token of koppelcode ongeldig of verlopen."""


class ZermeloPermissionError(ZermeloError):
    """403: het token mist een recht."""


class ZermeloNotFoundError(ZermeloError):
    """404: onbekende school of gebruiker."""


@dataclass(frozen=True, slots=True)
class Appointment:
    """De actuele versie van een afspraak."""

    id: int
    start: datetime
    end: datetime
    type: str
    subjects: tuple[str, ...]
    teachers: tuple[str, ...]
    groups: tuple[str, ...]
    locations: tuple[str, ...]
    time_slot: str
    remark: str
    change_description: str
    cancelled: bool
    changed: bool

    @classmethod
    def from_api(cls, row: dict[str, Any]) -> Appointment:
        """Zermelo laat velden soms leeg (null) of weg."""

        def names(key: str) -> tuple[str, ...]:
            return tuple(str(item) for item in row.get(key) or ())

        first = str(row.get("startTimeSlotName") or "")
        last = str(row.get("endTimeSlotName") or "")
        change = (row.get("changeDescription") or "").strip()
        cancelled = bool(row.get("cancelled"))
        return cls(
            id=row["id"],
            start=datetime.fromtimestamp(row["start"], UTC),
            end=datetime.fromtimestamp(row["end"], UTC),
            type=row.get("type") or "other",
            subjects=names("subjects"),
            teachers=names("teachers"),
            groups=names("groups"),
            locations=names("locations"),
            time_slot=first if last in ("", first) else f"{first}-{last}",
            remark=(row.get("remark") or row.get("schedulerRemark") or "").strip(),
            change_description=change,
            cancelled=cancelled,
            changed=bool(
                cancelled or change or row.get("modified") or row.get("moved")
            ),
        )

    def summary(self, own_code: str) -> str:
        """Korte titel: een docent ziet de groep, een leerling de docent."""
        if self.type == "activity" and self.remark:
            return self.remark.splitlines()[0]
        people = self.groups if own_code in self.teachers else self.teachers
        text = " ".join(
            part for part in (", ".join(self.subjects), ", ".join(people)) if part
        )
        return text or (self.remark.splitlines() or [self.type])[0]


def normalize_school(value: str) -> str | None:
    """Maak van 'https://school.zportal.nl/' of 'School' de portalnaam.

    Alleen een kale naam komt erdoor: zo gaat het token nooit naar een andere host.
    """
    name = re.sub(r"^https?://", "", value.strip().lower()).split("/")[0]
    name = name.removesuffix(".zportal.nl")
    return name if re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", name) else None


class ZermeloClient:
    """Praat met één Zermelo-portal."""

    def __init__(
        self, session: aiohttp.ClientSession, school: str, token: str | None = None
    ) -> None:
        self._session = session
        self._base = f"https://{school}.zportal.nl/api/v3"
        self.token = token

    async def exchange_code(self, code: str) -> str:
        """Wissel een eenmalige koppelcode in voor een token."""
        status, body = await self._send(
            "POST",
            "oauth/token",
            data={"grant_type": "authorization_code", "code": code},
        )
        if status in (400, 401, 403):
            raise ZermeloAuthError(f"oauth/token: {status}")
        self._raise_for_status(status, "oauth/token")
        token = body.get("access_token")
        if not token:
            raise ZermeloError("oauth/token: antwoord zonder token")
        self.token = token
        return token

    async def token_info(self) -> tuple[str | None, datetime | None]:
        """Gebruiker en vervaldatum van het token; (None, None) zonder recht."""
        try:
            rows = await self._get("tokens/~current", {"fields": "user,expires"})
        except ZermeloPermissionError:
            return None, None
        if not rows:
            return None, None
        # 0 of leeg betekent: verloopt niet
        expires = rows[0].get("expires")
        return rows[0].get("user"), (
            datetime.fromtimestamp(expires, UTC) if expires else None
        )

    async def own_code(self) -> str | None:
        """Gebruikerscode achter het token."""
        user, _ = await self.token_info()
        if user:
            return user
        rows = await self._get("users/~me", {"fields": "code"})
        return rows[0].get("code") if rows else None

    async def appointments(
        self, user: str, start: datetime, end: datetime
    ) -> list[Appointment]:
        """Actuele afspraken (ook vervallen), op volgorde van tijd."""
        rows = await self._get(
            "appointments",
            {
                "user": user,
                "start": str(int(start.timestamp())),
                "end": str(int(end.timestamp())),
                "valid": "true",
                "fields": ",".join(FIELDS),
            },
        )
        try:
            found = [
                Appointment.from_api(row)
                for row in rows
                if row.get("valid") is not False
                and not row.get("hidden")
                and row["end"] > row["start"]
            ]
        except (KeyError, TypeError, ValueError) as err:
            raise ZermeloError("appointments: onverwacht antwoord") from err
        return sorted(found, key=lambda item: (item.start, item.end, item.id))

    async def _get(self, path: str, params: dict[str, str]) -> list[dict[str, Any]]:
        status, body = await self._send(
            "GET",
            path,
            params=params,
            headers={"Authorization": f"Bearer {self.token}"},
        )
        response = body.get("response")
        if not isinstance(response, dict):
            self._raise_for_status(status, path)
            raise ZermeloError(f"{path}: ongeldig antwoord")
        # Zermelo zet de echte status in het antwoord zelf
        self._raise_for_status(response.get("status", status), path)
        rows = response.get("data")
        # Een onvolledig antwoord mag nooit als 'geen lessen' gelden.
        if not isinstance(rows, list):
            raise ZermeloError(f"{path}: antwoord zonder data")
        total = response.get("totalRows")
        if isinstance(total, int) and total > len(rows):
            raise ZermeloError(f"{path}: {len(rows)} van {total} rijen ontvangen")
        return rows

    async def _send(
        self, method: str, path: str, **kwargs: Any
    ) -> tuple[int, dict[str, Any]]:
        try:
            async with self._session.request(
                method, f"{self._base}/{path}", timeout=REQUEST_TIMEOUT, **kwargs
            ) as response:
                status = response.status
                try:
                    body = await response.json(content_type=None)
                except ValueError:
                    body = None
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ZermeloError(f"{path}: {type(err).__name__}") from err
        return status, body if isinstance(body, dict) else {}

    @staticmethod
    def _raise_for_status(status: int, path: str) -> None:
        if status == 200:
            return
        error = {
            401: ZermeloAuthError,
            403: ZermeloPermissionError,
            404: ZermeloNotFoundError,
        }.get(status, ZermeloError)
        raise error(f"{path}: {status}")
