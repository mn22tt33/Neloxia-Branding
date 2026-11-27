<?php
declare(strict_types=1);

require_once __DIR__ . '/../src/Config.php';
require_once __DIR__ . '/../src/ProgressLogger.php';
require_once __DIR__ . '/../src/AnswerBank.php';
require_once __DIR__ . '/../src/QureoApiClient.php';
require_once __DIR__ . '/../src/SolverEngine.php';

use Quizora\Config;
use Quizora\ProgressLogger;
use Quizora\AnswerBank;
use Quizora\QureoApiClient;
use Quizora\SolverEngine;

header('Content-Type: application/json; charset=utf-8');

$action = $_GET['action'] ?? $_POST['action'] ?? '';
$input = json_decode(file_get_contents('php://input'), true) ?: $_POST;

$course = trim((string)($input['course'] ?? $_GET['course'] ?? 'javascript_grade1'));
$logger = new ProgressLogger('web');
$answers = new AnswerBank($course);

switch ($action) {
    case 'status':
        $jsBank = new AnswerBank('javascript_grade1');
        $pyBank = new AnswerBank('python_grade2');
        echo json_encode([
            'ok' => true,
            'state' => $logger->getState(),
            'recent_logs' => $logger->getRecentLogs(30),
            'bank_stats' => $answers->getStats(),
            'javascript_stats' => $jsBank->getStats(),
            'python_stats' => $pyBank->getStats()
        ], JSON_UNESCAPED_UNICODE);
        break;

    case 'bank_stats':
        $jsBank = new AnswerBank('javascript_grade1');
        $pyBank = new AnswerBank('python_grade2');
        echo json_encode([
            'ok' => true,
            'stats' => $answers->getStats(),
            'javascript_stats' => $jsBank->getStats(),
            'python_stats' => $pyBank->getStats(),
            'all' => $answers->all()
        ], JSON_UNESCAPED_UNICODE);
        break;

    case 'save_chapter_answers':
        $chapterId = $input['chapter_id'] ?? null;
        $chapterAnswers = $input['answers'] ?? null;
        if (!$chapterId || !is_array($chapterAnswers)) {
            echo json_encode(['ok' => false, 'error' => 'بيانات الفصل غير مكتملة.'], JSON_UNESCAPED_UNICODE);
            exit;
        }
        $answers->setChapterAnswers($chapterId, $chapterAnswers);
        $saved = $answers->save();
        echo json_encode(['ok' => $saved, 'message' => 'تم حفظ إجابات الفصل بنجاح.'], JSON_UNESCAPED_UNICODE);
        break;

    case 'start':
        $studentId = trim((string)($input['student_id'] ?? ''));
        $password = trim((string)($input['password'] ?? ''));
        $chaptersRaw = $input['chapters'] ?? [];
        $scope = trim((string)($input['scope'] ?? ''));

        if ($studentId === '' || $password === '') {
            echo json_encode(['ok' => false, 'error' => 'يرجى إدخال كود الطالب وكلمة المرور.'], JSON_UNESCAPED_UNICODE);
            exit;
        }

        // Parse chapters (support Python 1-15, Python 1-25, JS Term 1, 1-20, 1-30, and Full 1-42 shortcuts)
        $course = trim((string)($input['course'] ?? ''));
        $chapterIds = [];
        $chaptersRawStr = is_string($chaptersRaw) ? trim($chaptersRaw) : '';

        if ($course === 'python_grade2' || $scope === 'python_all' || $scope === 'python25' || $scope === 'python15' || $scope === 'python_1_15' || $scope === 'python' || $scope === 'python16_25' || $scope === 'python_16_25') {
            $course = 'python_grade2';
            if ($scope === 'python15' || $scope === 'python_1_15') {
                $chapterIds = Config::getPython1To15Chapters();
            } elseif ($scope === 'python16_25' || $scope === 'python_16_25') {
                $chapterIds = Config::getPython16To25Chapters();
            } else {
                // الوضع الافتراضي لبايثون: حل المستويات من 1 إلى 25 كاملة
                $chapterIds = Config::getPythonAllChapters();
            }
        } elseif ($scope === '43-54' || $chaptersRawStr === '43-54' || $scope === '43_54') {
            $chapterIds = Config::getChapters43To54();
        } elseif ($scope === 'all' || $chaptersRawStr === 'all' || $chaptersRawStr === '1-54' || $scope === 'all54' || $chaptersRawStr === '54') {
            $chapterIds = Config::getAllChapters();
        } elseif ($scope === 'all42' || $chaptersRawStr === '42' || $chaptersRawStr === '1-42') {
            $chapterIds = Config::getChapters1To42();
        } elseif ($scope === '30' || $chaptersRawStr === '30' || $chaptersRawStr === '1-30' || $scope === 'all30') {
            $chapterIds = Config::getChapters1To30();
        } elseif ($scope === '20' || $chaptersRawStr === '20' || $chaptersRawStr === '1-20' || $scope === 'all20') {
            $chapterIds = Config::getChapters1To20();
        } elseif ($scope === 'term1' || $chaptersRawStr === 'term1' || $chaptersRawStr === '17' || $chaptersRawStr === '1-17') {
            $chapterIds = Config::getTerm1Chapters();
        } elseif (is_array($chaptersRaw)) {
            $chapterIds = array_map('intval', $chaptersRaw);
        } elseif ($chaptersRawStr !== '') {
            $isPy = ($course === 'python_grade2');
            foreach (explode(',', $chaptersRawStr) as $part) {
                $part = trim($part);
                if (str_contains($part, '-')) {
                    [$start, $end] = explode('-', $part, 2);
                    $startNum = (int)$start;
                    $endNum = (int)$end;
                    if ($isPy || $startNum >= 500000 || str_starts_with((string)$startNum, '511')) {
                        if ($startNum < 500000) $startNum += 511000;
                        if ($endNum < 500000) $endNum += 511000;
                    } else {
                        if ($startNum < 90000) $startNum += 90000;
                        if ($endNum < 90000) $endNum += 90000;
                    }
                    for ($i = $startNum; $i <= $endNum; $i++) $chapterIds[] = $i;
                } elseif (is_numeric($part)) {
                    $num = (int)$part;
                    if ($isPy || $num >= 500000 || str_starts_with((string)$num, '511')) {
                        if ($num < 500000) $num += 511000;
                    } else {
                        if ($num < 90000) $num += 90000;
                    }
                    $chapterIds[] = $num;
                }
            }
        }

        if (empty($chapterIds)) {
            $chapterIds = ($course === 'python_grade2') ? Config::getPythonAllChapters() : Config::getAllChapters();
        }

        // Auto-detect course from chapter IDs if not set
        if (empty($course)) {
            foreach ($chapterIds as $cid) {
                if ($cid >= 500000 || str_starts_with((string)$cid, '511')) {
                    $course = 'python_grade2';
                    break;
                }
            }
            if (empty($course)) $course = 'javascript_grade1';
        }

        $logger->clear();
        $mode = trim((string)($input['mode'] ?? 'browser'));

        $logger->updateState([
            'running' => true,
            'student_id' => $studentId,
            'status_text' => $mode === 'browser' ? 'جاري تشغيل محرك المتصفح الفعلي وكتابة الأكواد...' : 'جاري تسجيل الدخول إلى منصة كيريو...',
            'progress_percent' => 5
        ]);

        if ($mode === 'browser') {
            // Launch Browser Automation Engine (Python Playwright)
            $pyScript = escapeshellarg(dirname(__DIR__) . DIRECTORY_SEPARATOR . 'src' . DIRECTORY_SEPARATOR . 'BrowserEngine.py');
            $chaptersArg = !empty($chapterIds) ? implode(',', $chapterIds) : ($course === 'python_grade2' ? '511001' : '90001');
            $pyArgs = "--student-id " . escapeshellarg($studentId) . " --password " . escapeshellarg($password) . " --chapters " . escapeshellarg($chaptersArg) . " --course " . escapeshellarg($course);

            if (strncasecmp(PHP_OS, 'WIN', 3) === 0) {
                $cmd = "start /B \"\" python {$pyScript} {$pyArgs} > NUL 2>&1";
                pclose(popen($cmd, "r"));
            } else {
                $cmd = "python3 {$pyScript} {$pyArgs} > /dev/null 2>&1 &";
                exec($cmd);
            }
        } else {
            // Launch background PHP process on Windows (API Fast Mode)
            $phpCli = PHP_BINARY;
            $cliScript = escapeshellarg(dirname(__DIR__) . DIRECTORY_SEPARATOR . 'cli.php');
            $args = "--student-id=" . escapeshellarg($studentId) . " --password=" . escapeshellarg($password) . " --course=" . escapeshellarg($course);
            if (!empty($chapterIds)) {
                $args .= " --chapters=" . escapeshellarg(implode(',', $chapterIds));
            }

            if (strncasecmp(PHP_OS, 'WIN', 3) === 0) {
                $cmd = "start /B \"\" \"{$phpCli}\" {$cliScript} {$args} > NUL 2>&1";
                pclose(popen($cmd, "r"));
            } else {
                $cmd = "\"{$phpCli}\" {$cliScript} {$args} > /dev/null 2>&1 &";
                exec($cmd);
            }
        }

        echo json_encode([
            'ok' => true,
            'message' => 'تم بدء عملية الحل بنجاح في الخلفية.',
            'student_id' => $studentId
        ], JSON_UNESCAPED_UNICODE);
        break;

    case 'stop':
        $logger->updateState([
            'running' => false,
            'status_text' => 'تم إيقاف العملية بواسطة المستخدم.'
        ]);
        $logger->log('تم إيقاف عملية الحل بطلب من واجهة التحكم.', 'warn');
        echo json_encode(['ok' => true, 'message' => 'تم طلب الإيقاف.'], JSON_UNESCAPED_UNICODE);
        break;

    default:
        echo json_encode(['ok' => false, 'error' => 'إجراء غير معروف.'], JSON_UNESCAPED_UNICODE);
        break;
}
