#!/data/data/com.termux/files/usr/bin/bash
# ==============================================================================
# سكريبت التشغيل التلقائي لمنصة QUIZORA على Termux (Python + PHP + Cloudflared)
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
RED='\033[0;31m'
NC='\033[0m'

# التوكن المعتمد لنفق Cloudflare
TUNNEL_TOKEN="eyJhIjoiNGVmZTRjODg2YzhiYThiNmYxMDkzOWU0ZTJhNmEzMjkiLCJ0IjoiMmM1M2UyZjYtZTVjMS00ODZiLTg3MmEtNWYzOGE1MmFiOWY5IiwicyI6Ik1qUXdaV0UxWmpBdE16YzBOaTAwTm1NNUxXSTBaV1F0WlRWaU9XUmpPV0pqWXpRMCJ9"

echo -e "${BLUE}======================================================${NC}"
echo -e "${CYAN}        ⚡ منصة QUIZORA - وضع التشغيل على الهاتف        ${NC}"
echo -e "${BLUE}======================================================${NC}"

# فحص ما إذا كان التثبيت قد تم مسبقاً والتأكد من قدرة cloudflared على العمل
if [ ! -f "$SCRIPT_DIR/.setup_completed" ] || ! command -v cloudflared &> /dev/null || ! cloudflared --version &> /dev/null; then
    echo -e "${YELLOW}⚙️ فحص المتطلبات وضبط حزمة cloudflared للأندرويد...${NC}"
    if ! bash "$SCRIPT_DIR/setup_termux.sh"; then
        echo -e "${RED}❌ فشل إعداد المتطلبات. تأكد من تشغيل: pkg install -y tur-repo && pkg install -y --reinstall cloudflared${NC}"
        exit 1
    fi
fi

if ! command -v cloudflared &> /dev/null; then
    echo -e "${RED}❌ أداة cloudflared غير موجودة.${NC}"
    echo -e "${YELLOW}يرجى تنفيذ: pkg install -y tur-repo && pkg install -y --reinstall cloudflared${NC}"
    exit 1
fi

# تنظيف وإيقاف أي خدمات سابقة
echo -e "\n${YELLOW}[1/4] إيقاف أي عمليات قديمة لضمان نظافة المنافذ...${NC}"
pkill -f "python.*server.py" 2>/dev/null || true
pkill -f "php.*8080" 2>/dev/null || true
pkill -f "cloudflared" 2>/dev/null || true
sleep 1

# دالة لتنظيف العمليات عند الخروج أو الضغط على Ctrl+C
cleanup() {
    echo -e "\n${RED}🛑 جاري إيقاف جميع خوادم QUIZORA بأمان...${NC}"
    kill $PYTHON_PID 2>/dev/null || true
    kill $PHP_PID 2>/dev/null || true
    pkill -f "cloudflared" 2>/dev/null || true
    echo -e "${GREEN}✓ تم إيقاف جميع العمليات بنجاح.${NC}"
    exit 0
}
trap cleanup SIGINT SIGTERM EXIT

# تشغيل خادم Python الخلفي (8700)
echo -e "${YELLOW}[2/4] تشغيل خادم بايثون الخلفي (المنفذ 8700)...${NC}"
python "$SCRIPT_DIR/backend/server.py" > "$SCRIPT_DIR/termux_python.log" 2>&1 &
PYTHON_PID=$!

# تشغيل خادم PHP المحلي (8080)
echo -e "${YELLOW}[3/4] تشغيل خادم PHP المحلي (المنفذ 8080)...${NC}"
php -S 127.0.0.1:8080 -t "$SCRIPT_DIR/public" > "$SCRIPT_DIR/termux_php.log" 2>&1 &
PHP_PID=$!

sleep 2

# فحص جاهزية الخادم
HEALTH=$(curl -s "http://127.0.0.1:8700/api/health" 2>/dev/null || echo "")
if [[ "$HEALTH" == *"\"ok\": true"* || "$HEALTH" == *"\"ok\":true"* || "$HEALTH" == *"\"version\""* ]]; then
    echo -e "${GREEN}✓ خادم بايثون يعمل بكفاءة! (الإصدار: 2.4.14)${NC}"
else
    echo -e "${YELLOW}⚠️ جاري بدء خادم بايثون...${NC}"
fi

# ربط نفق Cloudflare
echo -e "${YELLOW}[4/4] ربط النفق الرسمي (api.quizora.online -> 127.0.0.1:8700)...${NC}"
echo -e "${GREEN}------------------------------------------------------${NC}"
echo -e "${GREEN}🌐 الموقع المباشر يعمل الآن على: https://quizora.online${NC}"
echo -e "${CYAN}🔧 لوحة الإدارة من متصفح الهاتف: http://127.0.0.1:8080/admin${NC}"
echo -e "${YELLOW}📌 اضغط Ctrl + C في أي وقت لإيقاف السيرفر.${NC}"
echo -e "${GREEN}------------------------------------------------------${NC}\n"

# تشغيل النفق في الواجهة
cloudflared tunnel run --protocol http2 --token "$TUNNEL_TOKEN"
