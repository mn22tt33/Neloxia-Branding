<?php
declare(strict_types=1);

namespace Quizora;

class QureoApiClient
{
    private string $cookieFile;
    private string $studentId = '';
    private bool $authenticated = false;
    private ?array $studentProfile = null;
    private ?ProgressLogger $logger = null;

    public function __construct(string $identifier = 'default', ?ProgressLogger $logger = null)
    {
        $this->cookieFile = Config::getCookiePath($identifier);
        $this->logger = $logger;
        $dir = dirname($this->cookieFile);
        if (!is_dir($dir)) {
            @mkdir($dir, 0777, true);
        }
    }

    public function setLogger(ProgressLogger $logger): void
    {
        $this->logger = $logger;
    }

    public function isAuthenticated(): bool
    {
        return $this->authenticated;
    }

    public function getStudentProfile(): ?array
    {
        return $this->studentProfile;
    }

    /**
     * Authenticate student using student_id and password, and automatically select the chosen course.
     */
    public function login(string $studentId, string $password, string $targetCourse = 'auto'): bool
    {
        $this->studentId = trim($studentId);
        $password = trim($password);

        if ($this->studentId === '' || $password === '') {
            throw new \InvalidArgumentException('يجب إدخال كود الطالب وكلمة المرور.');
        }

        // Clean any old cookie file
        if (file_exists($this->cookieFile)) {
            @unlink($this->cookieFile);
        }

        $this->log("جاري تسجيل الدخول السريع للطالب: {$this->studentId}...", 'info');

        $loginUrl = Config::TP_BASE_URL . Config::LOGIN_ENDPOINT;
        $postData = json_encode([
            'student_id' => $this->studentId,
            'password' => $password
        ], JSON_UNESCAPED_UNICODE);

        $res = $this->request('POST', $loginUrl, $postData, [
            'Content-Type: application/json',
            'Accept: application/json',
            'Origin: ' . Config::TP_BASE_URL
        ], followLocation: false);

        if ($res['code'] === 400 || $res['code'] === 401 || $res['code'] === 422) {
            $msg = 'بيانات الدخول غير صحيحة. يرجى مراجعة كود الطالب وكلمة المرور.';
            $this->log($msg, 'error');
            throw new \RuntimeException($msg);
        }

        if ($res['code'] === 403) {
            $msg = 'الوصول مرفوض (403). تأكد من حالة الحساب على المنصة.';
            $this->log($msg, 'error');
            throw new \RuntimeException($msg);
        }

        if (!in_array($res['code'], [200, 201, 204, 302], true)) {
            $msg = "فشل تسجيل الدخول (رمز الاستجابة: {$res['code']}).";
            $this->log($msg, 'error');
            throw new \RuntimeException($msg);
        }

        // Auto-select course (Python vs JavaScript)
        $this->selectCourse($targetCourse);

        // Verify session by fetching profile
        $profile = $this->fetchStudentProfile();
        if (!$profile) {
            // Fallback retry
            $fallbackCid = (stripos($targetCourse, 'python') !== false) ? 'python_short_ar' : 'javascript_ar';
            $this->get(Config::TP_BASE_URL . '/?content_id=' . urlencode($fallbackCid));
            $profile = $this->fetchStudentProfile();
        }

        if (!$profile) {
            $msg = 'تعذر تأكيد الجلسة بعد تسجيل الدخول.';
            $this->log($msg, 'error');
            throw new \RuntimeException($msg);
        }

        $this->studentProfile = $profile;
        $this->authenticated = true;
        $activeCourseName = $profile['course_code'] ?? ($targetCourse === 'python_grade2' ? 'Python' : 'JavaScript');
        $this->log("تم تسجيل الدخول وتفعيل مسار ({$activeCourseName}) بنجاح!", 'success');

        return true;
    }

    /**
     * Parse decoded JWT payload from egy_student_id_token cookie.
     */
    public function getIdTokenData(): array
    {
        if (!file_exists($this->cookieFile)) {
            return [];
        }
        $content = file_get_contents($this->cookieFile);
        if (!$content) {
            return [];
        }
        foreach (explode("\n", $content) as $line) {
            $line = trim($line);
            if ($line === '') continue;
            $parts = explode("\t", $line);
            if (count($parts) >= 7 && $parts[5] === 'egy_student_id_token') {
                $jwt = $parts[6];
                $jwtParts = explode('.', $jwt);
                if (count($jwtParts) >= 2) {
                    $payloadB64 = strtr($jwtParts[1], '-_', '+/');
                    $payloadB64 .= str_repeat('=', (4 - strlen($payloadB64) % 4) % 4);
                    $json = base64_decode($payloadB64);
                    if ($json !== false) {
                        $data = json_decode($json, true);
                        if (is_array($data)) {
                            return $data;
                        }
                    }
                }
            }
        }
        return [];
    }

    /**
     * Select course content_id on the platform (e.g. Python vs JavaScript).
     */
    public function selectCourse(string $targetCourse = 'auto'): bool
    {
        $idToken = $this->getIdTokenData();
        $availableCourses = $idToken['available_courses'] ?? [];
        $isPython = (stripos($targetCourse, 'python') !== false);

        $selectedContentId = null;
        if (!empty($availableCourses) && is_array($availableCourses)) {
            foreach ($availableCourses as $c) {
                if (!is_array($c)) continue;
                $cid = (string)($c['content_id'] ?? '');
                $ccode = (string)($c['course_code'] ?? '');
                $text = strtolower($cid . ' ' . $ccode);

                if ($isPython) {
                    if (str_contains($text, 'python')) {
                        if (!str_contains($text, 'trial')) {
                            $selectedContentId = $cid;
                            break;
                        } elseif ($selectedContentId === null) {
                            $selectedContentId = $cid;
                        }
                    }
                } else {
                    if (str_contains($text, 'javascript')) {
                        if (!str_contains($text, 'trial')) {
                            $selectedContentId = $cid;
                            break;
                        } elseif ($selectedContentId === null) {
                            $selectedContentId = $cid;
                        }
                    }
                }
            }
        }

        if (!$selectedContentId) {
            $selectedContentId = $isPython ? 'python_short_ar' : 'javascript_ar';
        }

        // Write the cookie directly into the Netscape cookie file so curl always includes it
        if (file_exists($this->cookieFile)) {
            $cookieContent = file_get_contents($this->cookieFile) ?: '';
            $lines = explode("\n", $cookieContent);
            $newLines = [];
            foreach ($lines as $line) {
                if (!str_contains($line, 'student_selected_content_id')) {
                    $newLines[] = $line;
                }
            }
            $newLines[] = ".qureo.education\tTRUE\t/\tFALSE\t2147483647\tstudent_selected_content_id\t" . $selectedContentId;
            file_put_contents($this->cookieFile, implode("\n", $newLines));
        }

        $courseDisplayName = $isPython ? 'Python (بايثون)' : 'JavaScript (جافاسكريبت)';
        $this->log("🎯 اختيار وتفعيل مسار {$courseDisplayName} [{$selectedContentId}]...", 'info');
        
        // Visit both direct course URL (https://me-tp.qureo.education/course/...) and content_id query URL
        $this->get(Config::TP_BASE_URL . '/course/' . urlencode($selectedContentId));
        $this->get(Config::TP_BASE_URL . '/?content_id=' . urlencode($selectedContentId));
        return true;
    }

    /**
     * Fetch current student profile.
     */
    public function fetchStudentProfile(): ?array
    {
        $url = Config::TP_BASE_URL . '/api/study/students/me';
        $res = $this->get($url);
        if ($res['code'] === 200 && is_array($res['data'])) {
            return $res['data'];
        }
        return null;
    }

    /**
     * Fetch available courses.
     */
    public function fetchCourses(): array
    {
        $url = Config::TP_BASE_URL . '/api/study/courses';
        $res = $this->get($url);
        return is_array($res['data']) ? $res['data'] : [];
    }

    /**
     * Fetch course details by code (e.g., 'javascript_ar' or 'javascript').
     */
    public function fetchCourseDetails(string $courseCode = 'javascript_ar'): ?array
    {
        $url = Config::TP_BASE_URL . '/api/study/courses/' . urlencode($courseCode);
        $res = $this->get($url);
        return is_array($res['data']) ? $res['data'] : null;
    }

    /**
     * Fetch section chapters (e.g. section 5 for basic javascript).
     */
    public function fetchSectionChapters(int|string $sectionId = 5): array
    {
        $url = Config::TP_BASE_URL . '/api/study/sections/' . $sectionId;
        $res = $this->get($url);
        if ($res['code'] === 200 && isset($res['data']['chapters']) && is_array($res['data']['chapters'])) {
            return $res['data']['chapters'];
        }
        return [];
    }

    /**
     * Fetch student chapters progress.
     */
    public function fetchStudentChapters(): array
    {
        $url = Config::TP_BASE_URL . '/api/study/students/chapters';
        $res = $this->get($url);
        if ($res['code'] === 200) {
            $raw = $res['data'];
            if (isset($raw['data']) && is_array($raw['data'])) {
                return $raw['data'];
            }
            return is_array($raw) ? $raw : [];
        }
        return [];
    }

    /**
     * Fetch lectures of a chapter for the student.
     */
    public function fetchChapterLectures(int|string $chapterId): array
    {
        // 1. Fetch from static chapter curriculum endpoint FIRST (always has all lectures)
        $urlFallback = Config::TP_BASE_URL . '/api/study/chapters/' . $chapterId;
        $resFallback = $this->get($urlFallback);
        if ($resFallback['code'] === 200 && isset($resFallback['data']['lectures']) && is_array($resFallback['data']['lectures']) && !empty($resFallback['data']['lectures'])) {
            return $resFallback['data']['lectures'];
        }

        // 2. Try student lectures endpoint
        $url = Config::TP_BASE_URL . '/api/study/students/chapters/' . $chapterId . '/lectures';
        $res = $this->get($url);
        if ($res['code'] === 200) {
            $raw = $res['data'];
            if (isset($raw['data']) && is_array($raw['data']) && !empty($raw['data'])) {
                return $raw['data'];
            }
            if (is_array($raw) && !empty($raw)) {
                return $raw;
            }
        }

        return [];
    }

    /**
     * Fetch student's current saved answers inside a lecture.
     */
    public function fetchStudentLectureAnswers(int|string $lectureId): array
    {
        $url = Config::TP_BASE_URL . '/api/study/students/lectures/' . $lectureId;
        $res = $this->get($url);
        if ($res['code'] === 200 && is_array($res['data'])) {
            $talks = $res['data']['talks'] ?? [];
            $map = [];
            foreach ($talks as $t) {
                $tid = $t['talk_id'] ?? $t['id'] ?? null;
                if ($tid !== null) {
                    $map[(int)$tid] = $t['value'] ?? $t;
                }
            }
            return $map;
        }
        return [];
    }

    /**
     * Fetch lecture content (talks, code editors, questions).
     */
    public function fetchLectureDetails(int|string $lectureId): ?array
    {
        $endpoints = [
            Config::TP_BASE_URL . '/api/study/lectures/' . $lectureId,
            Config::TP_BASE_URL . '/api/study/students/lectures/' . $lectureId
        ];

        foreach ($endpoints as $url) {
            $res = $this->get($url);
            if ($res['code'] === 200 && is_array($res['data'])) {
                $raw = $res['data'];
                return $raw['data'] ?? $raw;
            }
        }

        return null;
    }

    /**
     * Start a lecture for the student.
     */
    public function startLecture(int|string $lectureId): bool
    {
        $url = Config::TP_BASE_URL . '/api/study/students/lectures/' . $lectureId;
        $res = $this->put($url, []);
        return in_array($res['code'], [200, 201, 204], true);
    }

    /**
     * Complete a lecture for the student.
     */
    public function completeLecture(int|string $lectureId): bool
    {
        $url = Config::TP_BASE_URL . '/api/study/students/lectures/' . $lectureId . '/complete';
        $res = $this->put($url, []);
        return in_array($res['code'], [200, 201, 204], true);
    }

    /**
     * Submit an answer to a lecture talk (choice, partial code, full code, summary).
     */
    public function submitLectureTalk(int|string $talkId, array $payload): array
    {
        $url = Config::TP_BASE_URL . '/api/study/students/lecture-talks/' . $talkId;
        return $this->put($url, $payload);
    }

    /**
     * Start chapter test / review.
     */
    public function startChapterTest(int|string $chapterId): bool
    {
        $url = Config::TP_BASE_URL . "/api/study/students/chapters/{$chapterId}/test";
        $res = $this->put($url, []);
        return in_array($res['code'], [200, 201, 204], true);
    }

    /**
     * Fetch chapter test / quiz details.
     */
    public function fetchChapterTest(int|string $chapterId): ?array
    {
        $endpoints = [
            Config::TP_BASE_URL . '/api/study/chapters/' . $chapterId . '/test',
            Config::TP_BASE_URL . '/api/study/students/chapters/' . $chapterId . '/test',
        ];

        foreach ($endpoints as $url) {
            $res = $this->get($url);
            if ($res['code'] === 200 && is_array($res['data'])) {
                $raw = $res['data'];
                return $raw['data'] ?? $raw;
            }
        }
        return null;
    }

    /**
     * Submit test answer (supports both review-questions and test-questions).
     */
    public function submitTestAnswer(int|string $questionId, string $kind, array $payload): array
    {
        $bases = ['review-questions', 'test-questions'];
        foreach ($bases as $base) {
            $url = Config::TP_BASE_URL . "/api/study/students/{$base}/{$questionId}/answer/{$kind}";
            $res = $this->put($url, $payload);
            if (in_array($res['code'], [200, 201, 204], true)) {
                return $res;
            }
        }
        return ['code' => 404, 'error' => 'Not accepted'];
    }

    /**
     * Submit / complete chapter test.
     */
    public function completeChapterTest(int|string $chapterId): bool
    {
        $endpoints = [
            Config::TP_BASE_URL . "/api/study/students/chapters/{$chapterId}/test/complete",
            Config::TP_BASE_URL . "/api/study/students/chapters/{$chapterId}/review/complete",
            Config::TP_BASE_URL . "/api/study/students/chapters/{$chapterId}/test/result",
            Config::TP_BASE_URL . "/api/study/students/chapters/{$chapterId}/review/result"
        ];
        foreach ($endpoints as $url) {
            $res = $this->put($url, []);
            if (in_array($res['code'], [200, 201, 204], true)) {
                return true;
            }
        }
        // Also try GET on result endpoints (some chapters finalize on read)
        foreach ([
            Config::TP_BASE_URL . "/api/study/students/chapters/{$chapterId}/test/result",
            Config::TP_BASE_URL . "/api/study/students/chapters/{$chapterId}/review/result"
        ] as $url) {
            $res = $this->get($url);
            if ($res['code'] === 200) {
                return true;
            }
        }
        return false;
    }

    // Generic HTTP wrappers
    public function get(string $url, array $headers = []): array
    {
        return $this->request('GET', $url, null, $headers);
    }

    public function post(string $url, array|string|null $data = null, array $headers = []): array
    {
        return $this->request('POST', $url, $data, $headers);
    }

    public function put(string $url, array|string|null $data = null, array $headers = []): array
    {
        return $this->request('PUT', $url, $data, $headers);
    }

    /**
     * Core cURL execution wrapper.
     */
    private function request(
        string $method,
        string $url,
        array|string|null $data = null,
        array $headers = [],
        bool $followLocation = true
    ): array {
        $ch = curl_init($url);

        $defaultHeaders = [
            'Accept: application/json',
            'Origin: ' . Config::TP_BASE_URL,
            'Referer: ' . Config::TP_BASE_URL . '/',
            'User-Agent: ' . Config::USER_AGENT
        ];

        if ($method === 'POST' || $method === 'PUT') {
            $defaultHeaders[] = 'Content-Type: application/json';
        }

        $allHeaders = array_merge($defaultHeaders, $headers);

        $curlOpts = [
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_FOLLOWLOCATION => $followLocation,
            CURLOPT_MAXREDIRS => 5,
            CURLOPT_TIMEOUT => 30,
            CURLOPT_COOKIEFILE => $this->cookieFile,
            CURLOPT_COOKIEJAR => $this->cookieFile,
            CURLOPT_HTTPHEADER => $allHeaders,
            CURLOPT_CUSTOMREQUEST => $method
        ];

        if ($data !== null) {
            $body = is_array($data) ? json_encode($data, JSON_UNESCAPED_UNICODE) : $data;
            $curlOpts[CURLOPT_POSTFIELDS] = $body;
        }

        curl_setopt_array($ch, $curlOpts);

        $response = curl_exec($ch);
        $httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
        $error = curl_error($ch);

        // Auto flush cookiejar so new session cookies persist
        if ($this->cookieFile !== '') {
            @curl_setopt($ch, CURLOPT_COOKIELIST, 'FLUSH');
        }

        $decoded = null;
        if (is_string($response) && $response !== '') {
            $decoded = json_decode($response, true);
        }

        return [
            'code' => $httpCode,
            'raw' => $response,
            'data' => $decoded,
            'error' => $error
        ];
    }

    private function log(string $msg, string $level = 'info'): void
    {
        if ($this->logger !== null) {
            $this->logger->log($msg, $level);
        }
    }
}
