import pytest

from models import Job, SendResult
from notifier import (
    NotifierError,
    TelegramNotifier,
    format_message,
)


def make_job(**overrides: object) -> Job:
    data: dict[str, object] = {
        "id": 1,
        "title": "Desenvolvedor Python Júnior",
        "url": "https://exemplo.com/vaga/1?a=1&b=2",
        "source": "gupy",
        "company": "Empresa X",
        "location": "Serra, ES",
    }
    data.update(overrides)
    return Job(**data)


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("sem json")
        return self._payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.calls: list[dict] = []

    def post(self, url: str, json: dict, timeout: float) -> FakeResponse:
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        return self.responses.pop(0)


def make_notifier(session: FakeSession, interval: float = 0) -> TelegramNotifier:
    return TelegramNotifier(
        token="TOKEN",
        chat_id="CHAT",
        session=session,
        interval=interval,
    )


def test_format_message_contem_campos_e_link() -> None:
    texto = format_message(make_job())

    assert "Nova vaga" in texto
    assert "Desenvolvedor Python Júnior" in texto
    assert "Empresa X · Serra, ES" in texto
    assert "Fonte: gupy" in texto
    assert 'href="https://exemplo.com/vaga/1?a=1&amp;b=2"' in texto


def test_format_message_escapa_html() -> None:
    texto = format_message(make_job(title="Dev <script> & Cia"))

    assert "&lt;script&gt;" in texto
    assert "&amp; Cia" in texto
    assert "<script>" not in texto


def test_envia_mensagem_com_payload_correto() -> None:
    session = FakeSession([FakeResponse(200, {"ok": True})])
    notifier = make_notifier(session)

    [result] = notifier.send_notifications([make_job()])

    assert result == SendResult(job_id=1, ok=True)
    assert session.calls[0]["url"].endswith("/botTOKEN/sendMessage")
    assert session.calls[0]["json"]["chat_id"] == "CHAT"
    assert session.calls[0]["json"]["parse_mode"] == "HTML"
    assert session.calls[0]["json"]["disable_web_page_preview"] is True


def test_erro_400_nao_repete_e_usa_descricao() -> None:
    session = FakeSession(
        [FakeResponse(400, {"ok": False, "description": "chat not found"})]
    )
    notifier = make_notifier(session)

    [result] = notifier.send_notifications([make_job()])

    assert result.ok is False
    assert "chat not found" in result.error
    assert len(session.calls) == 1


def test_erro_500_repete() -> None:
    session = FakeSession(
        [FakeResponse(500), FakeResponse(200, {"ok": True})]
    )
    notifier = make_notifier(session)

    [result] = notifier.send_notifications([make_job()])

    assert result.ok is True
    assert len(session.calls) == 2


def test_falha_de_rede_vira_resultado() -> None:
    import notifier as notifier_module

    class SessaoComErro:
        def post(self, *args: object, **kwargs: object) -> None:
            raise notifier_module.requests.ConnectionError("sem rede")

    telegram = TelegramNotifier(
        token="T", chat_id="C", session=SessaoComErro(), interval=0
    )

    [result] = telegram.send_notifications([make_job()])

    assert result.ok is False
    assert "erro de rede" in result.error


def test_rate_limit_espera_e_repete(monkeypatch: pytest.MonkeyPatch) -> None:
    import notifier as notifier_module

    esperas: list[float] = []
    monkeypatch.setattr(notifier_module.time, "sleep", esperas.append)

    session = FakeSession(
        [
            FakeResponse(429, {"parameters": {"retry_after": 7}}),
            FakeResponse(200, {"ok": True}),
        ]
    )
    notifier = make_notifier(session)

    [result] = notifier.send_notifications([make_job()])

    assert result.ok is True
    assert esperas == [7.0]


def test_intervalo_entre_mensagens(monkeypatch: pytest.MonkeyPatch) -> None:
    import notifier as notifier_module

    esperas: list[float] = []
    monkeypatch.setattr(notifier_module.time, "sleep", esperas.append)

    session = FakeSession(
        [FakeResponse(200, {"ok": True}), FakeResponse(200, {"ok": True})]
    )
    notifier = make_notifier(session, interval=2)

    resultados = notifier.send_notifications(
        [make_job(id=1), make_job(id=2, url="https://exemplo.com/2")]
    )

    assert len(resultados) == 2
    assert esperas == [2]


def test_sem_token_falha(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)

    with pytest.raises(NotifierError, match="TELEGRAM_BOT_TOKEN"):
        TelegramNotifier()


def test_vaga_sem_id_falha() -> None:
    session = FakeSession([])
    notifier = make_notifier(session)

    with pytest.raises(NotifierError, match="sem id"):
        notifier.send_notifications([make_job(id=None)])
