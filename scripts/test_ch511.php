<?php
require_once __DIR__ . '/../src/Config.php';
require_once __DIR__ . '/../src/ProgressLogger.php';
require_once __DIR__ . '/../src/AnswerBank.php';
require_once __DIR__ . '/../src/QureoApiClient.php';

use Quizora\QureoApiClient;

$api = new QureoApiClient('474782804');

$chInfo = $api->fetchChapterLectures(511001);
echo 'Chapter 511001 lectures: ' . json_encode($chInfo, JSON_UNESCAPED_UNICODE) . PHP_EOL;

$testInfo = $api->fetchChapterTest(511001);
echo 'Chapter 511001 test: ' . json_encode($testInfo, JSON_UNESCAPED_UNICODE) . PHP_EOL;
