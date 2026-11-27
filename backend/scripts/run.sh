#!/data/data/com.termux/files/usr/bin/bash
set -eu

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
PORT="${PORT:-8700}"
LOCAL_URL="http://127.0.0.1:$PORT"

if ! command -v python >/dev/null 2>&1 || ! python -c 'import dotenv' >/dev/null 2>&1; then
    echo "متطلبات التشغيل غير مثبتة. شغّل bash backend/scripts/setup.sh أولًا." >&2
    exit 1
fi
if ! command -v curl >/dev/null 2>&1; then
    echo "curl غير مثبت. شغّل bash backend/scripts/setup.sh أولًا." >&2
    exit 1
fi

if curl --silent --fail --max-time 2 "$LOCAL_URL/api/health" >/dev/null 2>&1; then
    echo "الخادم يعمل بالفعل:"
    echo "الموقع: $LOCAL_URL/"
    echo "لوحة الإدارة: $LOCAL_URL/admin"
    if command -v termux-open-url >/dev/null 2>&1; then
        termux-open-url "$LOCAL_URL/" >/dev/null 2>&1 || true
    fi
    exit 0
fi

cd "$PROJECT_ROOT"
PORT="$PORT" QUIZORA_BIND_HOST="127.0.0.1" TOOL_NO_BROWSER="1" HEADLESS="1" \
    python backend/server.py &
SERVER_PID=$!
WAKE_LOCKED=0

cleanup() {
    if [ "$WAKE_LOCKED" -eq 1 ]; then
        termux-wake-unlock >/dev/null 2>&1 || true
    fi
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

server_ready=0
for _ in {1..30}; do
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        wait "$SERVER_PID" || true
        echo "توقف الخادم قبل أن يصبح جاهزًا." >&2
        exit 1
    fi
    if curl --silent --fail --max-time 2 "$LOCAL_URL/api/health" >/dev/null 2>&1; then
        server_ready=1
        break
    fi
    sleep 1
done

if [ "$server_ready" -ne 1 ]; then
    echo "لم يستجب الخادم المحلي على المنفذ $PORT." >&2
    exit 1
fi

if command -v termux-wake-lock >/dev/null 2>&1; then
    if termux-wake-lock >/dev/null 2>&1; then
        WAKE_LOCKED=1
    fi
fi

echo ""
echo "QUIZORA يعمل محليًا على الهاتف."
echo "الموقع: $LOCAL_URL/"
echo "لوحة الإدارة: $LOCAL_URL/admin"
echo "اترك Termux مفتوحًا؛ للإيقاف اضغط Ctrl+C."
if command -v termux-open-url >/dev/null 2>&1; then
    termux-open-url "$LOCAL_URL/" >/dev/null 2>&1 || true
fi

wait "$SERVER_PID"
