import logging
from pathlib import Path

import pytest

from collectors import base, infojobs
from collectors.infojobs import CollectorError, collect, parse
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "infojobs_jobs.html"


def load_html() -> bytes:
    return FIXTURE.read_bytes()


def por_titulo() -> dict[str, Job]:
    return {job.title: job for job in parse(load_html())}


def test_parse_converte_campos() -> None:
    jobs = parse(load_html())

    assert len(jobs) == 5
    primeiro = jobs[0]
    assert primeiro.title == "Assistente Comercial"
    assert primeiro.company == "Grupo Jobz"
    assert primeiro.location == "Vitória - ES"
    assert primeiro.url == (
        "https://www.infojobs.com.br/"
        "vaga-de-assistente-comercial-em-espirito-santo__12295966.aspx"
    )
    assert primeiro.source == "infojobs"
    assert primeiro.published_at == "2026-12-09"
    assert primeiro.work_mode == "presencial"
    assert primeiro.description and primeiro.description.startswith("Atividades")


def test_parse_empresa_confidencial_fica_none() -> None:
    job = por_titulo()["Supervisor Administrativo Financeiro"]

    assert job.company is None
    assert job.location == "Serra - ES"


def test_parse_sem_modalidade_fica_none() -> None:
    job = por_titulo()["ANALISTA DE RH PLENO"]

    assert job.work_mode is None


def test_parse_local_ignora_distancia_escondida() -> None:
    job = por_titulo()["Vendedor (A) Shopping Boulevard Vila Velha"]

    assert job.location == "Vila Velha - ES"


def test_parse_home_office_vira_remoto() -> None:
    job = por_titulo()["Analista de Suporte Home Office"]

    assert job.work_mode == "remoto"
    assert job.location == "Remoto"


def test_parse_descarta_card_sem_link(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_html())

    assert all(job.title != "Vaga sem link" for job in jobs)
    assert any("descartada" in record.message for record in caplog.records)


def test_parse_html_sem_cards_devolve_lista_vazia() -> None:
    assert parse("<html><body></body></html>") == []


def test_collect_visita_cada_cidade_e_remove_repetidas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visitadas: list[str] = []

    def fake_get_html(url: str) -> bytes:
        visitadas.append(url)
        return load_html()

    monkeypatch.setattr(infojobs, "_get_html", fake_get_html)

    jobs = collect(["python"])

    assert visitadas == list(infojobs.CITY_PAGES.values())
    assert len(jobs) == 5
    assert len({job.url for job in jobs}) == 5


def test_collect_cidade_com_erro_nao_derruba_as_outras(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake_get_html(url: str) -> bytes:
        if "serra" in url:
            raise CollectorError("HTTP 503")
        return load_html()

    monkeypatch.setattr(infojobs, "_get_html", fake_get_html)

    with caplog.at_level(logging.WARNING):
        jobs = collect([])

    assert len(jobs) == 5
    assert any("serra falhou" in record.message for record in caplog.records)


def test_collect_todas_as_cidades_com_erro_levanta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(url: str) -> bytes:
        raise CollectorError("HTTP 503")

    monkeypatch.setattr(infojobs, "_get_html", explode)

    with pytest.raises(CollectorError, match="todas as páginas"):
        collect([])


def test_collect_avisa_pagina_vazia(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(infojobs, "_get_html", lambda url: b"<html></html>")

    with caplog.at_level(logging.WARNING):
        assert collect([]) == []

    assert any("layout" in record.message for record in caplog.records)


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.url = infojobs.CITY_PAGES["vitoria"]


def test_get_html_usa_user_agent_do_projeto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capturado: dict = {}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        capturado["url"] = url
        capturado.update(kwargs)
        return FakeResponse(200, b"<html></html>")

    monkeypatch.setattr(base.requests, "get", fake_get)

    url = infojobs.CITY_PAGES["serra"]
    assert infojobs._get_html(url) == b"<html></html>"
    assert capturado["url"] == url
    assert "JobWatch-ES" in capturado["headers"]["User-Agent"]
