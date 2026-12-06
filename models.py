from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

MANDATORY_FIELDS = ("title", "url", "source")
OPTIONAL_TEXT_FIELDS = (
    "company",
    "location",
    "description",
    "published_at",
    "work_mode",
)


class JobValidationError(ValueError):
    """Dados de vaga inválidos: a vaga deve ser descartada."""


@dataclass
class Job:
    title: str
    url: str
    source: str

    company: str | None = None
    location: str | None = None
    description: str | None = None
    published_at: str | None = None
    work_mode: str | None = None
    id: int | None = None


@dataclass
class SendResult:
    job_id: int
    ok: bool
    error: str | None = None

    def __post_init__(self) -> None:
        if self.ok and self.error is not None:
            raise ValueError("SendResult com ok=True não pode carregar error")
        if not self.ok and not self.error:
            raise ValueError("SendResult com ok=False exige uma mensagem de error")


def job_from_dict(data: Mapping[str, Any]) -> Job:
    if not isinstance(data, Mapping):
        raise JobValidationError("a vaga deve ser um mapeamento de campos")

    values: dict[str, Any] = {}

    for field in MANDATORY_FIELDS:
        raw = data.get(field)
        if not isinstance(raw, str) or not raw.strip():
            raise JobValidationError(f"campo obrigatório inválido: {field}")
        values[field] = raw.strip()

    url = values["url"]
    if not url.lower().startswith(("http://", "https://")):
        raise JobValidationError(
            f"campo url deve começar com http:// ou https://: {url!r}"
        )

    for field in OPTIONAL_TEXT_FIELDS:
        raw = data.get(field)
        if raw is None:
            values[field] = None
        elif isinstance(raw, str):
            values[field] = raw.strip() or None
        else:
            raise JobValidationError(
                f"campo opcional deve ser texto ou null: {field}"
            )

    raw_id = data.get("id")
    if raw_id is None:
        values["id"] = None
    elif isinstance(raw_id, bool) or not isinstance(raw_id, int):
        raise JobValidationError("campo id deve ser um número inteiro ou null")
    else:
        values["id"] = raw_id

    return Job(**values)
