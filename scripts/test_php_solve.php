<?php
// Test: solve lecture 90001030 talks with PHP SolverEngine (the WORKING engine)
require_once 'src/Config.php';
require_once 'src/ProgressLogger.php';
require_once 'src/AnswerBank.php';
require_once 'src/QureoApiClient.php';
require_once 'src/SolverEngine.php';

$api = new Quizora\QureoApiClient('474782804');
$api->login('474782804', 't6d_LkW?');
$logger = new Quizora\ProgressLogger('test_deep');
$answers = new Quizora\AnswerBank('javascript_grade1');
$solver = new Quizora\SolverEngine($api, $answers, $logger);

// Start lecture
$api->startLecture(90001030);

// Fetch details
$details = $api->fetchLectureDetails(90001030);
$talks = $details['talks'] ?? [];
$studentAnswers = $api->fetchStudentLectureAnswers(90001030);

echo "=== PHP SolverEngine: solving lecture 90001030 talks ===\n";
echo "Total talks: " . count($talks) . "\n";
echo "Student answers before: " . count($studentAnswers) . "\n";

$solvedCount = $solver->solveLectureTalks(90001030, 90001, $talks, $studentAnswers);
echo "Solved count: " . $solvedCount . "\n";

// Check after
$afterAnswers = $api->fetchStudentLectureAnswers(90001030);
echo "Student answers after: " . count($afterAnswers) . "\n";
foreach ($afterAnswers as $tid => $val) {
    echo "  Talk $tid => " . json_encode($val, JSON_UNESCAPED_UNICODE) . "\n";
}
