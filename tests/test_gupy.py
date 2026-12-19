import json
import logging
from pathlib import Path

import pytest

from collectors import base, gupy
from collectors.gupy import CollectorError, collect, parse
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "gupy_jobs.json"


def load_payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_parse_converte_campos() -> None:
    jobs = parse(load_payload())

    assert len(jobs) == 3
    primeiro = jobs[0]
    assert primeiro == Job(
        title="Desenvolvedor Python Júnior",
        company="Empresa X",
        location="Serra, Espírito Santo",
        url="https://empresax.gupy.io/job/abc123?jobBoardSource=gupy_portal",
        source="gupy",
        description="Desenvolvimento de APIs em Python.",
        published_at="2026-12-05T10:00:00.000Z",
        work_mode="presencial",
    )


def test_parse_traduz_modalidade_e_remoto() -> None:
    jobs = parse(load_payload())

    por_titulo = {job.title: job for job in jobs}
    assert por_titulo["QA Tester"].work_mode == "remoto"
    assert por_titulo["QA Tester"].location == "Remoto"
    assert por_titulo["Analista de Dados"].work_mode == "hibrido"


def test_parse_descarta_vaga_invalida(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_payload())

    assert all(job.title != "Vaga sem link" for job in jobs)
    assert any("descartada" in record.message for record in caplog.records)


def test_collect_pagina_e_combina_escopos(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[dict] = []

    def fake_get_json(params: dict) -> dict:
        chamadas.append(dict(params))
        if "state" in params:
            if params["offset"] == 0:
                return {
                    "data": [
                        {"name": "A", "jobUrl": "https://e.com/a"},
                        {"name": "B", "jobUrl": "https://e.com/b"},
                    ],
                    "pagination": {"total": 3, "limit": 2, "offset": 0},
                }
            return {
                "data": [{"name": "C", "jobUrl": "https://e.com/c"}],
                "pagination": {"total": 3, "limit": 2, "offset": 2},
            }
        return {
            "data": [{"name": "D", "jobUrl": "https://e.com/d"}],
            "pagination": {"total": 1, "limit": 2, "offset": 0},
        }

    monkeypatch.setattr(gupy, "_get_json", fake_get_json)

    jobs = collect(["python"], state="Espírito Santo")

    assert [job.title for job in jobs] == ["A", "B", "C", "D"]
    offsets_estado = [c["offset"] for c in chamadas if "state" in c]
    assert offsets_estado == [0, 2]
    assert all(c["jobName"] == "python" for c in chamadas)
    assert any("workplaceType" in c for c in chamadas)


def test_collect_ignora_termo_vazio(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[dict] = []
    monkeypatch.setattr(gupy, "_get_json", lambda params: chamadas.append(params) or {})

    assert collect(["", "  "]) == []
    assert chamadas == []


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.url = "https://portal.gupy.io/api/job-search/jobs"

    def json(self) -> dict:
        return self._payload


def test_get_json_repete_em_erro_servidor(monkeypatch: pytest.MonkeyPatch) -> None:
    respostas = [
        FakeResponse(500),
        FakeResponse(200, {"data": [], "pagination": {"total": 0}}),
    ]
    monkeypatch.setattr(base.requests, "get", lambda *a, **k: respostas.pop(0))

    assert gupy._get_json({"jobName": "python"}) == {
        "data": [],
        "pagination": {"total": 0},
    }
    assert respostas == []


def test_get_json_nao_repete_erro_cliente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base.requests, "get", lambda *a, **k: FakeResponse(400))

    with pytest.raises(CollectorError, match="HTTP 400"):
        gupy._get_json({"jobName": "python"})


def test_get_json_falha_apos_retentativas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base.requests, "get", lambda *a, **k: FakeResponse(503))

    with pytest.raises(CollectorError, match="2 tentativas"):
        gupy._get_json({"jobName": "python"})


def test_get_json_trata_erro_de_rede(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*args: object, **kwargs: object) -> None:
        raise base.requests.ConnectionError("sem rede")

    monkeypatch.setattr(base.requests, "get", explode)

    with pytest.raises(CollectorError, match="erro de rede"):
        gupy._get_json({"jobName": "python"})


def test_parse_ignora_pagina_desativada(caplog: pytest.LogCaptureFixture) -> None:
    payload = {
        "data": [
            {
                "name": "Analista de Infraestrutura de TI",
                "careerPageName": "Account Manager Jr",
                "jobUrl": "https://taking&140986&inactive.gupy.io/job/xyz?jobBoardSource=gupy_portal",
                "workplaceType": "remote",
            },
            {
                "name": "Técnico de Suporte",
                "careerPageName": "Empresa Y",
                "jobUrl": "https://empresay.gupy.io/job/abc?jobBoardSource=gupy_portal",
                "workplaceType": "on-site",
                "city": "Vitória",
                "state": "Espírito Santo",
            },
        ]
    }
    with caplog.at_level(logging.INFO):
        jobs = parse(payload)

    assert [job.title for job in jobs] == ["Técnico de Suporte"]
    assert any("desativada" in record.message for record in caplog.records)
