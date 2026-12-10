"""Coletor do InfoJobs (https://www.infojobs.com.br).

Sem API para a lista: as vagas vêm renderizadas no HTML.
Uma página por cidade (Vitória, Serra, Vila Velha), 20 vagas cada,
as mais recentes primeiro: 3 requisições por ciclo.

Card (div.js_rowCard):
    título   h2.js_vacancyTitle, dentro de <a href="/vaga-de-...__<id>.aspx">
    data     div.js_date[data-value="2026/12/09 07:36:00"] (escondido)
    empresa  div.text-body > a   (sem link = "Empresa confidencial")
    local    1º texto de div.mb-8, ex.: "Serra - ES"
    modo     texto ao lado do ícone svg.icon-buildings
    resumo   div com classe exatamente "text-medium"

O site não usa busca por termo aqui: `search_terms` é ignorado (D50).
"""

from __future__ import annotations

import logging
import re

from bs4 import BeautifulSoup, Tag

from collectors.base import CollectorError, http_get
from models import Job, JobValidationError, job_from_dict

__all__ = ["CollectorError", "collect", "parse"]

logger = logging.getLogger(__name__)

SITE_URL = "https://www.infojobs.com.br"
STATE = "Espírito Santo"
CITY_PAGES = {
    "vitoria": f"{SITE_URL}/empregos-em-vitoria,-es.aspx",
    "serra": f"{SITE_URL}/empregos-em-serra,-es.aspx",
    "vila-velha": f"{SITE_URL}/empregos-em-vila-velha,-es.aspx",
}

HEADERS = {
    "User-Agent": "JobWatch-ES/0.1 (monitor pessoal de vagas)",
    "Accept-Language": "pt-BR,pt;q=0.9",
}

WORK_MODES = {
    "presencial": "presencial",
    "home office": "remoto",
    "remoto": "remoto",
    "hibrido": "hibrido",
    "híbrido": "hibrido",
}

_DATE_RE = re.compile(r"^(\d{4})/(\d{2})/(\d{2})")
_SPACES_RE = re.compile(r"\s+")


def _text(tag: Tag | None) -> str:
    if tag is None:
        return ""
    return _SPACES_RE.sub(" ", tag.get_text(" ", strip=True)).strip()


def _published_at(card: Tag) -> str | None:
    date_div = card.select_one("div.js_date[data-value]")
    match = _DATE_RE.match(date_div["data-value"]) if date_div else None
    return "-".join(match.groups()) if match else None


def _location(card: Tag) -> str | None:
    div = card.select_one("div.mb-8")
    if div is None:
        return None
    first = div.find(string=True, recursive=False)
    return first.strip() if first and first.strip() else None


def _work_mode(card: Tag) -> str | None:
    icon = card.select_one("svg.icon-buildings")
    if icon is None or icon.parent is None:
        return None
    return WORK_MODES.get(_text(icon.parent).lower())


def _description(card: Tag) -> str | None:
    for div in card.find_all("div"):
        if div.get("class") == ["text-medium"]:
            return _text(div) or None
    return None


def _card_to_dict(card: Tag) -> dict:
    title_tag = card.select_one("h2.js_vacancyTitle")
    link = title_tag.find_parent("a", href=True) if title_tag else None
    href = link["href"] if link else ""
    url = SITE_URL + href if href.startswith("/vaga-de-") else None

    work_mode = _work_mode(card)
    location = "Remoto" if work_mode == "remoto" else _location(card)

    return {
        "title": _text(title_tag),
        "company": _text(card.select_one("div.text-body > a")) or None,
        "location": location,
        "url": url,
        "source": "infojobs",
        "description": _description(card),
        "published_at": _published_at(card),
        "work_mode": work_mode,
    }


def parse(html: str | bytes) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[Job] = []

    for card in soup.select("div.js_rowCard"):
        try:
            jobs.append(job_from_dict(_card_to_dict(card)))
        except JobValidationError as exc:
            logger.warning("vaga do InfoJobs descartada: %s", exc)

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
            logger.warning("InfoJobs %s falhou: %s", city, exc)
            failures.append(city)
            continue

        if not page_jobs:
            logger.warning("InfoJobs %s sem vagas: o layout pode ter mudado", city)

        for job in page_jobs:
            if job.url not in seen:
                seen.add(job.url)
                jobs.append(job)

    if len(failures) == len(CITY_PAGES):
        raise CollectorError("todas as páginas do InfoJobs falharam")

    return jobs
