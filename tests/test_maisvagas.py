import json
import logging
from pathlib import Path

import pytest

from collectors import base, maisvagas
from collectors.maisvagas import CollectorError, collect, parse
from models import Job

FIXTURE = Path(__file__).parent / "fixtures" / "maisvagas_jobs.json"


def load_payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def por_titulo() -> dict[str, Job]:
    return {job.title: job for job in parse(load_payload())}


def test_parse_converte_campos() -> None:
    jobs = parse(load_payload())

    assert len(jobs) == 6
    assert jobs[0] == Job(
        title="Motorista (Nível 2)",
        company="INTERCORES",
        location="Serra, Espírito Santo",
        url="https://maisvagases.com.br/vaga/intercores/motorista-nivel-2-4dc28021",
        source="maisvagas",
        description=None,
        published_at="2026-12-09T21:22:44.178+00:00",
        work_mode="presencial",
    )


def test_parse_junta_varias_cidades_e_corrige_acento() -> None:
    jobs = por_titulo()

    assert jobs["Balconista"].location == (
        "Cariacica, Vila Velha, Vitória, Serra, Espírito Santo"
    )
    assert jobs["[PCD] Estagiário(a) Administrativo"].location == (
        "Grande Vitória, Espírito Santo"
    )


def test_parse_traduz_modalidade_e_remoto() -> None:
    jobs = por_titulo()

    assert jobs["Supervisor(a) de Vendas Externas | PJ"].work_mode == "hibrido"
    assert jobs["Analista de Suporte"].work_mode == "remoto"
    assert jobs["Analista de Suporte"].location == "Remoto"


def test_parse_modalidade_desconhecida_vira_none() -> None:
    payload = {
        "data": [
            {
                "title": "X",
                "url": "/vaga/x/1",
                "location": ["serra"],
                "modality": "a combinar",
            }
        ]
    }

    assert parse(payload)[0].work_mode is None


def test_parse_descarta_vaga_invalida(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        jobs = parse(load_payload())

    assert all(job.title != "Vaga sem link" for job in jobs)
    assert any("descartada" in record.message for record in caplog.records)


def test_collect_faz_uma_requisicao_e_ignora_termos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chamadas: list[dict] = []

    def fake_get_json(params: dict) -> dict:
        chamadas.append(dict(params))
        return load_payload()

    monkeypatch.setattr(maisvagas, "_get_json", fake_get_json)

    jobs = collect(["python", "suporte"])

    assert len(jobs) == 6
    assert chamadas == [{"limit": 100, "page": 1}]


def test_collect_rejeita_resposta_que_nao_e_objeto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(maisvagas, "_get_json", lambda params: [])

    with pytest.raises(CollectorError, match="não é um objeto"):
        collect([])


class FakeResponse:
    def __init__(self, status_code: int, payload: object = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.url = maisvagas.API_URL

    def json(self) -> object:
        if self._payload is None:
            raise ValueError("sem JSON")
        return self._payload


def test_get_json_usa_api_e_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    capturado: dict = {}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        capturado["url"] = url
        capturado.update(kwargs)
        return FakeResponse(200, {"data": []})

    monkeypatch.setattr(base.requests, "get", fake_get)

    assert maisvagas._get_json({"page": 1}) == {"data": []}
    assert capturado["url"] == maisvagas.API_URL
    assert "JobWatch-ES" in capturado["headers"]["User-Agent"]


def test_get_json_resposta_nao_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base.requests, "get", lambda *a, **k: FakeResponse(200))

    with pytest.raises(CollectorError, match="não é JSON"):
        maisvagas._get_json({})
