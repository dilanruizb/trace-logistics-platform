"""Carrier tracking integration points (Etapa 6). **No real integrations**: this module only defines
the interface a future adapter implements and one documented, generic JSON adapter. There are no
outbound HTTP clients here: carriers *push* updates to
``POST /integrations/carriers/{code}/tracking`` (signed with HMAC-SHA256, see
``shipments.services.process_carrier_webhook``).

Interface
---------
``CarrierTrackingAdapter.parse_webhook(payload) -> list[ExternalTrackingUpdate]`` turns the decoded
JSON body of a carrier into normalised updates. It never touches the database and raises
``InvalidWebhookPayload`` when the payload is unusable. The service decides which updates are
applied
(only the transitions of this stage) and records the rest as rejected.

``generic_json`` payload::

    {
      "events": [
        {
          "event_id": "ABC-123",                  # required, unique per event (idempotency)
          "tracking_code": "TRCK7M2P9XQ4",        # TRACE tracking code, or ...
          "reference": "GUIA-998877",             # ... the carrier guide (external_reference)
          "status": "IN_TRANSIT",                 # optional; omitted / null = a note
          "occurred_at": "2026-12-16T14:30:00Z",  # required, ISO 8601 with offset
          "location": "Centro de distribución Rosario",   # optional, declared (never verified)
          "notes": "Salió del centro"             # optional
        }
      ]
    }
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

MAX_EVENTS_PER_PAYLOAD = 100
KNOWN_STATUSES = (
    "DISPATCHED",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "FAILED_DELIVERY",
    "RETURNED",
)


class InvalidWebhookPayload(ValueError):
    """The payload does not follow the adapter format."""


@dataclass(frozen=True)
class ExternalTrackingUpdate:
    """One normalised update. The shipment is identified by ``tracking_code`` or ``reference``."""

    external_event_id: str
    occurred_at: datetime
    status: str | None
    tracking_code: str | None = None
    reference: str | None = None
    location_text: str | None = None
    notes: str | None = None


class CarrierTrackingAdapter(ABC):
    """Translates a carrier payload into ``ExternalTrackingUpdate`` items."""

    name: str

    @abstractmethod
    def parse_webhook(self, payload: Any) -> list[ExternalTrackingUpdate]:
        """Normalise the decoded JSON ``payload`` (raises ``InvalidWebhookPayload``)."""


def _text(value: Any, field: str, *, max_length: int, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise InvalidWebhookPayload(f"Falta el campo {field}.")
        return None
    if not isinstance(value, str):
        raise InvalidWebhookPayload(f"El campo {field} debe ser texto.")
    value = value.strip()
    if not value and required:
        raise InvalidWebhookPayload(f"Falta el campo {field}.")
    if len(value) > max_length:
        raise InvalidWebhookPayload(f"El campo {field} supera {max_length} caracteres.")
    return value or None


def parse_timestamp(value: Any, field: str = "occurred_at") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise InvalidWebhookPayload(f"Falta el campo {field}.")
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise InvalidWebhookPayload(f"El campo {field} no es una fecha ISO 8601.") from exc
    if moment.tzinfo is None:
        raise InvalidWebhookPayload(f"El campo {field} debe incluir la zona horaria.")
    return moment.astimezone(UTC)


class GenericJsonAdapter(CarrierTrackingAdapter):
    """The documented generic format (see the module docstring)."""

    name = "generic_json"

    def parse_webhook(self, payload: Any) -> list[ExternalTrackingUpdate]:
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            raise InvalidWebhookPayload('El cuerpo debe ser un objeto con la lista "events".')
        events = payload["events"]
        if not events:
            raise InvalidWebhookPayload("La lista events está vacía.")
        if len(events) > MAX_EVENTS_PER_PAYLOAD:
            raise InvalidWebhookPayload(f"Máximo {MAX_EVENTS_PER_PAYLOAD} eventos por envío.")
        updates = []
        for index, raw in enumerate(events):
            if not isinstance(raw, dict):
                raise InvalidWebhookPayload(f"El evento {index} debe ser un objeto.")
            status = _text(raw.get("status"), "status", max_length=20)
            if status is not None:
                status = status.upper()
                if status not in KNOWN_STATUSES:
                    raise InvalidWebhookPayload(f"Estado desconocido en el evento {index}.")
            tracking_code = _text(raw.get("tracking_code"), "tracking_code", max_length=12)
            reference = _text(raw.get("reference"), "reference", max_length=100)
            if tracking_code is None and reference is None:
                raise InvalidWebhookPayload(
                    f"El evento {index} necesita tracking_code o reference."
                )
            updates.append(
                ExternalTrackingUpdate(
                    external_event_id=_text(
                        raw.get("event_id"), "event_id", max_length=100, required=True
                    ),  # type: ignore[arg-type]
                    occurred_at=parse_timestamp(raw.get("occurred_at")),
                    status=status,
                    tracking_code=tracking_code.upper() if tracking_code else None,
                    reference=reference,
                    location_text=_text(raw.get("location"), "location", max_length=200),
                    notes=_text(raw.get("notes"), "notes", max_length=1000),
                )
            )
        return updates


ADAPTERS: dict[str, CarrierTrackingAdapter] = {GenericJsonAdapter.name: GenericJsonAdapter()}
DEFAULT_ADAPTER = GenericJsonAdapter.name


def get_adapter(name: str = DEFAULT_ADAPTER) -> CarrierTrackingAdapter:
    return ADAPTERS[name]
