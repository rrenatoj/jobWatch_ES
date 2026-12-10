"""Coletor do Mais Vagas ES (https://maisvagases.com.br/vagas).

Usa a API JSON que o próprio site consome, sem chave e sem login:
    GET /api/vagas?limit=100&page=1
A API devolve as vagas mais recentes primeiro. Uma página por ciclo basta,
e o robots.txt pede para não forçar /api/, então só uma requisição.

A API não tem busca por termo: `search_terms` é aceito pelo contrato e
ignorado. O site só tem vagas do Espírito Santo, então `state` também.
A lista não traz descrição.
"""

from __future__ import annotations

import logging

from collectors.base import CollectorError, get_json
from models import Job, JobValidationError, job_from_dict

__all__ = ["CollectorError", "collect", "parse"]

logger = logging.getLogger(__name__)

SITE_URL = "https://maisvagases.com.br"
API_URL = f"{SITE_URL}/api/vagas"
STATE = "Espírito Santo"
PAGE_SIZE = 100

HEADERS = {
    "User-Agent": "JobWatch-ES/0.1 (monitor pessoal de vagas)",
    "Accept": "application/json",
}

MODALITIES = {
    "presencial": "presencial",
    "hibrido": "hibrido",
    "híbrido": "hibrido",
    "remoto": "remoto",
    "home office": "remoto",
    "home-office": "remoto",
}

CITY_NAMES = {
    "grande-vitoria": "Grande Vitória",
    "vitoria": "Vitória",
    "vila-velha": "Vila Velha",
    "sao-mateus": "São Mateus",
}


def _city_name(slug: str) -> str:
    return CITY_NAMES.get(slug) or slug.replace("-", " ").title()


def _location(slugs: object, work_mode: str | None) -> str | None:
    if work_mode == "remoto":
        return "Remoto"
    if not isinstance(slugs, list):
        return None
    cities = [_city_name(s) for s in slugs if isinstance(s, str) and s.strip()]
    if not cities:
        return None
    return f"{', '.join(cities)}, {STATE}"


def _absolute_url(path: object) -> object:
    if isinstance(path, str) and path.startswith("/"):
        return SITE_URL + path
    return path


def parse(payload: dict) -> list[Job]:
    jobs: list[Job] = []

    for item in payload.get("data") or []:
        if not isinstance(item, dict):
            continue

        modality = item.get("modality")
        work_mode = (
            MODALITIES.get(modality.strip().lower())
            if isinstance(modality, str)
            else None
        )

        data = {
            "title": item.get("title"),
            "company": item.get("company"),
            "location": _location(item.get("location"), work_mode),
            "url": _absolute_url(item.get("url")),
            "source": "maisvagas",
            "description": None,
            "published_at": item.get("postedAt"),
            "work_mode": work_mode,
        }

        try:
            jobs.append(job_from_dict(data))
        except JobValidationError as exc:
            logger.warning("vaga do Mais Vagas descartada: %s", exc)

    return jobs


def _get_json(params: dict) -> dict:
    return get_json(API_URL, params=params, headers=HEADERS)


def collect(search_terms: list[str], state: str = STATE) -> list[Job]:
    payload = _get_json({"limit": PAGE_SIZE, "page": 1})
    if not isinstance(payload, dict):
        raise CollectorError("resposta da API não é um objeto JSON")
    return parse(payload)
