<?php
require_once 'src/Config.php';
require_once 'src/ProgressLogger.php';
require_once 'src/AnswerBank.php';
require_once 'src/QureoApiClient.php';

$api = new Quizora\QureoApiClient('474782804');
$api->login('474782804', 't6d_LkW?');

$lec = $api->fetchLectureDetails(90001030);
echo "=== LECTURE DETAILS 90001030 ===\n";
echo json_encode($lec, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT) . "\n";

$stu = $api->fetchStudentLectureAnswers(90001030);
echo "=== STUDENT ANSWERS 90001030 ===\n";
echo json_encode($stu, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT) . "\n";
