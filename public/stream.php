<?php
declare(strict_types=1);

require_once __DIR__ . '/../src/Config.php';
require_once __DIR__ . '/../src/ProgressLogger.php';

use Quizora\Config;
use Quizora\ProgressLogger;

@set_time_limit(0);

// Disable all buffering
if (function_exists('apache_setenv')) {
    @apache_setenv('no-gzip', '1');
}
@ini_set('zlib.output_compression', '0');
@ini_set('implicit_flush', '1');
for ($i = 0; $i < ob_get_level(); $i++) {
    ob_end_flush();
}
ob_implicit_flush(true);

header('Content-Type: text/event-stream; charset=utf-8');
header('Cache-Control: no-cache, no-store, must-revalidate');
header('Connection: keep-alive');
header('X-Accel-Buffering: no');

$studentId = $_GET['student_id'] ?? 'web';
$logger = new ProgressLogger($studentId);

$lastLogCount = 0;
$startTime = time();

while (true) {
    if (connection_aborted() || (time() - $startTime) > 25) {
        break;
    }

    $state = $logger->getState();
    $logs = $logger->getRecentLogs(60);

    // Send payload
    $payload = json_encode([
        'state' => $state,
        'logs' => $logs,
        'time' => time()
    ], JSON_UNESCAPED_UNICODE);

    echo "data: {$payload}\n\n";
    @flush();

    // If solved and not running for over 10 seconds, slow down interval
    usleep(800000); // 800ms
}
