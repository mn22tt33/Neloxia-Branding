<?php
require_once 'src/Config.php';
require_once 'src/ProgressLogger.php';
require_once 'src/AnswerBank.php';
require_once 'src/QureoApiClient.php';

$api = new Quizora\QureoApiClient('474782804');
$api->login('474782804', 't6d_LkW?');

$payload = [
    'value' => [
        'try' => [
            'lang' => 'javascript',
            'answer' => 'console.log("Hello");'
        ]
    ]
];
$res = $api->submitLectureTalk(9000103012, $payload);
echo 'Response code: ' . $res['code'] . "\n";
echo 'Response data: ' . json_encode($res['data'], JSON_UNESCAPED_UNICODE) . "\n";
