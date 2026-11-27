<?php
require_once 'C:/Users/HOSSAM/Desktop/QUIZORA/src/Config.php';
require_once 'C:/Users/HOSSAM/Desktop/QUIZORA/src/QureoApiClient.php';

use Quizora\QureoApiClient;

 = new QureoApiClient('487236685');

echo '=== ME / STUDENT INFO ===
';
 = ->get(\Quizora\Config::TP_BASE_URL . '/api/student/me');
print_r();

echo '=== COURSE INFO ===
';
 = ->get(\Quizora\Config::TP_BASE_URL . '/api/study/students/courses/javascript_ar');
print_r();

echo '=== ALL CHAPTERS LIST ===
';
 = ->get(\Quizora\Config::TP_BASE_URL . '/api/study/students/courses/javascript_ar/chapters');
if (empty(['data'])) {
     = ->get(\Quizora\Config::TP_BASE_URL . '/api/study/courses/javascript_ar/chapters');
}
print_r();
