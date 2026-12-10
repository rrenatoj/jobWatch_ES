"""Coletor do SuperEstágios (https://www.superestagios.com.br).

Só vagas de estágio. Sem API: a lista vem no HTML (li.vg-vaga).
Uma página por cidade (/vagas/<cidade>), até 60 vagas cada:
3 requisições por ciclo.

Card (li.vg-vaga):
    curso     h3 a (href /vaga/<id>) -> título "Estágio: <curso>"
    nível     1º span de div.vg-vaga-topo ("Superior", "Técnico", "Médio")
    empresa   span com rótulo "Empresa:" ("Empresa confidencial" -> None)
    local     span com rótulo "Local:" ("Vitória – ES")
    carga     span com rótulo "Carga horária:"
    bolsa     p.vg-vaga-bolsa ("R$ 2.707,80 por mês")
Nível, carga horária e bolsa vão para `description`, que o Job já tem.

O site não informa data de publicação nem modalidade: os dois ficam None.
O site não usa busca por termo aqui: `search_terms` é ignorado (D50).
"""

from __future__ import annotations

import logging
import re

from bs4 import BeautifulSoup, Tag

from collectors.base import CollectorError, collect_pages, http_get
from models import Job, JobValidationError, job_from_dict

__all__ = ["CollectorError", "collect", "parse"]

logger = logging.getLogger(__name__)

SITE_URL = "https://www.superestagios.com.br"
STATE = "Espírito Santo"
CITY_PAGES = {
    city: f"{SITE_URL}/vagas/{city}" for city in ("vitoria", "serra", "vila-velha")
}

HEADERS = {
    "User-Agent": "JobWatch-ES/0.1 (monitor pessoal de vagas)",
    "Accept-Language": "pt-BR,pt;q=0.9",
}

CONFIDENTIAL = "empresa confidencial"

_SPACES_RE = re.compile(r"\s+")


def _text(tag: Tag | None) -> str:
    return _SPACES_RE.sub(" ", tag.get_text(" ", strip=True)).strip() if tag else ""


def _labeled(card: Tag) -> dict[str, str]:
    """{'Empresa': 'Banestes S/A', 'Local': 'Vitória – ES', ...}"""
    values: dict[str, str] = {}
    for label in card.select("span.vg-sr"):
        name = _text(label).rstrip(":")
        container = label.parent
        if container is None or not name:
            continue
        full = _text(container)
        values[name] = full[len(_text(label)):].strip()
    return values


def _title(course: str) -> str:
    if not course or "estágio" in course.lower():
        return course
    return f"Estágio: {course}"


def _card_to_dict(card: Tag) -> dict:
    link = card.select_one("h3 a")
    href = (link.get("href") or "") if link else ""
    url = SITE_URL + href if href.startswith("/vaga/") else None

    fields = _labeled(card)
    level = _text(card.select_one("div.vg-vaga-topo span"))
    details = [
        f"Nível: {level}" if level else "",
        f"Carga horária: {fields['Carga horária']}" if fields.get("Carga horária") else "",
        f"Bolsa-auxílio: {fields['Bolsa-auxílio']}" if fields.get("Bolsa-auxílio") else "",
    ]

    company = fields.get("Empresa") or None
    if company and company.lower() == CONFIDENTIAL:
        company = None

    return {
        "title": _title(_text(link)),
        "company": company,
        "location": fields.get("Local") or None,
        "url": url,
        "source": "superestagios",
        "description": " · ".join(d for d in details if d) or None,
        "published_at": None,
        "work_mode": None,
    }


def parse(html: str | bytes) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[Job] = []

    for card in soup.select("li.vg-vaga"):
        try:
            jobs.append(job_from_dict(_card_to_dict(card)))
        except JobValidationError as exc:
            logger.warning("vaga do SuperEstágios descartada: %s", exc)

    return jobs


def _get_html(url: str) -> bytes:
    return http_get(url, headers=HEADERS).content


def collect(search_terms: list[str], state: str = STATE) -> list[Job]:
    return collect_pages("SuperEstágios", CITY_PAGES, _get_html, parse, logger)
