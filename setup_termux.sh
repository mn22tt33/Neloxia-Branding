#!/data/data/com.termux/files/usr/bin/bash
# ==============================================================================
# سكريبت الإعداد والتثبيت التلقائي لمنصة QUIZORA على تطبيق Termux (أندرويد)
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
pkg update -y || true
pkg install -y python php git curl wget || true

# 2. تثبيت مكتبات بايثون المطلوبة
echo -e "\n${YELLOW}[2/4] تثبيت مكتبات Python...${NC}"
pip install --no-cache-dir python-dotenv requests || true

# 3. تثبيت/إصلاح أداة Cloudflared المتوافقة مع أندرويد
echo -e "\n${YELLOW}[3/4] فحص وتثبيت أداة Cloudflared المتوافقة مع نظام أندرويد...${NC}"

CF_BIN="$PREFIX/bin/cloudflared"

# إذا كانت الأداة موجودة وتعمل بالفعل بنجاح نتفادى أي مسح
if command -v cloudflared &> /dev/null && cloudflared --version &> /dev/null; then
    echo -e "${GREEN}✓ أداة cloudflared مثبتة وتعمل بنجاح!${NC}"
    cloudflared --version
else
    echo -e "${BLUE}إضافة مستودع tur-repo وتثبيت/إصلاح cloudflared...${NC}"
    pkg install -y tur-repo 2>/dev/null || true
    pkg update -y || true
    
    # محاولة التثبيت العادي أولاً
    pkg install -y cloudflared 2>/dev/null || true
    
    # إذا كانت الحزمة مسجلة في apt لكن الملف التنفيذي مفقود، نقوم بفرض إعادة التثبيت (reinstall)
    if [ ! -f "$CF_BIN" ] || ! "$CF_BIN" --version &> /dev/null; then
        echo -e "${YELLOW}🔄 فرض إعادة تثبيت الحزمة (reinstall) لاسترجاع الملف التنفيذي...${NC}"
        apt-get install --reinstall -y cloudflared 2>/dev/null || pkg reinstall -y cloudflared 2>/dev/null || true
    fi

    # إذا استمر عدم وجود الأداة، نقوم بتنزيل النسخة المباشرة المتوافقة مع المعمارية
    if [ ! -f "$CF_BIN" ] || ! "$CF_BIN" --version &> /dev/null; then
        ARCH=$(uname -m)
        echo -e "${YELLOW}🌐 جاري تنزيل النسخة المباشرة لمعمارية ($ARCH)...${NC}"
        CF_URL=""
        if [[ "$ARCH" == "aarch64" || "$ARCH" == "arm64" ]]; then
            CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64"
        elif [[ "$ARCH" == "armv7l" || "$ARCH" == "arm" ]]; then
            CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm"
        elif [[ "$ARCH" == "x86_64" ]]; then
            CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
        fi

        if [ -n "$CF_URL" ]; then
            curl -fsSL "$CF_URL" -o "$CF_BIN" 2>/dev/null || wget -qO "$CF_BIN" "$CF_URL" 2>/dev/null || true
            chmod +x "$CF_BIN" 2>/dev/null || true
        fi
    fi

    if command -v cloudflared &> /dev/null && cloudflared --version &> /dev/null; then
        echo -e "${GREEN}✓ تم تثبيت cloudflared المخصص للأندرويد بنجاح!${NC}"
        cloudflared --version
    else
        echo -e "${RED}⚠️ تعذر تثبيت cloudflared عبر الحزم التلقائية.${NC}"
        echo -e "${YELLOW}نفّذ الأمر التالي في Termux لإصلاحها فوراً:${NC}"
        echo -e "${GREEN}pkg install -y tur-repo && pkg install -y --reinstall cloudflared${NC}"
        exit 1
    fi
fi

# 4. إعداد الصلاحيات
echo -e "\n${YELLOW}[4/4] ضبط صلاحيات التشغيل للملفات...${NC}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
chmod +x "$SCRIPT_DIR"/*.sh 2>/dev/null || true

# علامة اكتمال التثبيت
touch "$SCRIPT_DIR/.setup_completed"

echo -e "\n${GREEN}======================================================${NC}"
echo -e "${GREEN}   🎉 تم تثبيت جميع المتطلبات بنجاح وبشكل كامل!      ${NC}"
echo -e "${BLUE}   للتشغيل المباشر الآن، اكتب فقط:                    ${NC}"
echo -e "${YELLOW}   ./run_termux.sh                                    ${NC}"
echo -e "${GREEN}======================================================${NC}\n"
