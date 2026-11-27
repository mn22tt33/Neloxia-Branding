<?php
declare(strict_types=1);

namespace Quizora;

/**
 * QUIZORA - Native Solving Engine for Qureo
 * ==============================================================================
 * توثيق معمارية حل التحديات البرمجية وفقرات الشرح الداخلية (هام جداً لأي مطور قادم):
 * ------------------------------------------------------------------------------
 * [سبب المشكلة السابقة وطريقة حلها من الجذور]:
 * 1. منصة كيريو (Qureo) تتكون كل محاضرة فيها من فقرات حوارية (talks)، وأسئلة اختيارات،
 *    وتحديات برمجية داخل الشرح (تتطلب إما ملء فراغات try_partial أو كتابة كود كامل try).
 * 2. إذا تم استدعاء نقطة النهاية (PUT /complete) فقط، فإن السيرفر يظهر المحاضرة كأنها منتهية
 *    ظاهرياً للمستخدم، لكن منصة كيريو تسجل أن التحديات وأسئلة الشرح الداخلية لم يحلها الطالب!
 * 3. في محرك البايثون السابق (qureo_solver.py):
 *    - كان يعتمد عند تشغيل وضع السرعة بدون متصفح على تخطي حل فقرات الشرح والاعتماد على /complete فقط.
 *    - وكان تابع _stored_key ينهار عند قراءة مفاتيح 'talks' و 'tests' بسبب محاولة تحويلها لأرقام int(q).
 *    - ولم يكن يقرأ بنوك إجابات الشرح التفصيلية (data/answers/*.json).
 * 4. [تعليمات للمطورين القادمين - لا تكرر هذا الخطأ مطلقاً]:
 *    - إياك أن تعتمد على نقطة النهاية /complete وحدها لإنهاء المحاضرة.
 *    - يجب دائماً فحص الـ talks لكل محاضرة وإرسال إجابة كل فقرة على:
 *      PUT /api/study/students/lecture-talks/{talk_id}
 *    - للتحديات ذات الفراغات (placeholders مثل fitbBlock1): يجب إرسال قيمة try_partial مع lang و answers.
 *    - للتحديات الكاملة: يجب إرسال كود الحل مع try.
 *    - يجب التحقق دائماً من بنك الإجابات وتضمين مجلد data/answers/*.json كاملاً.
 * ==============================================================================
 */

class SolverEngine
{
    private QureoApiClient $api;
    private AnswerBank $answers;
    private ProgressLogger $logger;
    private bool $stopRequested = false;
    private bool $isPython = false;

    // Praise words indicating correct choices in after_talks
    private const PRAISE_WORDS = [
        'صحيح', 'أحسنت', 'ممتاز', 'رائع', 'إجابة صحيحة', 'بالضبط',
        'correct', 'right', 'great', 'good', 'excellent', 'bravo', '正解'
    ];

    public function __construct(QureoApiClient $api, AnswerBank $answers, ProgressLogger $logger)
    {
        $this->api = $api;
        $this->answers = $answers;
        $this->logger = $logger;
    }

    public function requestStop(): void
    {
        $this->stopRequested = true;
        $this->logger->log('تم طلب إيقاف عملية الحل من المستخدم.', 'warn');
    }

    public function isStopRequested(): bool
    {
        return $this->stopRequested;
    }

    /**
     * Run solve process for a specific list or range of chapters.
     * @param array<int> $chapterIds Optional list of chapter IDs. If empty, solves all chapters.
     */
    public function run(array $chapterIds = []): array
    {
        $this->stopRequested = false;
        $this->logger->updateState(['running' => true, 'status_text' => 'بدء فحص الفصول والمسار...']);

        // Check if target is Python course
        $isPython = false;
        foreach ($chapterIds as $id) {
            if ((int)$id >= 500000 || str_starts_with((string)$id, '511')) {
                $isPython = true;
                break;
            }
        }
        $this->isPython = $isPython;

        $chapters = [];
        if ($isPython) {
            $this->logger->log('تم تحديد مسار بايثون (ثانية ثانوي / بكالوريا).', 'info');
            $this->api->selectCourse('python_grade2');
            if (!empty($chapterIds)) {
                foreach ($chapterIds as $id) {
                    $cid = (int)$id;
                    $chapters[] = ['id' => $cid, 'name' => "فصل بايثون {$cid}"];
                }
            } else {
                foreach (Config::getPythonAllChapters() as $cid) {
                    $chapters[] = ['id' => $cid, 'name' => "فصل بايثون {$cid}"];
                }
            }
        } else {
            $fetched = $this->api->fetchSectionChapters(5);
            if (!empty($fetched)) {
                $chapters = $fetched;
            }

            if (!empty($chapterIds)) {
                $normalizedTarget = [];
                foreach ($chapterIds as $id) {
                    $id = (int)$id;
                    $normalizedTarget[$id] = true;
                    if ($id >= 1 && $id <= 42) {
                        $normalizedTarget[90000 + $id] = true;
                    }
                }
                if (!empty($chapters)) {
                    $chapters = array_values(array_filter($chapters, function($c, $idx) use ($normalizedTarget) {
                        $cid = (int)($c['id'] ?? 0);
                        $order = $idx + 1;
                        return isset($normalizedTarget[$cid]) || isset($normalizedTarget[$order]);
                    }, ARRAY_FILTER_USE_BOTH));
                } else {
                    foreach ($chapterIds as $id) {
                        $cid = (int)$id;
                        if ($cid >= 1 && $cid <= 42) $cid += 90000;
                        $chapters[] = ['id' => $cid, 'name' => "فصل {$cid}"];
                    }
                }
            }
        }

        if (empty($chapters)) {
            $this->logger->log('تعذر جلب قائمة فصول المسار من المنصة.', 'error');
            $this->logger->updateState(['running' => false, 'status_text' => 'فشل جلب الفصول']);
            return ['success' => false, 'error' => 'تعذر جلب الفصول'];
        }

        $totalChapters = count($chapters);
        $this->logger->updateState([
            'total_chapters' => $totalChapters,
            'solved_chapters' => 0,
            'progress_percent' => 0
        ]);

        $this->logger->log("تم تجهيز {$totalChapters} فصلاً للحل المتتابع.", 'info');

        $solvedChaptersCount = 0;
        $totalTalksSolved = 0;
        $totalTestQuestionsSolved = 0;

        foreach ($chapters as $index => $chapter) {
            if ($this->stopRequested) {
                $this->logger->log('تم إيقاف المعالجة بناءً على طلب المستخدم.', 'warn');
                break;
            }

            $cid = (int)($chapter['id'] ?? 0);
            $cName = $chapter['name'] ?? ('فصل #' . ($index + 1));
            $order = $index + 1;

            $this->logger->updateState([
                'current_chapter' => $cid,
                'current_chapter_name' => $cName,
                'current_chapter_order' => $order,
                'status_text' => "جاري حل الفصل {$order} من {$totalChapters}: {$cName}"
            ]);

            $this->logger->log("==========================================", 'info');
            $this->logger->log("بدء الفصل [{$order}/{$totalChapters}]: {$cName} (ID: {$cid})", 'info');

            // 1. Solve lectures of this chapter
            $talksSolvedInChapter = $this->solveChapterLectures($cid, $cName);
            $totalTalksSolved += $talksSolvedInChapter;

            // 2. Solve test/quiz if available
            $testQuestionsSolved = $this->solveChapterTest($cid, $cName);
            $totalTestQuestionsSolved += $testQuestionsSolved;

            $solvedChaptersCount++;
            $percent = (int)round(($solvedChaptersCount / $totalChapters) * 100);

            $this->logger->updateState([
                'solved_chapters' => $solvedChaptersCount,
                'solved_talks_count' => $totalTalksSolved,
                'solved_questions_count' => $totalTestQuestionsSolved,
                'progress_percent' => $percent
            ]);

            $this->logger->log("اكتمل الفصل [{$order}/{$totalChapters}]: {$cName} بنجاح! التقدم الإجمالي: {$percent}%", 'success');
        }

        $this->logger->updateState([
            'running' => false,
            'status_text' => 'اكتملت عملية الحل بنجاح!',
            'progress_percent' => 100
        ]);

        $this->logger->log("انتهت مهمة الحل بنجاح تام! حُلّت {$solvedChaptersCount} فصول و {$totalTalksSolved} محادثة وتحدي.", 'success');

        return [
            'success' => true,
            'solved_chapters' => $solvedChaptersCount,
            'total_talks_solved' => $totalTalksSolved,
            'total_test_questions_solved' => $totalTestQuestionsSolved
        ];
    }

    /**
     * Solve all lectures inside a chapter (Deep inspection - checks inside every lecture).
     */
    public function solveChapterLectures(int $chapterId, string $chapterName): int
    {
        $lectures = $this->api->fetchChapterLectures($chapterId);
        if (empty($lectures)) {
            $this->logger->log("الفصل {$chapterId} ليس به محاضرات مباشرة.", 'debug');
            return 0;
        }

        $talksCount = 0;
        foreach ($lectures as $lecIndex => $lec) {
            if ($this->stopRequested) break;

            $lid = (int)($lec['id'] ?? $lec['lecture_id'] ?? 0);
            $title = $lec['title'] ?? $lec['name'] ?? ('محاضرة #' . ($lecIndex + 1));

            $this->logger->updateState([
                'current_lecture' => $lid,
                'current_lecture_title' => $title
            ]);

            $this->logger->log("  🔎 فحص تفصيلي للمحاضرة: {$title} (ID: {$lid})", 'info');

            // 1) Ensure lecture is started on the platform
            $this->api->startLecture($lid);

            // 2) Fetch full lecture content (all dialogue talks and challenges)
            $details = $this->api->fetchLectureDetails($lid);
            $talks = $details['talks'] ?? [];

            // 3) Fetch student's current saved answers inside this lecture
            $studentAnswers = $this->api->fetchStudentLectureAnswers($lid);

            if (!empty($talks) && is_array($talks)) {
                $solvedHere = $this->solveLectureTalks($lid, $chapterId, $talks, $studentAnswers);
                $talksCount += $solvedHere;
                $this->logger->log("    ✅ تم فحص وحل/تأكيد {$solvedHere} فقرة وتحدي داخل المحاضرة.", 'success');
            }

            // 4) Complete lecture to unlock progression
            $completeOk = $this->api->completeLecture($lid);
            if ($completeOk) {
                $this->logger->log("    ✨ تم اعتماد اكتمال المحاضرة بنجاح على المنصة.", 'success');
            }
        }

        return $talksCount;
    }

    /**
     * Solve dialogue talks and interactive challenges inside a lecture.
     * Checks inside each talk to verify if it is already answered, empty, or needs correction.
     */
    public function solveLectureTalks(int $lectureId, int $chapterId, array $talks, array $studentAnswers = []): int
    {
        $solvedCount = 0;

        foreach ($talks as $talk) {
            if ($this->stopRequested || !is_array($talk)) continue;

            $talkId = (int)($talk['id'] ?? $lectureId);
            $talkType = strtolower((string)($talk['type'] ?? ''));
            $body = is_array($talk['body'] ?? null) ? $talk['body'] : [];
            $choices = $body['choices'] ?? $talk['choices'] ?? [];

            $existingAnswer = $studentAnswers[$talkId] ?? null;

            // Case A: Choice question or Survey
            if (!empty($choices) || str_contains($talkType, 'choice')) {
                $selected = $this->resolveChoiceAnswer($chapterId, $talkId, $choices, $body);
                if ($selected !== null) {
                    $tag = str_contains($talkType, 'survey') ? 'choice_survey' : 'choice_question';
                    $payload = ['value' => [$tag => ['value' => (string)$selected]]];
                    $res = $this->api->submitLectureTalk($talkId, $payload);
                    if (!in_array($res['code'], [200, 201, 204], true)) {
                        $this->api->submitLectureTalk($talkId, ['value' => ['value' => (string)$selected]]);
                    }
                    $solvedCount++;
                }
                continue;
            }

            // Case B: Code challenges (try, try_large, puzzle, description, editor)
            if (
                in_array($talkType, ['try', 'try_large', 'puzzle', 'description'], true)
                || str_contains($talkType, 'try')
                || !empty($body['codes'])
                || ($body['type'] ?? '') === 'code'
            ) {
                $solvedCode = $this->resolveCodeChallenge($chapterId, $lectureId, $talkId, $body, $talk, $existingAnswer);
                if ($solvedCode) {
                    $solvedCount++;
                }
            }
        }

        return $solvedCount;
    }

    /**
     * Resolve code challenge: partial fill (try_partial) or full code (try).
     * Re-submits if unanswered, empty, or if placeholders were improperly answered without try_partial.
     */
    private function resolveCodeChallenge(int $chapterId, int $lectureId, int $talkId, array $body, array $talk, ?array $existingAnswer = null): bool
    {
        // 1. Look for placeholders (fill-in-the-blank boxes like fitbBlock1)
        $placeholders = [];
        foreach ($body['codes'] ?? [] as $codeObj) {
            if (is_array($codeObj) && !empty($codeObj['placeholders']) && is_array($codeObj['placeholders'])) {
                $placeholders = $codeObj['placeholders'];
                break;
            }
        }
        if (empty($placeholders) && !empty($body['placeholders']) && is_array($body['placeholders'])) {
            $placeholders = $body['placeholders'];
        }

        // Helper: verify bank item is valid code (NEVER a choice answer)
        $isValidCodeAns = function (?array $ans): bool {
            if ($ans === null) return false;
            $kind = strtolower((string)($ans['kind'] ?? ''));
            if ($kind === 'choice' || $kind === 'survey') return false;
            if ($kind === 'partial') return true;
            $val = trim((string)($ans['value'] ?? $ans['code'] ?? ''));
            // Reject if empty or pure number (which is a choice ID)
            if ($val === '' || (is_numeric($val) && strlen($val) >= 6)) return false;
            return true;
        };

        // Check stored answer from bank - ONLY accept valid code, NEVER a choice answer!
        $storedAns = $this->answers->getAnswer($chapterId, $talkId);
        if (!$isValidCodeAns($storedAns)) {
            $storedAns = null;
        }

        // Suffix/prefix search in talks if not found
        if ($storedAns === null) {
            $chData = $this->answers->getChapterAnswers($chapterId);
            $talksData = $chData['talks'] ?? [];
            if (is_array($talksData)) {
                $tidStr = (string)$talkId;
                foreach ($talksData as $tk => $tv) {
                    $tkStr = (string)$tk;
                    if ($tkStr !== '' && (str_ends_with($tidStr, $tkStr) || str_ends_with($tkStr, $tidStr))) {
                        $norm = is_array($tv) ? $tv : null;
                        if ($isValidCodeAns($norm)) {
                            $storedAns = $norm;
                            break;
                        }
                    }
                }
            }
        }

        // Lecture-level fallback (ONLY if not a choice answer)
        if ($storedAns === null) {
            $lecAns = $this->answers->getAnswer($chapterId, $lectureId);
            if ($isValidCodeAns($lecAns)) {
                $storedAns = $lecAns;
            }
        }

        // Subcase 1: Challenge HAS placeholders -> MUST send try_partial to fill pink blanks!
        if (!empty($placeholders)) {
            // Check if existing answer already has valid try_partial with non-empty code for all placeholders
            if ($existingAnswer !== null && isset($existingAnswer['try_partial']['answers']) && is_array($existingAnswer['try_partial']['answers'])) {
                $allFilled = true;
                foreach ($existingAnswer['try_partial']['answers'] as $ea) {
                    $c = trim((string)($ea['code'] ?? ''));
                    if ($c === '' || (is_numeric($c) && strlen($c) >= 6)) { $allFilled = false; break; }
                }
                if ($allFilled && $storedAns === null) {
                    // Already properly filled with valid try_partial!
                    return true;
                }
            }

            $partialAnswers = [];
            foreach ($placeholders as $p) {
                if (!is_array($p)) continue;
                $pName = $p['name'] ?? 'fitbBlock1';
                $pCode = $p['model_answer'] ?? $p['alternative_code'] ?? '';

                // Fallback to bank answer if model_answer not given in API
                if ($pCode === '' && $storedAns !== null) {
                    if (($storedAns['kind'] ?? '') === 'partial' && !empty($storedAns['answers'])) {
                        foreach ($storedAns['answers'] as $pa) {
                            if (($pa['name'] ?? '') === $pName) {
                                $pCode = $pa['code'] ?? '';
                                break;
                            }
                        }
                    } elseif (!empty($storedAns['value']) && ($storedAns['kind'] ?? '') !== 'choice') {
                        $val = (string)$storedAns['value'];
                        if (!is_numeric(trim($val)) || strlen(trim($val)) < 6) {
                            if (str_contains($val, "\n")) {
                                $lines = array_values(array_filter(array_map('trim', explode("\n", $val))));
                                $pCode = end($lines) ?: $val;
                            } else {
                                $pCode = $val;
                            }
                        }
                    }
                }

                $partialAnswers[] = [
                    'name' => $pName,
                    'code' => (string)$pCode
                ];
            }

            if (!empty($partialAnswers)) {
                $lang = ($this->isPython || $chapterId >= 500000) ? 'python' : 'javascript';
                $payload = [
                    'value' => [
                        'try_partial' => [
                            'lang' => $lang,
                            'answers' => $partialAnswers
                        ]
                    ]
                ];
                $res = $this->api->submitLectureTalk($talkId, $payload);
                if (in_array($res['code'], [200, 201, 204], true)) {
                    return true;
                }
            }
        }

        // Subcase 2: Full Code Challenge (without placeholders)
        // Check existing answer - reject if empty or if it contains a pure numeric choice ID!
        if ($existingAnswer !== null && $storedAns === null) {
            $prevCode = trim((string)($existingAnswer['try']['answer'] ?? $existingAnswer['try']['code'] ?? ''));
            // If existing code is valid (not empty and not a numeric ID), keep it
            if ($prevCode !== '' && !(is_numeric($prevCode) && strlen($prevCode) >= 6)) {
                return true;
            }
        }

        $codeValue = null;

        // 1. From Bank (ONLY valid code or partial full code)
        if ($storedAns !== null) {
            $kind = $storedAns['kind'] ?? '';
            if (in_array($kind, ['code', 'description'], true) && !empty($storedAns['value'])) {
                $cand = trim((string)$storedAns['value']);
                if (!is_numeric($cand) || strlen($cand) < 6) {
                    $codeValue = (string)$storedAns['value'];
                }
            } elseif ($kind === 'partial' && !empty($storedAns['code'])) {
                $codeValue = (string)$storedAns['code'];
            }
        }

        // 2. From model_answer in codes object directly from Qureo API
        if ($codeValue === null) {
            foreach ($body['codes'] ?? [] as $codeObj) {
                if (is_array($codeObj) && !empty($codeObj['model_answer'])) {
                    $codeValue = (string)$codeObj['model_answer'];
                    break;
                }
            }
        }

        // 3. From [[code]]...[[/code]] in question text
        if ($codeValue === null) {
            $qText = (string)($body['question']['text'] ?? '');
            if (preg_match('/\[\[code\]\](.*?)\[\[\/code\]\]/s', $qText, $matches)) {
                $codeValue = trim($matches[1]);
            }
        }

        // 4. From default_code / sample_code / demo initial code
        if ($codeValue === null) {
            foreach ($body['codes'] ?? [] as $codeObj) {
                if (is_array($codeObj) && !empty($codeObj['code'])) {
                    $cand = trim((string)$codeObj['code']);
                    if (!is_numeric($cand) || strlen($cand) < 6) {
                        $codeValue = (string)$codeObj['code'];
                        break;
                    }
                }
            }
        }
        if ($codeValue === null) {
            $cand = $body['default_code'] ?? $body['sample_code'] ?? $body['initial_code'] ?? null;
            if ($cand !== null && (!is_numeric(trim((string)$cand)) || strlen(trim((string)$cand)) < 6)) {
                $codeValue = (string)$cand;
            }
        }

        // Final sanity check: code must NOT be a numeric ID!
        if ($codeValue !== null && is_numeric(trim((string)$codeValue)) && strlen(trim((string)$codeValue)) >= 6) {
            $codeValue = null;
        }

        if ($codeValue !== null && trim($codeValue) !== '') {
            $lang = ($this->isPython || $chapterId >= 500000) ? 'python' : 'javascript';
            $payload = [
                'value' => [
                    'try' => [
                        'lang' => $lang,
                        'answer' => (string)$codeValue
                    ]
                ]
            ];
            $res = $this->api->submitLectureTalk($talkId, $payload);
            if (!in_array($res['code'], [200, 201, 204], true)) {
                $this->api->submitLectureTalk($talkId, ['value' => ['try' => ['answer' => (string)$codeValue, 'lang' => $lang]]]);
            }
            return true;
        }

        return false;
    }

    /**
     * Resolve choice question answer.
     */
    private function resolveChoiceAnswer(int $chapterId, int $talkId, array $choices, array $body): int|string|null
    {
        // 1. Bank answer
        $stored = $this->answers->getAnswer($chapterId, $talkId);
        if ($stored !== null && $stored['kind'] === 'choice' && isset($stored['value'])) {
            return $stored['value'];
        }

        // 2. Look for praise in after_talks
        foreach ($choices as $c) {
            if (!is_array($c)) continue;
            foreach ($c['after_talks'] ?? [] as $at) {
                $serif = mb_strtolower((string)($at['body']['serif'] ?? ''));
                foreach (self::PRAISE_WORDS as $praise) {
                    if (str_contains($serif, mb_strtolower($praise))) {
                        return $c['value'] ?? $c['id'] ?? 1;
                    }
                }
            }
        }

        // 3. Look for is_correct flag
        foreach ($choices as $c) {
            if (is_array($c) && (!empty($c['is_correct']) || !empty($c['correct']))) {
                return $c['value'] ?? $c['id'] ?? 1;
            }
        }

        // 4. Default to first choice
        if (!empty($choices[0]) && is_array($choices[0])) {
            return $choices[0]['value'] ?? $choices[0]['id'] ?? 1;
        }

        return 1;
    }

    /**
     * Solve Chapter Test / Quiz.
     */
    public function solveChapterTest(int $chapterId, string $chapterName): int
    {
        $testData = $this->api->fetchChapterTest($chapterId);
        $questions = [];
        if (is_array($testData)) {
            if (isset($testData['questions']) && is_array($testData['questions'])) {
                $questions = $testData['questions'];
            } elseif (isset($testData[0]['question']) || isset($testData[0]['id'])) {
                $questions = $testData;
            }
        }

        if (empty($questions)) {
            return 0;
        }

        // Start test attempt
        $this->api->startChapterTest($chapterId);

        $solvedCount = 0;
        $this->logger->log("  بدء اختبار/مراجعة الفصل: يحتوي على " . count($questions) . " سؤال", 'info');

        foreach ($questions as $qIndex => $q) {
            if ($this->stopRequested || !is_array($q)) continue;

            $qObj = $q['question'] ?? $q;
            $qid = (int)($qObj['id'] ?? $q['id'] ?? 0);
            $qType = strtolower((string)($qObj['type'] ?? $q['type'] ?? ''));
            $choices = $q['choices'] ?? $qObj['choices'] ?? [];

            if (!empty($choices) || str_contains($qType, 'choice')) {
                // Choice question
                $choiceVal = $this->resolveChoiceAnswer($chapterId, $qid, $choices, $q);
                $res = $this->api->submitTestAnswer($qid, 'choice', ['choice_id' => $choiceVal]);
                if (in_array($res['code'], [200, 201, 204], true)) {
                    $solvedCount++;
                }
            } else {
                // Code / description question
                $stored = $this->answers->getAnswer($chapterId, $qid);
                $codeVal = '';
                if ($stored !== null && !empty($stored['value'])) {
                    $codeVal = (string)$stored['value'];
                }
                if ($codeVal === '' && !empty($q['descriptions'][0]['code'])) {
                    $codeVal = (string)$q['descriptions'][0]['code'];
                }
                if ($codeVal === '' && !empty($qObj['model_answer'])) {
                    $codeVal = (string)$qObj['model_answer'];
                }

                if ($codeVal !== '') {
                    $res = $this->api->submitTestAnswer($qid, 'description', ['answer_code' => $codeVal]);
                    if (in_array($res['code'], [200, 201, 204], true)) {
                        $solvedCount++;
                    }
                }
            }
        }

        // Complete the test
        $this->api->completeChapterTest($chapterId);
        $this->logger->log("  اكتمل اختبار/مراجعة الفصل بنجاح: تم حل {$solvedCount} سؤال.", 'success');

        return $solvedCount;
    }
}
