#!/data/data/com.termux/files/usr/bin/bash
# CD do JobWatch ES no celular: puxa a main do GitHub se houver commit novo
# com CI verde, reinstala dependências, roda os testes e volta atrás se falhar.
# Chamado pelo cron 10 min antes de cada ciclo (7h50 e 13h50).
export PATH=/data/data/com.termux/files/usr/bin:$PATH
APP="$HOME/JobWatch-ES"
LOCK="$HOME/.cache/jobwatch.lock"
LOG="$APP/logs/deploy.log"
REPO_API="https://api.github.com/repos/rrenatoj/jobWatch_ES"
BRANCH="main"
mkdir -p "$HOME/.cache" "$APP/logs"

# Reexecuta a si mesmo segurando o lock (não atualiza no meio de um ciclo).
if [ -z "$JOBWATCH_DEPLOY_LOCKED" ]; then
  JOBWATCH_DEPLOY_LOCKED=1 exec flock -w 600 "$LOCK" "$0" "$@" >> "$LOG" 2>&1
fi

log() { echo "$(date '+%Y-%m-%dT%H:%M:%S%z') deploy $*"; }
cd "$APP" || { log "ERRO: pasta $APP não existe"; exit 1; }

if ! timeout 60 git fetch --quiet origin "$BRANCH"; then
  log "ERRO: git fetch falhou (sem internet?)"; exit 1
fi
ATUAL=$(git rev-parse HEAD)
NOVO=$(git rev-parse "origin/$BRANCH")
if [ "$ATUAL" = "$NOVO" ]; then
  log "nada novo (${ATUAL:0:7})"; exit 0
fi
if ! git merge-base --is-ancestor "$ATUAL" "$NOVO"; then
  log "ERRO: ${NOVO:0:7} não descende de ${ATUAL:0:7} (histórico reescrito?); nada feito"; exit 1
fi

# CI do commit novo precisa ter terminado e passado em todos os jobs.
CI=$(timeout 30 curl -fsS -H "Accept: application/vnd.github+json" \
  "$REPO_API/commits/$NOVO/check-runs" | python -c '
import json, sys
runs = json.load(sys.stdin).get("check_runs", [])
if not runs: print("sem-ci")
elif any(r["status"] != "completed" for r in runs): print("rodando")
elif all(r["conclusion"] == "success" for r in runs): print("ok")
else: print("falhou")
') || CI="erro-api"
if [ "$CI" != "ok" ]; then
  log "commit ${NOVO:0:7} não aplicado: CI=$CI"; exit 0
fi

REQ_ANTES=$(git rev-parse HEAD:requirements.txt)
git merge --ff-only --quiet "origin/$BRANCH" || { log "ERRO: merge falhou"; exit 1; }
if [ "$(git rev-parse HEAD:requirements.txt)" != "$REQ_ANTES" ]; then
  log "requirements.txt mudou: pip install"
  python -m pip install --quiet -r requirements.txt || log "AVISO: pip install falhou"
fi

if timeout 5m python -m pytest -q -p no:cacheprovider > "$APP/logs/deploy-pytest.log" 2>&1; then
  log "atualizado ${ATUAL:0:7} -> ${NOVO:0:7}: $(tail -1 "$APP/logs/deploy-pytest.log")"
else
  git reset --hard --quiet "$ATUAL"
  python -m pip install --quiet -r requirements.txt
  log "ROLLBACK: testes falharam em ${NOVO:0:7}, voltei para ${ATUAL:0:7} (ver logs/deploy-pytest.log)"
  exit 1
fi
