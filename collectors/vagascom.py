"""Coletor do Vagas.com.br (https://www.vagas.com.br).

Sem API para a lista: as vagas vêm renderizadas no HTML (li.vaga).
Uma página por cidade, ordenada por mais recentes: 3 requisições por ciclo.

A cidade vai no slug da URL (/vagas-de--em-vitoria-es). Não usar o
filtro por query string (p[]=Espírito Santo): ele dispara o Cloudflare.
A busca é alargada (a página de Vitória traz até Belo Horizonte);
o filtro de localidade descarta o que for de fora.

Card (li.vaga):
    título    a.link-detalhes-vaga (href /vagas/v<id>/<slug>)
    empresa   span.emprVaga
    resumo    div.detalhes
    local     div.vaga-local, sem o tooltip "A empresa aceita..."
    data      span.data-publicacao: "Hoje", "Ontem", "Há N dias" ou "DD/MM/AAAA"
Não há modalidade no card: `work_mode` fica None.
O site não usa busca por termo aqui: `search_terms` é ignorado (D50).
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from collectors.base import CollectorError, http_get
from models import Job, JobValidationError, job_from_dict

__all__ = ["CollectorError", "collect", "parse"]

logger = logging.getLogger(__name__)

SITE_URL = "https://www.vagas.com.br"
STATE = "Espírito Santo"
TIMEZONE = ZoneInfo("America/Sao_Paulo")
CITY_PAGES = {
    city: f"{SITE_URL}/vagas-de--em-{city}-es?ordenar_por=mais_recentes"
    for city in ("vitoria", "serra", "vila-velha")
}

HEADERS = {
    "User-Agent": "JobWatch-ES/0.1 (monitor pessoal de vagas)",
    "Accept-Language": "pt-BR,pt;q=0.9",
}

_DAYS_AGO_RE = re.compile(r"h[áa]\s+(\d+)\s+dias?", re.IGNORECASE)
_FULL_DATE_RE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_SPACES_RE = re.compile(r"\s+")


def _today() -> date:
    return datetime.now(TIMEZONE).date()


def parse_date(text: str, today: date) -> str | None:
    """'Hoje' / 'Ontem' / 'Há N dias' / 'DD/MM/AAAA' -> 'AAAA-MM-DD'."""
    value = (text or "").strip().lower()
    if value == "hoje":
        return today.isoformat()
    if value == "ontem":
        return (today - timedelta(days=1)).isoformat()

    match = _DAYS_AGO_RE.search(value)
    if match:
        return (today - timedelta(days=int(match.group(1)))).isoformat()

    match = _FULL_DATE_RE.search(value)
    if match:
        day, month, year = match.groups()
        try:
            return date(int(year), int(month), int(day)).isoformat()
        except ValueError:
            return None
    return None


def _clean(text: str) -> str:
    return _SPACES_RE.sub(" ", text).strip()


def _text(tag: Tag | None) -> str:
    return _clean(tag.get_text()) if tag is not None else ""


def _location(card: Tag) -> str | None:
    div = card.select_one("div.vaga-local")
    if div is None:
        return None
    parts = [
        piece
        for piece in div.find_all(string=True)
        if piece.find_parent(class_="tooltip-place") is None
    ]
    return _clean("".join(parts)) or None


def _card_to_dict(card: Tag, today: date) -> dict:
    link = card.select_one("a.link-detalhes-vaga")
    href = (link.get("href") or "") if link else ""
    url = SITE_URL + href if href.startswith("/vagas/") else None

    return {
        "title": _text(link),
        "company": _text(card.select_one("span.emprVaga")) or None,
        "location": _location(card),
        "url": url,
        "source": "vagascom",
        "description": _text(card.select_one("div.detalhes")) or None,
        "published_at": parse_date(_text(card.select_one("span.data-publicacao")), today),
        "work_mode": None,
    }


def parse(html: str | bytes, today: date | None = None) -> list[Job]:
    today = today or _today()
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[Job] = []

    for card in soup.select("li.vaga"):
        try:
            jobs.append(job_from_dict(_card_to_dict(card, today)))
        except JobValidationError as exc:
            logger.warning("vaga do Vagas.com.br descartada: %s", exc)

    return jobs


def _get_html(url: str) -> bytes:
    return http_get(url, headers=HEADERS).content


def collect(search_terms: list[str], state: str = STATE) -> list[Job]:
    jobs: list[Job] = []
    seen: set[str] = set()
    failures: list[str] = []
    today = _today()

    for city, url in CITY_PAGES.items():
        try:
            page_jobs = parse(_get_html(url), today)
        except CollectorError as exc:
            logger.warning("Vagas.com.br %s falhou: %s", city, exc)
            failures.append(city)
            continue

        if not page_jobs:
            logger.warning("Vagas.com.br %s sem vagas: o layout pode ter mudado", city)

        for job in page_jobs:
            if job.url not in seen:
                seen.add(job.url)
                jobs.append(job)

    if len(failures) == len(CITY_PAGES):
        raise CollectorError("todas as páginas do Vagas.com.br falharam")

    return jobs
