"""Coletor da Catho (https://www.catho.com.br).

Sem API para a lista: as vagas vêm renderizadas no HTML (article.offer).
Uma página por cidade (/vagas/es/<cidade>/), 20 vagas cada:
3 requisições por ciclo.

A Catho responde 403 ao User-Agent do projeto; usa User-Agent de
navegador (D52). O robots.txt bloqueia /buscar/vagas/, que não é usado.

Card (article.offer):
    título    a[data-navigation-offer], href /vagas/<slug>/<id>
    empresa   p.mb-2 span.text-12
    local     <p> com span.i_job_location: "1 vaga - Vitoria"
              ou "30 vagas - São Paulo + 26 cidades" (vaga nacional;
              o filtro de localidade descarta)
    data      span.tag: "Publicada Hoje" / "Publicada Ontem" /
              "Publicada em 07/12" (sem ano) / "Atualizada ..."
Não há modalidade nem descrição na lista.

Data sem ano (D62): usa o ano corrente; se cair mais de 2 dias no futuro,
é do ano passado (ex.: "28/12" lido em 02/01 vira dezembro do ano anterior,
mas "11/12" lido em 10/12 continua no ano corrente).
O site não usa busca por termo aqui: `search_terms` é ignorado (D50).
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from collectors.base import CollectorError, collect_pages, http_get
from models import Job, JobValidationError, job_from_dict

__all__ = ["CollectorError", "collect", "parse"]

logger = logging.getLogger(__name__)

SITE_URL = "https://www.catho.com.br"
STATE = "Espírito Santo"
TIMEZONE = ZoneInfo("America/Sao_Paulo")
# Relógio atrasado ou fuso diferente perto da meia-noite pode mostrar
# uma data um pouco "no futuro"; isso não deve virar o ano anterior.
FUTURE_TOLERANCE_DAYS = 2
CITY_PAGES = {
    city: f"{SITE_URL}/vagas/es/{city}/" for city in ("vitoria", "serra", "vila-velha")
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9",
}

_LABEL_RE = re.compile(
    r"(?:publicada|atualizada)\s+(hoje|ontem|em\s+(\d{1,2})/(\d{1,2}))",
    re.IGNORECASE,
)
_SPACES_RE = re.compile(r"\s+")


def _today() -> date:
    return datetime.now(TIMEZONE).date()


def parse_date(label: str, today: date) -> str | None:
    """'Publicada Hoje' / 'Ontem' / 'em DD/MM' -> 'AAAA-MM-DD'."""
    match = _LABEL_RE.search(label or "")
    if not match:
        return None

    word = match.group(1).lower()
    if word == "hoje":
        return today.isoformat()
    if word == "ontem":
        return (today - timedelta(days=1)).isoformat()

    day, month = int(match.group(2)), int(match.group(3))
    latest_allowed = today + timedelta(days=FUTURE_TOLERANCE_DAYS)
    for year in (today.year, today.year - 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate <= latest_allowed:
            return candidate.isoformat()
    return None


def _text(tag: Tag | None) -> str:
    return _SPACES_RE.sub(" ", tag.get_text(" ", strip=True)).strip() if tag else ""


def _location(card: Tag) -> str | None:
    icon = card.select_one("span.i_job_location")
    paragraph = icon.find_parent("p") if icon else None
    text = _text(paragraph)
    if " - " not in text:
        return None
    return text.split(" - ", 1)[1].strip() or None


def _card_to_dict(card: Tag, today: date) -> dict:
    link = card.select_one("a[data-navigation-offer]")
    href = (link.get("href") or "") if link else ""
    url = SITE_URL + href if href.startswith("/vagas/") else None

    return {
        "title": _text(link),
        "company": _text(card.select_one("p.mb-2 span.text-12")) or None,
        "location": _location(card),
        "url": url,
        "source": "catho",
        "description": None,
        "published_at": parse_date(_text(card.select_one("span.tag")), today),
        "work_mode": None,
    }


def parse(html: str | bytes, today: date | None = None) -> list[Job]:
    today = today or _today()
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[Job] = []

    for card in soup.select("article.offer"):
        try:
            jobs.append(job_from_dict(_card_to_dict(card, today)))
        except JobValidationError as exc:
            logger.warning("vaga da Catho descartada: %s", exc)

    return jobs


def _get_html(url: str) -> bytes:
    return http_get(url, headers=HEADERS).content


def collect(search_terms: list[str], state: str = STATE) -> list[Job]:
    today = _today()
    return collect_pages(
        "Catho",
        CITY_PAGES,
        _get_html,
        lambda html: parse(html, today),
        logger,
    )
