#!/data/data/com.termux/files/usr/bin/bash
# ==============================================================================
# سكربت الإعداد والتثبيت التلقائي لمنصة QUIZORA على تطبيق Termux (أندرويد)
# ==============================================================================

set -e

GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${BLUE}======================================================${NC}"
echo -e "${GREEN}   🚀 بدء التثبيت التلقائي لمتطلبات منصة QUIZORA     ${NC}"
echo -e "${BLUE}======================================================${NC}"

# 1. التحقق من بيئة Termux وتحديث الحزم
echo -e "\n${YELLOW}[1/4] تحديث حزم Termux وتثبيت البرمجيات الأساسية...${NC}"
pkg update -y
pkg install -y python php git curl wget

# 2. تثبيت مكتبات بايثون المطلوبة
echo -e "\n${YELLOW}[2/4] تثبيت مكتبات Python...${NC}"
pip install --no-cache-dir python-dotenv requests

# 3. تثبيت أداة Cloudflared الرسمية المتوافقة مع أندرويد
echo -e "\n${YELLOW}[3/4] تثبيت أداة Cloudflared المتوافقة مع نظام أندرويد...${NC}"

# تنظيف أي نسخ قديمة غير متوافقة تسبب خطأ e_type: 2
rm -f "$PREFIX/bin/cloudflared" 2>/dev/null || true
rm -rf "$PREFIX/libexec/cloudflared-bin" 2>/dev/null || true

# تثبيت مستودع tur-repo وتحديث القوائم لتنزيل cloudflared بنسخة أندرويد الأصلية (PIE)
echo -e "${BLUE}إضافة مستودع tur-repo وتحديث الفهارس...${NC}"
pkg install -y tur-repo
pkg update -y
pkg install -y cloudflared

if command -v cloudflared &> /dev/null && cloudflared --version &> /dev/null; then
    echo -e "${GREEN}✓ تم تثبيت cloudflared المخصص للأندرويد بنجاح!${NC}"
    cloudflared --version
else
    echo -e "${RED}⚠️ تعذر تثبيت cloudflared عبر الحزم، يرجى التأكد من اتصال الإنترنت.${NC}"
    exit 1
fi

# 4. إعداد الصلاحيات
echo -e "\n${YELLOW}[4/4] ضبط صلاحيات التشغيل للملفات...${NC}"
chmod +x "$(dirname "$0")"/*.sh 2>/dev/null || true

# علامة اكتمال التثبيت
touch "$(dirname "$0")/.setup_completed"

echo -e "\n${GREEN}======================================================${NC}"
echo -e "${GREEN}   🎉 تم تثبيت جميع المتطلبات بنجاح وبشكل كامل!      ${NC}"
echo -e "${BLUE}   للتشغيل المباشر الآن، اكتب فقط:                    ${NC}"
echo -e "${YELLOW}   ./run_termux.sh                                    ${NC}"
echo -e "${GREEN}======================================================${NC}\n"
