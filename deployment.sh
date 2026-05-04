#!/bin/bash
set -e

# ─── Configuration ────────────────────────────────────────────────────────────
APP_DIR="/opt/equali/equali"
VENV_DIR="$APP_DIR/venv"
REQUIREMENTS="$APP_DIR/requirements.txt"
LOG_FILE="/opt/equali/equali/equali.log"

echo "=========================================="
echo " Equali - Deployment Script"
echo " $(date '+%Y-%m-%d %H:%M:%S')"
echo "=========================================="

# ─── 1. Pull latest code ──────────────────────────────────────────────────────
echo ""
echo "[1/3] Pulling latest code from repository..."
cd "$APP_DIR"
git pull origin main
echo "      ✔ Code updated."

# ─── 2. Activate venv & update dependencies ──────────────────────────────────
echo ""
echo "[2/3] Checking for dependency updates..."
source "$VENV_DIR/bin/activate"

pip install --quiet --upgrade pip
pip install --quiet -r "$REQUIREMENTS"

echo "      ✔ Dependencies up to date."

# ─── 3. Kill old process & relaunch ───────────────────────────────────────────
echo ""
echo "[3/3] Restarting Equali app..."

# Kill existing streamlit/Equali.py process (if running)
sudo -n pkill -f "Equali.py" || true
sleep 2

# Relaunch in background as root, logging to file
sudo -n nohup "$VENV_DIR/bin/python3" "$VENV_DIR/bin/streamlit" run "$APP_DIR/Equali.py" \
    --server.address 0.0.0.0 \
    --server.port 80 \
    > "$LOG_FILE" 2>&1 &

sleep 3

# Confirm the process is running
if pgrep -f "Equali.py" > /dev/null; then
    echo "      ✔ App is running (PID: $(pgrep -f 'Equali.py'))."
else
    echo "      ✗ ERROR: App failed to start. Check logs: $LOG_FILE"
    exit 1
fi

echo ""
echo "=========================================="
echo " Deployment complete ✔"
echo "=========================================="
