#!/bin/bash
#
# Docker Image Proxy Server Installer
#

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

INSTALL_DIR="/opt/docker-proxy"
SERVICE_FILE="docker-proxy.service"
LOG_DIR="/var/log/docker-proxy"

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  Docker Image Proxy Server Installer${NC}"
echo -e "${GREEN}========================================${NC}"

if [[ $EUID -ne 0 ]]; then
   echo -e "${RED}This script must be run as root${NC}"
   exit 1
fi

if ! command -v docker &> /dev/null; then
    echo -e "${RED}Docker is not installed. Please install Docker first.${NC}"
    exit 1
fi

echo -e "${YELLOW}1. Installing dependencies...${NC}"
apt-get update && apt-get install -y python3 python3-pip python3-venv

echo -e "${YELLOW}2. Creating directories...${NC}"
mkdir -p "$INSTALL_DIR"
mkdir -p "$LOG_DIR"
mkdir -p "$INSTALL_DIR/images"

echo -e "${YELLOW}3. Copying files...${NC}"
cp docker_proxy.py "$INSTALL_DIR/"
cp requirements.txt "$INSTALL_DIR/"
cp .env.example "$INSTALL_DIR/.env"
cp README.md "$INSTALL_DIR/"

echo -e "${YELLOW}4. Creating virtual environment...${NC}"
cd "$INSTALL_DIR"
python3 -m venv venv

echo -e "${YELLOW}5. Installing Python packages...${NC}"
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt

echo -e "${YELLOW}6. Installing systemd service...${NC}"
cp "$SERVICE_FILE" /etc/systemd/system/

echo -e "${YELLOW}7. Activating service...${NC}"
systemctl daemon-reload
systemctl enable docker-proxy.service

echo -e "${YELLOW}8. Configuring logrotate...${NC}"
cat > /etc/logrotate.d/docker-proxy << EOF
$LOG_DIR/*.log {
    daily
    rotate 7
    compress
    delaycompress
    missingok
    notifempty
    create 0644 root root
    sharedscripts
    postrotate
        systemctl reload docker-proxy 2>/dev/null || true
    endscript
}
EOF

echo -e "${YELLOW}9. Starting service...${NC}"
systemctl start docker-proxy.service

sleep 2
if systemctl is-active --quiet docker-proxy.service; then
    echo -e "${GREEN}✅ Service started successfully!${NC}"
else
    echo -e "${RED}❌ Service failed to start${NC}"
    echo "Check logs: journalctl -u docker-proxy -f"
    exit 1
fi

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}✅ Installation completed!${NC}"
echo -e "${GREEN}========================================${NC}"
echo
echo -e "📍 Service available at: ${GREEN}http://$(hostname -I | cut -d' ' -f1):5000${NC}"
echo
echo -e "📝 Commands:"
echo -e "  ${YELLOW}systemctl status docker-proxy${NC}"
echo -e "  ${YELLOW}systemctl restart docker-proxy${NC}"
echo -e "  ${YELLOW}journalctl -u docker-proxy -f${NC}"
echo
echo -e "📂 Files:"
echo -e "  App: ${INSTALL_DIR}"
echo -e "  Cache: ${INSTALL_DIR}/images"
echo -e "  Logs: ${LOG_DIR}"
echo -e "  Config: ${INSTALL_DIR}/.env"
