<?php
require_once __DIR__ . '/../src/Config.php';
require_once __DIR__ . '/../src/ProgressLogger.php';
require_once __DIR__ . '/../src/AnswerBank.php';
require_once __DIR__ . '/../src/QureoApiClient.php';

use Quizora\QureoApiClient;

$api = new QureoApiClient('474782804');
for ($sid = 21; $sid <= 50; $sid++) {
    $sec = $api->fetchSectionChapters($sid);
    if (!empty($sec)) {
        echo "Section {$sid}: count=" . count($sec) . " first=" . ($sec[0]['id'] ?? 'none') . PHP_EOL;
    }
}
