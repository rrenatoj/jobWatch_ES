import logging
from datetime import date
from pathlib import Path

import pytest

from collectors import base, catho
from collectors.catho import CollectorError, collect, parse, parse_date
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "catho_jobs.html"
HOJE = date(2026, 12, 10)


def load_html() -> bytes:
    return FIXTURE.read_bytes()


def por_titulo() -> dict[str, Job]:
    return {job.title: job for job in parse(load_html(), HOJE)}


def test_parse_converte_campos() -> None:
    jobs = parse(load_html(), HOJE)

    assert len(jobs) == 5
    assert jobs[1] == Job(
        title="Promotor de Merchandising",
        company="GLOBAL SERVIÇOS SANTO ANDRÉ.",
        location="Vitoria",
        url="https://www.catho.com.br/vagas/promotor-de-merchandising/39618248",
        source="catho",
        description=None,
        published_at="2026-12-09",
        work_mode=None,
    )


def test_parse_vaga_nacional_mantem_texto_de_varias_cidades() -> None:
    job = por_titulo()["Auxiliar de cozinha e atendente nos estados es mg pe ce ba"]

    assert job.location == "São Paulo + 26 cidades"
    assert job.published_at == "2026-12-07"


def test_parse_datas_dos_rotulos() -> None:
    jobs = por_titulo()

    assert jobs["Analista de Suporte Hoje"].published_at == "2026-12-10"
    assert jobs["Auxiliar de Operações de Valores"].published_at == "2026-12-04"
    assert jobs["Vendedor(a) Responsável Shopping Vila Velha"].published_at == (
        "2026-12-09"
    )


def test_parse_descarta_card_sem_link(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_html(), HOJE)

    assert all(job.title != "Vaga sem link" for job in jobs)
    assert any("descartada" in record.message for record in caplog.records)


def test_parse_html_sem_cards_devolve_lista_vazia() -> None:
    assert parse("<html><body></body></html>", HOJE) == []


@pytest.mark.parametrize(
    ("rotulo", "hoje", "esperado"),
    [
        ("Publicada Hoje", HOJE, "2026-12-10"),
        ("Publicada Ontem", HOJE, "2026-12-09"),
        ("Atualizada Ontem", HOJE, "2026-12-09"),
        ("Publicada em 23/11", HOJE, "2026-11-23"),
        ("Publicada em 10/12", HOJE, "2026-12-10"),
        # virada de ano: data no "futuro" é do ano passado
        ("Publicada em 28/12", date(2027, 1, 2), "2026-12-28"),
        # tolerância: até 2 dias no futuro continua no ano corrente
        ("Publicada em 11/12", HOJE, "2026-12-11"),
        ("Publicada em 12/12", HOJE, "2026-12-12"),
        ("Publicada em 13/12", HOJE, "2025-12-13"),
        ("Publicada em 01/01", date(2026, 12, 31), "2026-01-01"),
        ("Publicada Ontem", date(2027, 1, 1), "2026-12-31"),
        # 29/02 em ano sem bissexto: usa o ano anterior, se for bissexto
        ("Publicada em 29/02", date(2029, 3, 1), "2028-02-29"),
        ("Publicada em 29/02", date(2027, 3, 1), None),
        ("Publicada em 29/02", date(2028, 3, 1), "2028-02-29"),
        ("Publicada em 31/04", HOJE, None),
        ("Vaga patrocinada", HOJE, None),
        ("", HOJE, None),
    ],
)
def test_parse_date(rotulo: str, hoje: date, esperado: str | None) -> None:
    assert parse_date(rotulo, hoje) == esperado


def test_collect_visita_cada_cidade_e_remove_repetidas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visitadas: list[str] = []

    def fake_get_html(url: str) -> bytes:
        visitadas.append(url)
        return load_html()

    monkeypatch.setattr(catho, "_get_html", fake_get_html)

    jobs = collect(["python"])

    assert visitadas == list(catho.CITY_PAGES.values())
    assert all("/buscar/" not in url for url in visitadas)
    assert len(jobs) == 5


def test_collect_cidade_com_erro_nao_derruba_as_outras(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake_get_html(url: str) -> bytes:
        if "serra" in url:
            raise CollectorError("HTTP 403")
        return load_html()

    monkeypatch.setattr(catho, "_get_html", fake_get_html)

    with caplog.at_level(logging.WARNING):
        assert len(collect([])) == 5

    assert any("serra falhou" in record.message for record in caplog.records)


def test_collect_todas_as_cidades_com_erro_levanta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(url: str) -> bytes:
        raise CollectorError("HTTP 403")

    monkeypatch.setattr(catho, "_get_html", explode)

    with pytest.raises(CollectorError, match="todas as páginas"):
        collect([])


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.url = catho.CITY_PAGES["vitoria"]


def test_get_html_usa_user_agent_de_navegador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capturado: dict = {}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        capturado.update(kwargs)
        return FakeResponse(200, b"<html></html>")

    monkeypatch.setattr(base.requests, "get", fake_get)

    assert catho._get_html(catho.CITY_PAGES["serra"]) == b"<html></html>"
    assert capturado["headers"]["User-Agent"].startswith("Mozilla/5.0")
