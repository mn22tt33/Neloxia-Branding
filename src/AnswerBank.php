<?php
declare(strict_types=1);

namespace Quizora;

class AnswerBank
{
    private string $filePath;
    private array $data = [];

    public function __construct(string $course = 'javascript_grade1')
    {
        $this->filePath = Config::getAnswersPath($course);
        $this->load();
    }

    public function load(): void
    {
        if (file_exists($this->filePath)) {
            $raw = file_get_contents($this->filePath);
            $decoded = json_decode((string)$raw, true);
            if (is_array($decoded)) {
                $this->data = $decoded;
            }
        } else {
            $this->data = [];
        }
    }

    public function save(): bool
    {
        $dir = dirname($this->filePath);
        if (!is_dir($dir)) {
            @mkdir($dir, 0777, true);
        }
        return file_put_contents(
            $this->filePath,
            json_encode($this->data, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES)
        ) !== false;
    }

    /**
     * Get answer for a specific question or talk ID.
     * Searches in the given chapter first, then globally across chapters.
     */
    public function getAnswer(int|string $chapterId, int|string $questionId): ?array
    {
        $cid = (string)$chapterId;
        $qid = (string)$questionId;

        // Check specific chapter (direct, or inside talks/tests)
        if (isset($this->data[$cid][$qid])) {
            return $this->normalizeAnswer($this->data[$cid][$qid]);
        }
        if (isset($this->data[$cid]['talks'][$qid])) {
            return $this->normalizeAnswer($this->data[$cid]['talks'][$qid]);
        }
        if (isset($this->data[$cid]['tests'][$qid])) {
            return $this->normalizeAnswer($this->data[$cid]['tests'][$qid]);
        }

        // Suffix matching (e.g. last 5 digits or partial ID)
        if (strlen($qid) >= 5) {
            $suffix = substr($qid, -5);
            if (isset($this->data[$cid][$suffix])) {
                return $this->normalizeAnswer($this->data[$cid][$suffix]);
            }
            if (isset($this->data[$cid]['talks'][$suffix])) {
                return $this->normalizeAnswer($this->data[$cid]['talks'][$suffix]);
            }
        }

        if (isset($this->data[$cid]['talks']) && is_array($this->data[$cid]['talks'])) {
            foreach ($this->data[$cid]['talks'] as $tk => $tv) {
                $tkStr = (string)$tk;
                if ($tkStr !== '' && (str_ends_with($tkStr, $qid) || str_ends_with($qid, $tkStr))) {
                    return $this->normalizeAnswer($tv);
                }
            }
        }

        // Search in all chapters as fallback
        foreach ($this->data as $chapter => $questions) {
            if ($chapter === '_meta') continue;
            if (!is_array($questions)) continue;
            if (isset($questions[$qid])) {
                return $this->normalizeAnswer($questions[$qid]);
            }
            if (isset($questions['talks'][$qid])) {
                return $this->normalizeAnswer($questions['talks'][$qid]);
            }
            if (isset($questions['tests'][$qid])) {
                return $this->normalizeAnswer($questions['tests'][$qid]);
            }
        }

        return null;
    }

    /**
     * Add or update an answer for a chapter.
     */
    public function setAnswer(int|string $chapterId, int|string $questionId, array|string|int $answer): void
    {
        $cid = (string)$chapterId;
        $qid = (string)$questionId;

        if (!isset($this->data[$cid]) || !is_array($this->data[$cid])) {
            $this->data[$cid] = [];
        }

        $this->data[$cid][$qid] = $this->normalizeAnswer($answer);
    }

    /**
     * Set answers for an entire chapter in batch.
     */
    public function setChapterAnswers(int|string $chapterId, array $answers): void
    {
        $cid = (string)$chapterId;
        if (!isset($this->data[$cid]) || !is_array($this->data[$cid])) {
            $this->data[$cid] = [];
        }
        foreach ($answers as $qid => $ans) {
            $this->data[$cid][(string)$qid] = $this->normalizeAnswer($ans);
        }
    }

    /**
     * Get all answers for a chapter.
     */
    public function getChapterAnswers(int|string $chapterId): array
    {
        $cid = (string)$chapterId;
        return $this->data[$cid] ?? [];
    }

    /**
     * Get statistics on loaded answers.
     */
    public function getStats(): array
    {
        $totalChapters = 0;
        $totalAnswers = 0;
        $perChapter = [];
        foreach ($this->data as $cid => $qs) {
            if ($cid === '_meta') continue;
            $count = is_array($qs) ? count($qs) : 0;
            $totalChapters++;
            $totalAnswers += $count;
            $perChapter[$cid] = $count;
        }
        return [
            'total_chapters' => $totalChapters,
            'total_answers' => $totalAnswers,
            'per_chapter' => $perChapter
        ];
    }

    /**
     * Export all data.
     */
    public function all(): array
    {
        return $this->data;
    }

    /**
     * Normalize answer structure into a standard array format:
     * - ['kind' => 'choice', 'value' => 1]
     * - ['kind' => 'code', 'value' => 'console.log("hello");']
     * - ['kind' => 'partial', 'answers' => [['name' => 'fitbBlock1', 'code' => '...']]]
     */
    private function normalizeAnswer(mixed $raw): array
    {
        if (is_array($raw)) {
            // Already standard format with kind
            if (isset($raw['kind'])) {
                return $raw;
            }
            if (isset($raw['choice_id'])) {
                return ['kind' => 'choice', 'value' => $raw['choice_id']];
            }
            if (isset($raw['code'])) {
                return ['kind' => 'code', 'value' => $raw['code']];
            }
            if (isset($raw['answer'])) {
                return ['kind' => 'code', 'value' => $raw['answer']];
            }
            if (isset($raw['answer_code'])) {
                return ['kind' => 'code', 'value' => $raw['answer_code']];
            }
            if (isset($raw['model_answer'])) {
                return ['kind' => 'code', 'value' => $raw['model_answer']];
            }
            // Array format ['choice', 1] or ['code', '...'] or ['description', '...']
            if (isset($raw[0], $raw[1]) && is_string($raw[0])) {
                $kind = match (strtolower($raw[0])) {
                    'choice', 'survey' => 'choice',
                    'partial', 'try_partial' => 'partial',
                    default => 'code'
                };
                if ($kind === 'partial' && is_array($raw[1])) {
                    return ['kind' => 'partial', 'answers' => $raw[1]];
                }
                return ['kind' => $kind, 'value' => $raw[1]];
            }
            // Array of partial answers [{'name' => '...', 'code' => '...'}]
            if (isset($raw[0]['name']) || isset($raw['answers'])) {
                return ['kind' => 'partial', 'answers' => $raw['answers'] ?? $raw];
            }
        }

        // Scalar string or number
        if (is_numeric($raw)) {
            return ['kind' => 'choice', 'value' => (int)$raw];
        }

        return ['kind' => 'code', 'value' => (string)$raw];
    }
}
