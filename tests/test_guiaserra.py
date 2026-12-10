import logging
from pathlib import Path

import pytest

from collectors import base, guiaserra
from collectors.guiaserra import CollectorError, collect, parse, parse_date
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "guiaserra_jobs.html"


def load_html() -> bytes:
    return FIXTURE.read_bytes()


def por_titulo() -> dict[str, Job]:
    return {job.title: job for job in parse(load_html())}


def test_parse_converte_campos() -> None:
    jobs = parse(load_html())

    assert len(jobs) == 5
    assert jobs[0] == Job(
        title="Operadora de Caixa",
        company=None,
        location="Planalto Serrano, Serra/ ES",
        url="https://www.guiaserra.com.br/vagas-de-emprego/operadora-de-caixa-22304",
        source="guiaserra",
        description=None,
        published_at="2026-12-10",
        work_mode="presencial",
    )


def test_parse_home_office_vira_remoto() -> None:
    job = por_titulo()["Executivo(a) Comercial"]

    assert job.work_mode == "remoto"
    assert job.location == "Remoto"


def test_parse_mantem_acentos_e_outras_cidades() -> None:
    job = por_titulo()["Técnico em Segurança do Trabalho"]

    assert job.location == "Jucutuquara - Vitória/ ES"
    assert job.published_at == "2026-12-09"


def test_parse_vaga_sem_data_continua_com_published_at_none() -> None:
    job = por_titulo()["Vaga sem data"]

    assert job.published_at is None


def test_parse_descarta_card_sem_link(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_html())

    assert all(job.title != "Vaga sem link" for job in jobs)
    assert any("descartada" in record.message for record in caplog.records)


def test_parse_html_sem_cards_devolve_lista_vazia() -> None:
    assert parse("<html><body><p>nada</p></body></html>") == []


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("9 de dezembro de 2026", "2026-12-09"),
        ("1 de Março de 2027", "2027-03-01"),
        ("15 de marco de 2027", "2027-03-15"),
        ("32 de nada de 2026", None),
        ("ontem", None),
        ("", None),
    ],
)
def test_parse_date(texto: str, esperado: str | None) -> None:
    assert parse_date(texto) == esperado


def test_collect_ignora_termos_e_avisa_quando_vazio(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(guiaserra, "_get_html", lambda: b"<html></html>")

    with caplog.at_level(logging.WARNING):
        assert collect(["python"]) == []

    assert any("layout" in record.message for record in caplog.records)


def test_collect_usa_html_da_pagina(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guiaserra, "_get_html", load_html)

    assert len(collect([])) == 5


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.url = guiaserra.LIST_URL


def test_get_html_usa_lista_e_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    capturado: dict = {}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        capturado["url"] = url
        capturado.update(kwargs)
        return FakeResponse(200, b"<html></html>")

    monkeypatch.setattr(base.requests, "get", fake_get)

    assert guiaserra._get_html() == b"<html></html>"
    assert capturado["url"] == guiaserra.LIST_URL
    assert "JobWatch-ES" in capturado["headers"]["User-Agent"]


def test_get_html_erro_http_vira_collector_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(base.requests, "get", lambda *a, **k: FakeResponse(404))

    with pytest.raises(CollectorError, match="HTTP 404"):
        guiaserra._get_html()
