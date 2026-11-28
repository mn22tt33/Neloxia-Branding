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
pkg install -y python php git curl wget proot

# 2. تثبيت مكتبات بايثون المطلوبة
echo -e "\n${YELLOW}[2/4] تثبيت مكتبات Python...${NC}"
pip install --no-cache-dir python-dotenv requests

# 3. تثبيت أداة Cloudflared الخاصة بكلاودفلير بنسخة أندرويد
echo -e "\n${YELLOW}[3/4] فحص وتثبيت أداة Cloudflared لنظام الهاتف...${NC}"

# حذف أي ملف سابق غير متوافق
rm -f "$PREFIX/bin/cloudflared" 2>/dev/null || true

# محاولة التثبيت عبر مستودع Termux الرسمي أولاً
echo -e "${BLUE}جاري تثبيت cloudflared من مستودعات Termux...${NC}"
pkg install -y tur-repo 2>/dev/null || true
pkg install -y cloudflared 2>/dev/null || true

# التحقق هل نجح التثبيت المباشر
if command -v cloudflared &> /dev/null && cloudflared --version &> /dev/null; then
    echo -e "${GREEN}✓ تم تثبيت cloudflared بنجاح وبشكل متوافق مع أندرويد!${NC}"
else
    echo -e "${YELLOW}جاري تحميل النسخة مع تفعيل دعم proot للأندرويد...${NC}"
    ARCH=$(uname -m)
    CF_RAW="$PREFIX/libexec/cloudflared-bin"
    mkdir -p "$PREFIX/libexec"

    if [[ "$ARCH" == "aarch64" || "$ARCH" == "arm64" ]]; then
        DOWNLOAD_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64"
    elif [[ "$ARCH" == *"arm"* ]]; then
        DOWNLOAD_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm"
    else
        DOWNLOAD_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
    fi

    curl -L "$DOWNLOAD_URL" -o "$CF_RAW"
    chmod +x "$CF_RAW"

    # إنشاء سكريبت تشغيل وسيط عبر proot لتخطي قيد Linker e_type: 2
    cat << 'WRAPPER' > "$PREFIX/bin/cloudflared"
#!/data/data/com.termux/files/usr/bin/bash
exec proot -0 "$PREFIX/libexec/cloudflared-bin" "$@"
WRAPPER
    chmod +x "$PREFIX/bin/cloudflared"
    echo -e "${GREEN}✓ تم تثبيت وإعداد cloudflared بنجاح عبر نظام التشغيل الآمن!${NC}"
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
