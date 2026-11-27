#!/data/data/com.termux/files/usr/bin/bash
set -eu

echo "============================================================"
echo "       تثبيت متطلبات QUIZORA على Termux"
echo "============================================================"

pkg update -y
pkg install python curl -y
python -m pip install "python-dotenv>=1.0,<2"

if ! python -c 'import dotenv' >/dev/null 2>&1; then
    echo "تعذر تثبيت python-dotenv. أعد تشغيل setup.sh وحاول مرة أخرى." >&2
    exit 1
fi

echo ""
echo "تم التثبيت."
echo "شغّل الأداة محليًا بالأمر: bash backend/scripts/run.sh"
echo "الموقع ولوحة الإدارة سيعملان على هذا الهاتف فقط، دون ngrok."
echo "============================================================"
