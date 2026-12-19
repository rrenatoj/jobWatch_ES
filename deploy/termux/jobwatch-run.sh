#!/data/data/com.termux/files/usr/bin/bash
# Roda 1 ciclo do JobWatch ES. Chamado pelo cron (8h e 14h).
# Instalar: cp deploy/termux/*.sh ~/bin/ && chmod 700 ~/bin/jobwatch-*.sh
export PATH=/data/data/com.termux/files/usr/bin:$PATH
APP="$HOME/JobWatch-ES"
LOCK="$HOME/.cache/jobwatch.lock"   # o mesmo lock do deploy: nunca rodam juntos
mkdir -p "$HOME/.cache" "$APP/logs"
cd "$APP" || exit 1
termux-wake-lock 2>/dev/null
exec flock -n "$LOCK" timeout 10m python main.py >> "$APP/logs/cron.log" 2>&1
