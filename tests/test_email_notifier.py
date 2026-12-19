import smtplib
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from email_notifier import EmailNotifier, build_html, build_subject, build_text
from models import Job
from notifier import NotifierError

AGORA = datetime(2026, 12, 10, 8, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))


def make_job(**overrides: object) -> Job:
    data: dict[str, object] = {
        "id": 1,
        "title": "Desenvolvedor Python Júnior",
        "url": "https://exemplo.com/vaga/1?a=1&b=2",
        "source": "gupy",
        "company": "Empresa X",
        "location": "Serra, Espírito Santo",
        "work_mode": "hibrido",
        "published_at": "2026-12-09T10:00:00.000Z",
    }
    data.update(overrides)
    return Job(**data)


class FakeSMTP:
    """Registra o que o notificador fez; pode falhar nas primeiras chamadas."""

    instances: list["FakeSMTP"] = []
    failures: list[Exception] = []

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host, self.port, self.timeout = host, port, timeout
        self.actions: list[str] = []
        self.sent: list = []
        FakeSMTP.instances.append(self)

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *exc: object) -> None:
        self.actions.append("quit")

    def starttls(self) -> None:
        self.actions.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.actions.append(f"login {user} {password}")
        if FakeSMTP.failures:
            raise FakeSMTP.failures.pop(0)

    def send_message(self, message: object) -> None:
        self.actions.append("send")
        self.sent.append(message)


@pytest.fixture(autouse=True)
def limpa_fake() -> None:
    FakeSMTP.instances = []
    FakeSMTP.failures = []


def notifier(**overrides: object) -> EmailNotifier:
    data: dict[str, object] = {
        "user": "eu@gmail.com",
        "password": "abcd efgh ijkl mnop",
        "smtp_factory": FakeSMTP,
        "clock": lambda: AGORA,
    }
    data.update(overrides)
    return EmailNotifier(**data)


def test_exige_usuario_e_senha(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EMAIL_USER", raising=False)
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)

    with pytest.raises(NotifierError, match="EMAIL_USER e EMAIL_PASSWORD"):
        EmailNotifier()


def test_le_do_ambiente_e_usa_padroes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMAIL_USER", "eu@gmail.com")
    monkeypatch.setenv("EMAIL_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.delenv("EMAIL_TO", raising=False)
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)
    monkeypatch.delenv("EMAIL_SMTP_PORT", raising=False)

    n = EmailNotifier()

    assert n.password == "abcdefghijklmnop"
    assert n.to == "eu@gmail.com"
    assert (n.host, n.port) == ("smtp.gmail.com", 587)


def test_porta_invalida(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMAIL_SMTP_PORT", "abc")

    with pytest.raises(NotifierError, match="EMAIL_SMTP_PORT"):
        notifier()


def test_envia_um_email_para_o_lote() -> None:
    jobs = [make_job(id=1), make_job(id=2, url="https://exemplo.com/2")]

    results = notifier().send_notifications(jobs)

    assert [(r.job_id, r.ok) for r in results] == [(1, True), (2, True)]
    assert len(FakeSMTP.instances) == 1
    smtp = FakeSMTP.instances[0]
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 587)
    assert smtp.actions == [
        "starttls",
        "login eu@gmail.com abcdefghijklmnop",
        "send",
        "quit",
    ]
    message = smtp.sent[0]
    assert message["To"] == "eu@gmail.com"
    assert message["Subject"] == "JobWatch ES — 2 vagas novas (10/12)"


def test_lista_vazia_nao_envia() -> None:
    assert notifier().send_notifications([]) == []
    assert FakeSMTP.instances == []


def test_vaga_sem_id_e_erro_de_uso() -> None:
    with pytest.raises(NotifierError, match="sem id"):
        notifier().send_notifications([make_job(id=None)])


def test_senha_errada_falha_todas_sem_repetir() -> None:
    FakeSMTP.failures = [smtplib.SMTPAuthenticationError(535, b"bad credentials")]

    results = notifier().send_notifications([make_job(id=1), make_job(id=2)])

    assert all(not r.ok for r in results)
    assert "senha de app" in (results[0].error or "")
    assert "abcd" not in (results[0].error or "")
    assert len(FakeSMTP.instances) == 1


def test_erro_temporario_tenta_de_novo() -> None:
    FakeSMTP.failures = [smtplib.SMTPServerDisconnected("caiu")]

    results = notifier().send_notifications([make_job()])

    assert results[0].ok
    assert len(FakeSMTP.instances) == 2


def test_erro_4xx_repete_e_desiste() -> None:
    FakeSMTP.failures = [
        smtplib.SMTPResponseException(421, b"tente depois"),
        smtplib.SMTPResponseException(421, b"tente depois"),
    ]

    results = notifier().send_notifications([make_job()])

    assert not results[0].ok
    assert results[0].error == "falha após 2 tentativas: SMTP 421"


def test_erro_5xx_nao_repete() -> None:
    FakeSMTP.failures = [smtplib.SMTPResponseException(550, b"recusado")]

    results = notifier().send_notifications([make_job()])

    assert results[0].error == "SMTP 550"
    assert len(FakeSMTP.instances) == 1


def test_porta_465_nao_usa_starttls() -> None:
    notifier(port=465).send_notifications([make_job()])

    assert "starttls" not in FakeSMTP.instances[0].actions


def test_assunto_singular() -> None:
    assert build_subject([make_job()], AGORA) == "JobWatch ES — 1 vaga nova (10/12)"


def test_html_agrupa_por_fonte_e_escapa() -> None:
    jobs = [
        make_job(title="Dev <script>", url="https://e.com/a?x=1&y=2"),
        make_job(id=2, source="catho", title="Vendedor", company=None,
                 location="Serra", work_mode=None, published_at=None),
    ]

    page = build_html(jobs, AGORA)

    assert "Gupy" in page and "Catho" in page
    assert page.index("Gupy") < page.index("Catho")
    assert "Dev &lt;script&gt;" in page
    assert 'href="https://e.com/a?x=1&amp;y=2"' in page
    assert "Empresa X · Serra, Espírito Santo · Híbrido · publicada em 09/12/2026" in page
    assert "2 vagas novas em 10/12/2026 às 08:30" in page


def test_texto_simples_tem_links() -> None:
    text = build_text([make_job()], AGORA)

    assert "== Gupy (1)" in text
    assert "https://exemplo.com/vaga/1?a=1&b=2" in text


def test_mensagem_tem_html_e_texto() -> None:
    message = notifier(to="outro@exemplo.com").build_message([make_job()])

    assert message["From"] == "JobWatch ES <eu@gmail.com>"
    assert message["To"] == "outro@exemplo.com"
    tipos = [part.get_content_type() for part in message.iter_parts()]
    assert tipos == ["text/plain", "text/html"]


def test_remoto_nao_repete_local_e_modalidade() -> None:
    text = build_text([make_job(location="Remoto", work_mode="remoto")], AGORA)

    assert "Remoto · Remoto" not in text
    assert "Empresa X · Remoto" in text


def test_modalidade_aparece_quando_difere_do_local() -> None:
    text = build_text([make_job()], AGORA)

    assert "Serra, Espírito Santo · Híbrido" in text
