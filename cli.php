<?php
declare(strict_types=1);

require_once __DIR__ . '/src/Config.php';
require_once __DIR__ . '/src/ProgressLogger.php';
require_once __DIR__ . '/src/AnswerBank.php';
require_once __DIR__ . '/src/QureoApiClient.php';
require_once __DIR__ . '/src/SolverEngine.php';

use Quizora\Config;
use Quizora\ProgressLogger;
use Quizora\AnswerBank;
use Quizora\QureoApiClient;
use Quizora\SolverEngine;

echo "\033[36m" . str_repeat('=', 55) . "\033[0m\n";
echo "\033[32;1m   " . Config::APP_NAME . " v" . Config::APP_VERSION . " - منصة كيريو (PHP Native)\033[0m\n";
echo "\033[36m" . str_repeat('=', 55) . "\033[0m\n\n";

$options = getopt('', ['student-id::', 'password::', 'chapters::', 'term1::', 'course::']);

$studentId = $options['student-id'] ?? '';
$password = $options['password'] ?? '';
$chaptersArg = $options['chapters'] ?? '';
$courseArg = $options['course'] ?? '';
$isTerm1 = isset($options['term1']) || strtolower($chaptersArg) === 'term1' || $chaptersArg === '17';

if ($studentId === '') {
    echo "أدخل كود الطالب (Student ID): ";
    $studentId = trim((string)fgets(STDIN));
}

if ($password === '') {
    echo "أدخل كلمة المرور: ";
    $password = trim((string)fgets(STDIN));
}

if ($studentId === '' || $password === '') {
    echo "\033[31m[!] يجب إدخال كود الطالب وكلمة المرور.\033[0m\n";
    exit(1);
}

// Parse chapters filter (e.g. term1, 1-17, 90001-90017, python_all, python15, python16_25)
$chapterIds = [];
if ($chaptersArg === 'python_all' || $chaptersArg === 'python25' || ($courseArg === 'python_grade2' && empty($chaptersArg))) {
    $chapterIds = Config::getPythonAllChapters();
    $courseArg = 'python_grade2';
    echo "\033[32m[*] تم تحديد نطاق: منهج بايثون كاملاً (الفصول من 1 إلى 25)\033[0m\n";
} elseif ($chaptersArg === 'python16_25' || $chaptersArg === 'python_16_25') {
    $chapterIds = Config::getPython16To25Chapters();
    $courseArg = 'python_grade2';
    echo "\033[32m[*] تم تحديد نطاق: بايثون المستويات من 16 إلى 25\033[0m\n";
} elseif ($chaptersArg === 'python15' || $chaptersArg === 'python_1_15') {
    $chapterIds = Config::getPython1To15Chapters();
    $courseArg = 'python_grade2';
    echo "\033[32m[*] تم تحديد نطاق: بايثون المستويات من 1 إلى 15\033[0m\n";
} elseif ($isTerm1) {
    $chapterIds = Config::getTerm1Chapters();
    echo "\033[32m[*] تم تحديد نطاق: الترم الأول (الفصول من 1 إلى 17)\033[0m\n";
} elseif ($chaptersArg !== '') {
    $parts = explode(',', $chaptersArg);
    foreach ($parts as $p) {
        $p = trim($p);
        if (str_contains($p, '-')) {
            [$start, $end] = explode('-', $p, 2);
            for ($i = (int)$start; $i <= (int)$end; $i++) {
                $chapterIds[] = $i;
            }
        } elseif (is_numeric($p)) {
            $chapterIds[] = (int)$p;
        }
    }
} else {
    // Default to Term 1 if not specified
    $chapterIds = Config::getTerm1Chapters();
    echo "\033[32m[*] النطاق الافتراضي: الترم الأول (الفصول من 1 إلى 17)\033[0m\n";
}

$logger = new ProgressLogger(identifier: $studentId, cliEcho: true);

$isPython = ($courseArg === 'python_grade2' || $courseArg === 'python');
foreach ($chapterIds as $cid) {
    if ((int)$cid >= 500000 || str_starts_with((string)$cid, '511')) {
        $isPython = true;
        break;
    }
}
$answers = new AnswerBank($isPython ? 'python_grade2' : 'javascript_grade1');
$api = new QureoApiClient(identifier: $studentId, logger: $logger);

try {
    $api->login($studentId, $password, $isPython ? 'python_grade2' : 'javascript_grade1');
} catch (\Throwable $e) {
    echo "\033[31m[✗] فشل تسجيل الدخول: " . $e->getMessage() . "\033[0m\n";
    exit(1);
}

$solver = new SolverEngine($api, $answers, $logger);
$result = $solver->run($chapterIds);

echo "\n\033[32;1m[✓] اكتملت المهمة بنجاح!\033[0m\n";
echo "الفصول المكتملة: " . ($result['solved_chapters'] ?? 0) . "\n";
echo "الفقرات البرمجية والمحادثات: " . ($result['total_talks_solved'] ?? 0) . "\n";
