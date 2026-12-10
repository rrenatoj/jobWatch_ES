import json
import logging
from pathlib import Path

import pytest

from collectors import base, solides
from collectors.solides import CollectorError, collect, extract_raw_jobs, parse
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "solides_jobs.html"


def load_html() -> bytes:
    return FIXTURE.read_bytes()


def por_titulo() -> dict[str, Job]:
    return {job.title: job for job in parse(load_html())}


def test_extrai_vagas_mesmo_divididas_entre_dois_push() -> None:
    raws = extract_raw_jobs(load_html().decode("utf-8"))

    assert [raw["id"] for raw in raws] == [964619, 963504, 963262, 1, 2]


def test_parse_converte_campos() -> None:
    jobs = parse(load_html())

    assert len(jobs) == 4
    assert jobs[0] == Job(
        title="Estágio Fiscal",
        company="QUANTUM SOLUCOES EMPRESARIAIS LTDA",
        location="Vitória, Espírito Santo",
        url="https://vagas.solides.com.br/vaga/964619",
        source="solides",
        description=None,
        published_at="2026-12-09",
        work_mode="presencial",
    )


def test_parse_modalidades() -> None:
    jobs = por_titulo()

    hibrido = jobs["Sr. Content Analyst - Analista de Conteúdo Sr. - híbrido - Vila Velha"]
    assert hibrido.work_mode == "hibrido"
    assert hibrido.location == "Vila Velha, Espírito Santo"

    remoto = jobs["TÉCNICO DE INSTALAÇÃO E ASSISTÊNCIA JR | VITÓRIA/ES"]
    assert remoto.work_mode == "remoto"
    assert remoto.location == "Remoto"


def test_parse_nao_usa_redirect_link_quebrado() -> None:
    assert all(job.url.startswith(solides.SITE_URL + "/vaga/") for job in parse(load_html()))


def test_parse_campos_ausentes_ficam_none() -> None:
    job = por_titulo()["Analista de Dados"]

    assert job.company is None
    assert job.location == "Espírito Santo"
    assert job.published_at is None


def test_parse_descarta_vaga_sem_titulo(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_html())

    assert all(job.url != f"{solides.SITE_URL}/vaga/1" for job in jobs)
    assert any("descartada" in record.message for record in caplog.records)


def test_parse_ignora_vaga_externa_sem_link(
    caplog: pytest.LogCaptureFixture,
) -> None:
    payload = (
        '{"jobs":[{"id":"hhfDYkqK46","title":"MECÂNICO","createdAt":"2026-12-04",'
        '"type":"externa","redirectLink":"https://comprex./vacancies/hhfDYkqK46"},'
        '{"id":10,"title":"Interna","createdAt":"2026-12-04"}]}'
    )
    html = f"<script>self.__next_f.push([1, {json.dumps(payload)}])</script>"

    with caplog.at_level(logging.INFO):
        jobs = parse(html)

    assert [job.title for job in jobs] == ["Interna"]
    assert any("1 vagas externas" in r.message for r in caplog.records)
    assert not any(r.levelno >= logging.WARNING for r in caplog.records)


@pytest.mark.parametrize(
    ("raw", "esperado"),
    [
        ({"homeOffice": True, "jobType": "presencial"}, "remoto"),
        ({"homeOffice": False, "jobType": "Híbrido"}, "hibrido"),
        ({"jobType": "remote"}, "remoto"),
        ({"jobType": "a combinar"}, None),
        ({}, None),
    ],
)
def test_work_mode(raw: dict, esperado: str | None) -> None:
    assert solides._work_mode(raw) == esperado


def test_parse_html_sem_payload_devolve_lista_vazia() -> None:
    assert parse("<html><body><script>var x = 1;</script></body></html>") == []


def test_parse_ignora_push_com_string_invalida() -> None:
    html = '<script>self.__next_f.push([1, "\\x"])</script>'
    assert parse(html) == []


def test_collect_visita_cada_cidade_e_remove_repetidas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visitadas: list[str] = []

    def fake_get_html(url: str) -> bytes:
        visitadas.append(url)
        return load_html()

    monkeypatch.setattr(solides, "_get_html", fake_get_html)

    jobs = collect(["python"])

    assert visitadas == list(solides.CITY_PAGES.values())
    assert len(jobs) == 4


def test_collect_cidade_com_erro_nao_derruba_as_outras(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake_get_html(url: str) -> bytes:
        if "serra" in url:
            raise CollectorError("HTTP 500")
        return load_html()

    monkeypatch.setattr(solides, "_get_html", fake_get_html)

    with caplog.at_level(logging.WARNING):
        assert len(collect([])) == 4

    assert any("serra falhou" in record.message for record in caplog.records)


def test_collect_todas_as_cidades_com_erro_levanta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(url: str) -> bytes:
        raise CollectorError("HTTP 500")

    monkeypatch.setattr(solides, "_get_html", explode)

    with pytest.raises(CollectorError, match="todas as páginas"):
        collect([])


def test_collect_avisa_pagina_vazia(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(solides, "_get_html", lambda url: b"<html></html>")

    with caplog.at_level(logging.WARNING):
        assert collect([]) == []

    assert any("layout" in record.message for record in caplog.records)


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.url = solides.CITY_PAGES["vitoria"]


def test_get_html_usa_user_agent_do_projeto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capturado: dict = {}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        capturado.update(kwargs)
        return FakeResponse(200, b"<html></html>")

    monkeypatch.setattr(base.requests, "get", fake_get)

    assert solides._get_html(solides.CITY_PAGES["serra"]) == b"<html></html>"
    assert "JobWatch-ES" in capturado["headers"]["User-Agent"]
