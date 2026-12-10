import logging
from pathlib import Path

import pytest

from collectors import base, superestagios
from collectors.superestagios import CollectorError, collect, parse
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "superestagios_jobs.html"


def load_html() -> bytes:
    return FIXTURE.read_bytes()


def por_titulo() -> dict[str, Job]:
    return {job.title: job for job in parse(load_html())}


def test_parse_converte_campos() -> None:
    jobs = parse(load_html())

    assert len(jobs) == 4
    assert jobs[0] == Job(
        title="Estágio: Administração",
        company="Banestes S/A",
        location="Vitória – ES",
        url="https://www.superestagios.com.br/vaga/331409",
        source="superestagios",
        description=(
            "Nível: Superior · Carga horária: 6h por dia · "
            "Bolsa-auxílio: R$ 2.707,80 por mês"
        ),
        published_at=None,
        work_mode=None,
    )


def test_parse_empresa_confidencial_fica_none() -> None:
    job = por_titulo()["Estágio: Técnico em Administração"]

    assert job.company is None
    assert job.location == "Serra – ES"
    assert job.description and job.description.startswith("Nível: Técnico")


def test_parse_nao_repete_estagio_no_titulo() -> None:
    assert "Vaga de estágio" in por_titulo()


def test_parse_curso_de_ti() -> None:
    job = por_titulo()["Estágio: Sistemas de Computação"]

    assert job.url == "https://www.superestagios.com.br/vaga/330950"


def test_parse_descarta_card_sem_link(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_html())

    assert all("Curso sem link" not in job.title for job in jobs)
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

    monkeypatch.setattr(superestagios, "_get_html", fake_get_html)

    jobs = collect(["python"])

    assert visitadas == list(superestagios.CITY_PAGES.values())
    assert len(jobs) == 4


def test_collect_todas_as_cidades_com_erro_levanta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(url: str) -> bytes:
        raise CollectorError("HTTP 500")

    monkeypatch.setattr(superestagios, "_get_html", explode)

    with pytest.raises(CollectorError, match="todas as páginas"):
        collect([])


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.url = superestagios.CITY_PAGES["vitoria"]


def test_get_html_usa_user_agent_do_projeto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capturado: dict = {}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        capturado.update(kwargs)
        return FakeResponse(200, b"<html></html>")

    monkeypatch.setattr(base.requests, "get", fake_get)

    assert superestagios._get_html(superestagios.CITY_PAGES["serra"]) == b"<html></html>"
    assert "JobWatch-ES" in capturado["headers"]["User-Agent"]
