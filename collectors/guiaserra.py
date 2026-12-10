"""Coletor do Guia Serra (https://www.guiaserra.com.br/vagas-de-emprego).

Sem API: a lista vem em HTML estático, uma requisição por ciclo.
Não segue a página de detalhe (seriam centenas de requisições) nem o
"carregar mais" (traz vagas antigas).

Cada vaga é um <div class="employment"> com quatro <p>:
    título · local · [contrato] [modo] · "9 de dezembro de 2026"
A URL está no onclick do card, não num <a href>.

A lista não traz empresa nem descrição: o filtro só enxerga o título.
O site não tem busca por termo, então `search_terms` é ignorado (D50).
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from collectors.base import CollectorError, http_get
from models import Job, JobValidationError, job_from_dict

__all__ = ["CollectorError", "collect", "parse"]

logger = logging.getLogger(__name__)

SITE_URL = "https://www.guiaserra.com.br"
LIST_URL = f"{SITE_URL}/vagas-de-emprego"
STATE = "Espírito Santo"

HEADERS = {
    "User-Agent": "JobWatch-ES/0.1 (monitor pessoal de vagas)",
    "Accept-Language": "pt-BR,pt;q=0.9",
}

MONTHS = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "março": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}

WORK_MODES = {
    "presencial": "presencial",
    "home office": "remoto",
    "remoto": "remoto",
    "hibrido": "hibrido",
    "híbrido": "hibrido",
}

_ONCLICK_RE = re.compile(r"window\.location\s*=\s*['\"]([^'\"]+)['\"]")
_DATE_RE = re.compile(r"(\d{1,2})\s+de\s+([a-zç]+)\s+de\s+(\d{4})", re.IGNORECASE)


def parse_date(text: str) -> str | None:
    """'9 de dezembro de 2026' -> '2026-12-09'; None se não reconhecer."""
    match = _DATE_RE.search(text or "")
    if not match:
        return None
    month = MONTHS.get(match.group(2).lower())
    if month is None:
        return None
    return f"{int(match.group(3)):04d}-{month:02d}-{int(match.group(1)):02d}"


def _card_to_dict(card: Tag) -> dict:
    match = _ONCLICK_RE.search(card.get("onclick") or "")
    url = urljoin(SITE_URL, match.group(1).strip()) if match else None

    paragraphs = card.find_all("p")
    texts = [p.get_text(" ", strip=True) for p in paragraphs] + [""] * 4
    title, location, _, date_text = texts[:4]

    # 3º <p>: botões de contrato e modo; o modo é o último.
    buttons = paragraphs[2].find_all("a") if len(paragraphs) > 2 else []
    mode_text = buttons[-1].get_text(" ", strip=True).lower() if buttons else ""
    work_mode = WORK_MODES.get(mode_text)

    if work_mode == "remoto":
        location = "Remoto"

    return {
        "title": title,
        "company": None,
        "location": location or None,
        "url": url,
        "source": "guiaserra",
        "description": None,
        "published_at": parse_date(date_text),
        "work_mode": work_mode,
    }


def parse(html: str | bytes) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[Job] = []

    for card in soup.select("div.employment"):
        try:
            jobs.append(job_from_dict(_card_to_dict(card)))
        except JobValidationError as exc:
            logger.warning("vaga do Guia Serra descartada: %s", exc)

    return jobs


def _get_html() -> bytes:
    return http_get(LIST_URL, headers=HEADERS).content


def collect(search_terms: list[str], state: str = STATE) -> list[Job]:
    html = _get_html()
    jobs = parse(html)
    if not jobs:
        logger.warning("Guia Serra sem vagas: o layout da página pode ter mudado")
    return jobs
