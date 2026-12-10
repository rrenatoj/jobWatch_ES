# JobWatch ES

Monitor pessoal de oportunidades de emprego. Documentação completa em
`~/Documents/pop_vault/jobWatch_ES/`.

## Estado

M0–M6 concluídos: configuração validada, logging com `run_id`, modelo de vaga,
banco SQLite com deduplicação, filtros, coletor da Gupy, notificador Telegram
e ciclo completo. Falta o agendamento (cron).

## Requisitos

- Python 3.11+

## Instalação

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env
```

## Uso

```bash
python main.py
python main.py --dry-run
python main.py --config /caminho/config.json
```

Códigos de saída: `0` sucesso, `1` falha fatal (configuração ou banco).

## Testes

```bash
pytest -q
```
