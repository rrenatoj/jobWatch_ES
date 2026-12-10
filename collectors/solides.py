"""Coletor do Sólides Vagas (https://vagas.solides.com.br).

O site é Next.js: a lista vem no próprio HTML, dentro dos scripts
`self.__next_f.push([1, "..."])` (payload RSC), com os objetos completos
das vagas em JSON. Não é uma API: é o dado que a página já carrega.

Uma página por cidade (14 vagas, as mais recentes): 3 requisições por ciclo.

Como extrair:
    1. juntar as strings de todos os push (uma vaga pode ficar dividida);
    2. decodificar cada valor JSON do texto e procurar, em qualquer
       profundidade, objetos com `id`, `title` e `createdAt`.

URL da vaga: /vaga/<id> no próprio Sólides. O `redirectLink` aponta para
um host quebrado ("https://empresa./vacancies/...") e não é usado.
Vagas externas (id texto, `type: "externa"`) não têm página no Sólides
(/vaga/<id> dá 404) nem link que funcione: são ignoradas com um INFO.
A descrição vem como referência RSC ("$1e"): fica None.
O site não usa busca por termo aqui: `search_terms` é ignorado (D50).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from collectors.base import CollectorError, http_get
from models import Job, JobValidationError, job_from_dict

__all__ = ["CollectorError", "collect", "parse"]

logger = logging.getLogger(__name__)

SITE_URL = "https://vagas.solides.com.br"
STATE = "Espírito Santo"
CITY_PAGES = {
    city: f"{SITE_URL}/vagas/todas/{city}-es"
    for city in ("vitoria", "serra", "vila-velha")
}

HEADERS = {
    "User-Agent": "JobWatch-ES/0.1 (monitor pessoal de vagas)",
    "Accept-Language": "pt-BR,pt;q=0.9",
}

JOB_TYPES = {
    "presencial": "presencial",
    "hibrido": "hibrido",
    "híbrido": "hibrido",
    "hybrid": "hibrido",
    "remoto": "remoto",
    "remote": "remoto",
}

_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,\s*("(?:[^"\\]|\\.)*")\]\)')


def _rsc_text(html: str) -> str:
    parts: list[str] = []
    for literal in _PUSH_RE.findall(html):
        try:
            parts.append(json.loads(literal))
        except ValueError:
            continue
    return "".join(parts)


def _find_jobs(value: Any, found: list[dict]) -> None:
    if isinstance(value, dict):
        if {"id", "title", "createdAt"} <= value.keys():
            found.append(value)
        for child in value.values():
            _find_jobs(child, found)
    elif isinstance(value, list):
        for child in value:
            _find_jobs(child, found)


def extract_raw_jobs(html: str) -> list[dict]:
    """Objetos de vaga do payload RSC, sem repetição de id."""
    text = _rsc_text(html)
    decoder = json.JSONDecoder()
    found: list[dict] = []
    pos = 0

    while (pos := text.find("{", pos)) != -1:
        try:
            value, end = decoder.raw_decode(text, pos)
        except ValueError:
            pos += 1
            continue
        _find_jobs(value, found)
        pos = end

    unique: dict[Any, dict] = {}
    for raw in found:
        unique.setdefault(raw["id"], raw)
    return list(unique.values())


def _name(value: Any, key: str) -> str | None:
    if isinstance(value, dict) and isinstance(value.get(key), str):
        return value[key].strip() or None
    return None


def _work_mode(raw: dict) -> str | None:
    if raw.get("homeOffice") is True:
        return "remoto"
    job_type = raw.get("jobType")
    if isinstance(job_type, str):
        return JOB_TYPES.get(job_type.strip().lower())
    return None


def _location(raw: dict, work_mode: str | None) -> str | None:
    if work_mode == "remoto":
        return "Remoto"
    city = _name(raw.get("city"), "name")
    state = _name(raw.get("state"), "name")
    return ", ".join(part for part in (city, state) if part) or None


def _raw_to_dict(raw: dict) -> dict:
    job_id = raw.get("id")
    work_mode = _work_mode(raw)
    created = raw.get("createdAt")

    return {
        "title": raw.get("title"),
        "company": raw.get("companyName"),
        "location": _location(raw, work_mode),
        "url": f"{SITE_URL}/vaga/{job_id}" if isinstance(job_id, int) else None,
        "source": "solides",
        "description": None,
        "published_at": created if isinstance(created, str) else None,
        "work_mode": work_mode,
    }


def parse(html: str | bytes) -> list[Job]:
    if isinstance(html, bytes):
        html = html.decode("utf-8", errors="replace")

    jobs: list[Job] = []
    external = 0
    for raw in extract_raw_jobs(html):
        if not isinstance(raw.get("id"), int):
            external += 1
            continue
        try:
            jobs.append(job_from_dict(_raw_to_dict(raw)))
        except JobValidationError as exc:
            logger.warning("vaga do Sólides descartada: %s", exc)

    if external:
        logger.info("Sólides: %d vagas externas ignoradas (sem link público)", external)
    return jobs


def _get_html(url: str) -> bytes:
    return http_get(url, headers=HEADERS).content


def collect(search_terms: list[str], state: str = STATE) -> list[Job]:
    jobs: list[Job] = []
    seen: set[str] = set()
    failures: list[str] = []

    for city, url in CITY_PAGES.items():
        try:
            page_jobs = parse(_get_html(url))
        except CollectorError as exc:
            logger.warning("Sólides %s falhou: %s", city, exc)
            failures.append(city)
            continue

        if not page_jobs:
            logger.warning("Sólides %s sem vagas: o layout pode ter mudado", city)

        for job in page_jobs:
            if job.url not in seen:
                seen.add(job.url)
                jobs.append(job)

    if len(failures) == len(CITY_PAGES):
        raise CollectorError("todas as páginas do Sólides falharam")

    return jobs
