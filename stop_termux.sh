#!/data/data/com.termux/files/usr/bin/bash
# سكربت إيقاف خوادم QUIZORA على Termux

RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m'

echo -e "${RED}🛑 جاري إيقاف جميع خدمات QUIZORA...${NC}"
pkill -f "python.*server.py" 2>/dev/null || true
pkill -f "php.*8080" 2>/dev/null || true
pkill -f "cloudflared" 2>/dev/null || true
sleep 1
echo -e "${GREEN}✓ تم إيقاف جميع العمليات بنجاح.${NC}"
