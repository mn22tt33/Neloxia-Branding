<?php
require_once __DIR__ . '/../src/Config.php';
require_once __DIR__ . '/../src/ProgressLogger.php';
require_once __DIR__ . '/../src/AnswerBank.php';
require_once __DIR__ . '/../src/QureoApiClient.php';

use Quizora\QureoApiClient;

$client = new QureoApiClient('487236685');
$profile = $client->fetchStudentProfile();
echo 'Profile: ' . json_encode($profile, JSON_UNESCAPED_UNICODE) . PHP_EOL;

$courses = $client->fetchCourses();
echo 'Courses: ' . json_encode($courses, JSON_UNESCAPED_UNICODE) . PHP_EOL;
