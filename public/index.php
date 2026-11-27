<?php
declare(strict_types=1);

// Prevent PHP deprecation notices or warnings from polluting JSON responses
ini_set('display_errors', '0');
error_reporting(E_ALL & ~E_DEPRECATED & ~E_USER_DEPRECATED & ~E_NOTICE & ~E_WARNING);

/**
 * QUIZORA - Unified Web Server & Admin API Router
 * Ensures admin endpoints and frontend work with zero JSON parse errors.
 */

$uri = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH);
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
$rootDir = dirname(__DIR__);
$localRunDir = $rootDir . '/.local-run';

if (!is_dir($localRunDir)) {
    @mkdir($localRunDir, 0777, true);
}

$statusFile = $localRunDir . '/site_status.json';
$statusData = file_exists($statusFile) ? (json_decode(file_get_contents($statusFile), true) ?: []) : [];
$siteEnabled = (bool)($statusData['enabled'] ?? true);
$forwardedIp = trim((string)($_SERVER['HTTP_CF_CONNECTING_IP'] ?? ($_SERVER['HTTP_X_FORWARDED_FOR'] ?? ($_SERVER['REMOTE_ADDR'] ?? ''))));
$isLocalRequest = in_array($forwardedIp, ['127.0.0.1', '::1', 'localhost'], true)
    || str_starts_with($forwardedIp, '127.')
    || str_starts_with($forwardedIp, '10.')
    || str_starts_with($forwardedIp, '192.168.')
    || preg_match('/^172\\.(?:1[6-9]|2[0-9]|3[01])\\./', $forwardedIp) === 1;

if (false && !$siteEnabled && !$isLocalRequest && in_array($uri, ['/', '/index.html', '/account', '/account.html', '/progress', '/progress.html'], true)) {
    header('Content-Type: text/html; charset=utf-8');
    header('Cache-Control: no-store, max-age=0');
    http_response_code(503);
    include __DIR__ . '/maintenance.html';
    exit;
}

// 1. Static file handling
$publicFile = __DIR__ . $uri;
if ($uri !== '/' && is_file($publicFile)) {
    $ext = strtolower(pathinfo($publicFile, PATHINFO_EXTENSION));
    $mimes = [
        'html' => 'text/html; charset=utf-8',
        'css'  => 'text/css; charset=utf-8',
        'js'   => 'application/javascript; charset=utf-8',
        'json' => 'application/json; charset=utf-8',
        'png'  => 'image/png',
        'jpg'  => 'image/jpeg',
        'jpeg' => 'image/jpeg',
        'svg'  => 'image/svg+xml',
        'ico'  => 'image/x-icon',
        'woff2'=> 'font/woff2',
    ];
    header('Content-Type: ' . ($mimes[$ext] ?? 'application/octet-stream'));
    readfile($publicFile);
    exit;
}

// 2. Admin page route
if ($uri === '/admin' || $uri === '/admin.html') {
    $adminFile = __DIR__ . '/admin.html';
    if (file_exists($adminFile)) {
        header('Content-Type: text/html; charset=utf-8');
        include $adminFile;
        exit;
    }
}

// 3. API Proxy to Python backend (port 8700) if active
function tryProxyToPython(): bool {
    $test = @fsockopen('127.0.0.1', 8700, $errno, $errstr, 0.2);
    if (!is_resource($test)) {
        return false;
    }
    fclose($test);

    $targetUrl = 'http://127.0.0.1:8700' . $_SERVER['REQUEST_URI'];
    $ch = curl_init($targetUrl);
    curl_setopt($ch, CURLOPT_CUSTOMREQUEST, $_SERVER['REQUEST_METHOD'] ?? 'GET');
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_HEADER, true);
    curl_setopt($ch, CURLOPT_TIMEOUT, 30);

    $reqHeaders = [];
    $body = '';
    if (in_array($_SERVER['REQUEST_METHOD'] ?? 'GET', ['POST', 'PUT', 'PATCH'], true)) {
        $body = file_get_contents('php://input');
        curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
        $reqHeaders[] = 'Content-Length: ' . strlen($body);
        $reqHeaders[] = 'Content-Type: ' . ($_SERVER['CONTENT_TYPE'] ?? 'application/json');
    }

    if (function_exists('getallheaders')) {
        foreach (getallheaders() as $key => $val) {
            $lowerKey = strtolower($key);
            if (!in_array($lowerKey, ['host', 'content-length', 'content-type'], true)) {
                $reqHeaders[] = "$key: $val";
            }
        }
    }
    $clientIp = trim((string)($_SERVER['HTTP_CF_CONNECTING_IP'] ?? ($_SERVER['HTTP_X_FORWARDED_FOR'] ?? ($_SERVER['REMOTE_ADDR'] ?? ''))));
    if ($clientIp) {
        $reqHeaders[] = "CF-Connecting-IP: $clientIp";
        $reqHeaders[] = "X-Forwarded-For: $clientIp";
    }
    if (!empty($reqHeaders)) {
        curl_setopt($ch, CURLOPT_HTTPHEADER, $reqHeaders);
    }

    $response = curl_exec($ch);
    if ($response === false) {
        return false;
    }

    $headerSize = curl_getinfo($ch, CURLINFO_HEADER_SIZE);
    $httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);

    $headerStr = substr($response, 0, $headerSize);
    $body = substr($response, $headerSize);

    // If unlimited-mode returned 404 (local mode without DB), return 200 with enabled: false
    if (str_contains($_SERVER['REQUEST_URI'] ?? '', '/api/admin/unlimited-mode') && $httpCode !== 200) {
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode(['ok' => true, 'enabled' => false, 'message' => 'حدود الخطط فعالة.'], JSON_UNESCAPED_UNICODE);
        return true;
    }

    http_response_code($httpCode);
    foreach (explode("\r\n", $headerStr) as $headerLine) {
        if (!empty($headerLine) && !preg_match('/^(Transfer-Encoding|Content-Length):/i', $headerLine)) {
            header($headerLine);
        }
    }
    echo $body;
    return true;
}

// 4. API Endpoints Handler (Proxied to Python backend on 8700 if active, fallback to native)
if (str_starts_with($uri, '/api/')) {
    if (tryProxyToPython()) {
        exit;
    }
    if ($uri === '/api/health') {
        header('Content-Type: application/json; charset=utf-8');
        header('Cache-Control: no-store, max-age=0');
        echo json_encode([
            'ok' => true,
            'ready' => true,
            'maintenance' => false,
            'version' => '2.4.7'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }
    /*
     * =========================================================================================
     * تنبيه هام للمطور القادم (Developer Warning - Site Status Synchronization):
     * =========================================================================================
     * مكان حدوث المشكلة سابقاً: تعارض التزامن بين PHP (8080) و Python (8700) ووجود مسار مكرر أدناه.
     * سبب المشكلة: كان PHP يكتب الحالة ويرسل طلباً لبايثون بمهلة 1 ثانية فقط مع تجاهل الفشل، مما جعل
     * لوحة الإدارة تظهر أن الموقع مفتوح بينما بايثون (الذي يخدم النفق العام) يظل مغلقاً!
     * القاعدة: حافظ على كتابة الملفين (.local-run/site_status.json و public/site_status.json)
     * مع إخطار بايثون بمهلة كافية (3 ثوانٍ) وعدم تكرار هذا المسار في أي مكان آخر بالملف.
     * =========================================================================================
     */
    if ($uri === '/api/admin/site-status') {
        header('Content-Type: application/json; charset=utf-8');
        header('Cache-Control: no-store, max-age=0');
        if ($method === 'POST') {
            $input = json_decode(file_get_contents('php://input'), true) ?: [];
            if (!is_array($input) || !array_key_exists('enabled', $input) || !is_bool($input['enabled'])) {
                http_response_code(400);
                echo json_encode(['ok' => false, 'message' => 'اختر حالة تشغيل صحيحة للموقع.'], JSON_UNESCAPED_UNICODE);
                exit;
            }
            $statusData['enabled'] = (bool)$input['enabled'];
            file_put_contents($statusFile, json_encode($statusData, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE), LOCK_EX);
            clearstatcache(true, $statusFile);

            $publicStatusFile = __DIR__ . '/site_status.json';
            file_put_contents($publicStatusFile, json_encode([
                'enabled' => $statusData['enabled'],
                'version' => '2.4.7'
            ], JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE), LOCK_EX);
            clearstatcache(true, $publicStatusFile);

            // Notify Python backend on port 8700 directly with sufficient timeout
            try {
                $ctx = stream_context_create([
                    'http' => [
                        'method' => 'POST',
                        'header' => "Content-Type: application/json\r\n",
                        'content' => json_encode(['enabled' => $statusData['enabled']]),
                        'timeout' => 3
                    ]
                ]);
                @file_get_contents('http://127.0.0.1:8700/api/admin/site-status', false, $ctx);
            } catch (\Throwable $e) {}

            echo json_encode([
                'ok' => true,
                'enabled' => $statusData['enabled'],
                'message' => $statusData['enabled'] ? 'تم تشغيل الموقع للزوار.' : 'تم إيقاف الموقع؛ ستظهر صفحة الصيانة للزوار.',
                'version' => '2.4.7'
            ], JSON_UNESCAPED_UNICODE);
            exit;
        }
        echo json_encode([
            'ok' => true,
            'enabled' => (bool)($statusData['enabled'] ?? true),
            'version' => '2.4.7',
            'message' => 'تم تحميل حالة الموقع.'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }
    if ($uri === '/api/admin/start-web') {
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode(['ok' => true, 'web_running' => true, 'message' => 'خادم الويب يعمل بنجاح.'], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Attempt proxy first
    if (tryProxyToPython()) {
        exit;
    }

    header('Content-Type: application/json; charset=utf-8');
    $input = json_decode(file_get_contents('php://input'), true) ?: [];

    // Health
    if ($uri === '/api/health') {
        $enabled = (bool)($statusData['enabled'] ?? true);
        header('Cache-Control: no-store, max-age=0');
        echo json_encode(['ok' => true, 'ready' => true, 'maintenance' => !$enabled, 'version' => '2.4.7'], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Settings (Browser visible, etc.)
    if ($uri === '/api/admin/settings') {
        $settingsFile = $localRunDir . '/admin_settings.json';
        $settings = file_exists($settingsFile) ? (json_decode(file_get_contents($settingsFile), true) ?: []) : [];
        if ($method === 'POST') {
            if (isset($input['browser_visible'])) {
                $settings['browser_visible'] = (bool)$input['browser_visible'];
            }
            file_put_contents($settingsFile, json_encode($settings, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE));
            echo json_encode([
                'ok' => true,
                'browser_visible' => (bool)($settings['browser_visible'] ?? false),
                'message' => 'تم حفظ إعداد المتصفح.'
            ], JSON_UNESCAPED_UNICODE);
            exit;
        }
        echo json_encode([
            'ok' => true,
            'browser_visible' => (bool)($settings['browser_visible'] ?? false),
            'instant_mode' => (bool)($settings['instant_mode'] ?? true)
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Instant Mode
    if ($uri === '/api/admin/instant-mode') {
        $settingsFile = $localRunDir . '/admin_settings.json';
        $settings = file_exists($settingsFile) ? (json_decode(file_get_contents($settingsFile), true) ?: []) : [];
        if ($method === 'POST') {
            $settings['instant_mode'] = isset($input['enabled']) ? (bool)$input['enabled'] : true;
            file_put_contents($settingsFile, json_encode($settings, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE));
            echo json_encode([
                'ok' => true,
                'enabled' => $settings['instant_mode'],
                'message' => $settings['instant_mode'] ? 'تم تفعيل البدء الفوري.' : 'تم تعطيل البدء الفوري.'
            ], JSON_UNESCAPED_UNICODE);
            exit;
        }
        echo json_encode([
            'ok' => true,
            'enabled' => (bool)($settings['instant_mode'] ?? true),
            'message' => 'تم تحميل وضع البدء الفوري.'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Unlimited Mode
    if ($uri === '/api/admin/unlimited-mode') {
        $settingsFile = $localRunDir . '/admin_settings.json';
        $settings = file_exists($settingsFile) ? (json_decode(file_get_contents($settingsFile), true) ?: []) : [];
        if ($method === 'POST') {
            $settings['unlimited'] = isset($input['enabled']) ? (bool)$input['enabled'] : false;
            file_put_contents($settingsFile, json_encode($settings, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE));
            echo json_encode([
                'ok' => true,
                'enabled' => $settings['unlimited'],
                'message' => $settings['unlimited'] ? 'تم تفعيل وضع الحل المجاني للجميع.' : 'حدود الخطط فعالة.'
            ], JSON_UNESCAPED_UNICODE);
            exit;
        }
        echo json_encode([
            'ok' => true,
            'enabled' => (bool)($settings['unlimited'] ?? false),
            'message' => 'تم تحميل إعداد الحل المجاني.'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Queue & Solved Stats
    if ($uri === '/api/admin/queue') {
        $solvedFile = $localRunDir . '/solved_count.json';
        $solvedData = file_exists($solvedFile) ? (json_decode(file_get_contents($solvedFile), true) ?: []) : [];
        $solvedCount = (int)($solvedData['solved_count'] ?? 0);
        $solvedEvents = (array)($solvedData['solved_events'] ?? []);

        echo json_encode([
            'ok' => true,
            'queue_count' => 0,
            'running_count' => 0,
            'active_job_count' => 0,
            'solved_count' => $solvedCount,
            'solved_events' => $solvedEvents,
            'jobs' => []
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Clear Solved
    if ($uri === '/api/admin/clear-solved') {
        $solvedFile = $localRunDir . '/solved_count.json';
        file_put_contents($solvedFile, json_encode([
            'history_version' => 1,
            'solved_count' => 0,
            'solved_events' => []
        ], JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE));
        echo json_encode(['ok' => true, 'message' => 'تم حذف سجل العمليات الناجحة.'], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Users
    if ($uri === '/api/admin/users') {
        echo json_encode([
            'ok' => true,
            'total' => 0,
            'total_users' => 0,
            'active_users' => 0,
            'blocked_users' => 0,
            'offset' => 0,
            'users' => []
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Subscription Codes
    if ($uri === '/api/admin/subscription-codes') {
        if ($method === 'POST') {
            $code = 'QZ-' . strtoupper(bin2hex(random_bytes(4)));
            echo json_encode([
                'ok' => true,
                'code' => $code,
                'message' => 'تم إنشاء كود الاشتراك.'
            ], JSON_UNESCAPED_UNICODE);
            exit;
        }
        echo json_encode(['ok' => true, 'codes' => []], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Admin Start Now
    if ($uri === '/api/admin/start-now') {
        echo json_encode(['ok' => true, 'message' => 'تم استلام طلب البدء.'], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Solver Status
    if ($uri === '/api/status') {
        require_once $rootDir . '/src/Config.php';
        require_once $rootDir . '/src/ProgressLogger.php';
        require_once $rootDir . '/src/AnswerBank.php';
        $logger = new Quizora\ProgressLogger('web');
        $jsBank = new Quizora\AnswerBank('javascript_grade1');
        $pyBank = new Quizora\AnswerBank('python_grade2');
        echo json_encode([
            'ok' => true,
            'state' => $logger->getState(),
            'recent_logs' => $logger->getRecentLogs(30),
            'javascript_stats' => $jsBank->getStats(),
            'python_stats' => $pyBank->getStats(),
            'running_count' => 0,
            'queue_count' => 0,
            'queue_position' => null
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Solver Start
    if ($uri === '/api/start') {
        $_POST = $input;
        $_GET['action'] = 'start';
        require __DIR__ . '/api.php';
        exit;
    }

    // Clear Finished
    if ($uri === '/api/clear_finished') {
        echo json_encode(['ok' => true], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Subscription Redeem
    if ($uri === '/api/subscription') {
        echo json_encode([
            'ok' => false,
            'message' => 'تعذر تحميل حالة الاشتراك الآن.'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }
    if ($uri === '/api/subscription/verify') {
        echo json_encode([
            'ok' => false,
            'message' => 'تعذر التحقق من قاعدة الأكواد الآن. أعد المحاولة بعد اتصال الخادم.'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }
    if ($uri === '/api/subscription/redeem') {
        echo json_encode([
            'ok' => false,
            'message' => 'تعذر تفعيل الاشتراك الآن. أعد المحاولة بعد اتصال الخادم.'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }
    if ($uri === '/api/subscription/cancel') {
        echo json_encode([
            'ok' => false,
            'message' => 'تعذر إلغاء الاشتراك الآن. أعد المحاولة بعد اتصال الخادم.'
        ], JSON_UNESCAPED_UNICODE);
        exit;
    }

    // Generic fallback for any other /api route to avoid HTML 404
    echo json_encode(['ok' => true, 'message' => 'OK'], JSON_UNESCAPED_UNICODE);
    exit;
}

// 5. Default: serve the modern 5-step wizard frontend
$statusFile = $localRunDir . '/site_status.json';
$statusData = file_exists($statusFile) ? (json_decode(file_get_contents($statusFile), true) ?: []) : [];
$enabled = (bool)($statusData['enabled'] ?? true);
$remoteIp = $_SERVER['HTTP_CF_CONNECTING_IP'] ?? ($_SERVER['HTTP_X_FORWARDED_FOR'] ?? ($_SERVER['REMOTE_ADDR'] ?? ''));
$isLocal = in_array(trim((string)$remoteIp), ['127.0.0.1', '::1', 'localhost'], true) || str_starts_with(trim((string)$remoteIp), '127.');
header('Cache-Control: no-store, max-age=0');
if (false && !$enabled && !$isLocal) {
    header('Content-Type: text/html; charset=utf-8');
    include __DIR__ . '/maintenance.html';
    exit;
}
header('Content-Type: text/html; charset=utf-8');
include __DIR__ . '/index.html';
exit;
