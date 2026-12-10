import logging
from datetime import date
from pathlib import Path

import pytest

from collectors import base, vagascom
from collectors.vagascom import CollectorError, collect, parse, parse_date
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "vagascom_jobs.html"
HOJE = date(2026, 12, 10)


def load_html() -> bytes:
    return FIXTURE.read_bytes()


def por_titulo() -> dict[str, Job]:
    return {job.title: job for job in parse(load_html(), HOJE)}


def test_parse_converte_campos() -> None:
    jobs = parse(load_html(), HOJE)

    assert len(jobs) == 5
    primeiro = jobs[0]
    assert primeiro.title == "Assistente de Coleta - Bioclínico & Pretti"
    assert primeiro.company == "Grupo Fleury"
    assert primeiro.location == "Vitória / ES"
    assert primeiro.url == (
        "https://www.vagas.com.br/vagas/v2846361/assistente-de-coleta-bioclinico-pretti"
    )
    assert primeiro.source == "vagascom"
    assert primeiro.published_at == "2026-12-09"
    assert primeiro.work_mode is None
    assert primeiro.description and primeiro.description.startswith(
        "Com unidades em Vitória, Vila Velha"
    )


def test_parse_local_sem_tooltip() -> None:
    jobs = por_titulo()

    assert jobs["Analista de RH Generalista com Foco em R&S - Pl"].location == (
        "Serra / ES"
    )
    assert jobs["Enfermeiro I"].location == "Belo Horizonte / MG"


def test_parse_datas_relativas_e_completas() -> None:
    jobs = por_titulo()

    assert jobs["Analista de Suporte Hoje"].published_at == "2026-12-10"
    assert jobs["Analista de RH Generalista com Foco em R&S - Pl"].published_at == (
        "2026-12-08"
    )
    assert jobs[
        "Analista de Assuntos Regulatorios I - Bioclínico & Pretti"
    ].published_at == "2026-11-19"


def test_parse_descarta_card_sem_link(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_html(), HOJE)

    assert all(job.title != "Vaga sem link" for job in jobs)
    assert any("descartada" in record.message for record in caplog.records)


def test_parse_html_sem_cards_devolve_lista_vazia() -> None:
    assert parse("<html><body></body></html>", HOJE) == []


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Hoje", "2026-12-10"),
        ("Ontem", "2026-12-09"),
        ("Há 1 dia", "2026-12-09"),
        ("Há 9 dias", "2026-12-01"),
        ("ha 12 dias", "2026-11-28"),
        ("19/11/2026", "2026-11-19"),
        ("31/02/2026", None),
        ("semana passada", None),
        ("", None),
    ],
)
def test_parse_date(texto: str, esperado: str | None) -> None:
    assert parse_date(texto, HOJE) == esperado


def test_parse_date_atravessa_virada_de_ano() -> None:
    assert parse_date("Ontem", date(2027, 1, 1)) == "2026-12-31"
    assert parse_date("Há 3 dias", date(2027, 1, 2)) == "2026-12-30"


def test_collect_visita_cada_cidade_e_remove_repetidas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visitadas: list[str] = []

    def fake_get_html(url: str) -> bytes:
        visitadas.append(url)
        return load_html()

    monkeypatch.setattr(vagascom, "_get_html", fake_get_html)

    jobs = collect(["python"])

    assert visitadas == list(vagascom.CITY_PAGES.values())
    assert all("ordenar_por=mais_recentes" in url for url in visitadas)
    assert all("p[]" not in url for url in visitadas)
    assert len(jobs) == 5


def test_collect_cidade_com_erro_nao_derruba_as_outras(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake_get_html(url: str) -> bytes:
        if "serra" in url:
            raise CollectorError("HTTP 403")
        return load_html()

    monkeypatch.setattr(vagascom, "_get_html", fake_get_html)

    with caplog.at_level(logging.WARNING):
        assert len(collect([])) == 5

    assert any("serra falhou" in record.message for record in caplog.records)


def test_collect_todas_as_cidades_com_erro_levanta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(url: str) -> bytes:
        raise CollectorError("HTTP 403")

    monkeypatch.setattr(vagascom, "_get_html", explode)

    with pytest.raises(CollectorError, match="todas as páginas"):
        collect([])


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.url = vagascom.CITY_PAGES["vitoria"]


def test_get_html_usa_user_agent_do_projeto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capturado: dict = {}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        capturado.update(kwargs)
        return FakeResponse(200, b"<html></html>")

    monkeypatch.setattr(base.requests, "get", fake_get)

    assert vagascom._get_html(vagascom.CITY_PAGES["serra"]) == b"<html></html>"
    assert "JobWatch-ES" in capturado["headers"]["User-Agent"]
