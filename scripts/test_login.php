<?php
require_once __DIR__ . '/../src/Config.php';
require_once __DIR__ . '/../src/ProgressLogger.php';
require_once __DIR__ . '/../src/AnswerBank.php';
require_once __DIR__ . '/../src/QureoApiClient.php';

use Quizora\QureoApiClient;

$api = new QureoApiClient('474782804');
$ok = $api->login('474782804', 't6d_LkW?');
echo 'Login result: ' . ($ok ? 'SUCCESS' : 'FAILED') . PHP_EOL;
if ($ok) {
    $profile = $api->fetchStudentProfile();
    echo 'Profile: ' . json_encode($profile, JSON_UNESCAPED_UNICODE) . PHP_EOL;
    $courses = $api->fetchCourses();
    echo 'Courses: ' . json_encode($courses, JSON_UNESCAPED_UNICODE) . PHP_EOL;
}
