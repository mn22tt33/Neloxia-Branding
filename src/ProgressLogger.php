<?php
declare(strict_types=1);

namespace Quizora;

class ProgressLogger
{
    private string $logFile;
    private array $listeners = [];
    private bool $cliEcho = false;
    private array $state = [
        'running' => false,
        'student_id' => '',
        'course' => '',
        'total_chapters' => 0,
        'current_chapter' => null,
        'current_chapter_name' => '',
        'current_chapter_order' => 0,
        'solved_chapters' => 0,
        'current_lecture' => null,
        'current_lecture_title' => '',
        'progress_percent' => 0,
        'status_text' => 'جاهز للبدء',
        'solved_talks_count' => 0,
        'solved_questions_count' => 0,
        'errors' => []
    ];

    public function __construct(string $identifier = 'latest', bool $cliEcho = false)
    {
        $this->logFile = Config::getLogPath($identifier);
        $this->cliEcho = $cliEcho;
        $this->loadState();
    }

    public function setCliEcho(bool $enable): void
    {
        $this->cliEcho = $enable;
    }

    public function addListener(callable $callback): void
    {
        $this->listeners[] = $callback;
    }

    public function log(string $message, string $level = 'info', array $context = []): void
    {
        $entry = [
            'timestamp' => date('Y-m-d H:i:s'),
            'time_short' => date('H:i:s'),
            'level' => $level,
            'message' => $message,
            'context' => $context
        ];

        // Append to file
        $dir = dirname($this->logFile);
        if (!is_dir($dir)) {
            @mkdir($dir, 0777, true);
        }
        @file_put_contents($this->logFile, json_encode($entry, JSON_UNESCAPED_UNICODE) . "\n", FILE_APPEND);

        // CLI output
        if ($this->cliEcho) {
            $prefix = match ($level) {
                'success' => "\033[32m[✓]\033[0m ",
                'warn', 'warning' => "\033[33m[!]\033[0m ",
                'error' => "\033[31m[✗]\033[0m ",
                'debug' => "\033[36m[D]\033[0m ",
                default => "\033[34m[i]\033[0m "
            };
            echo date('H:i:s') . " " . $prefix . $message . PHP_EOL;
        }

        // Notify listeners
        foreach ($this->listeners as $listener) {
            try {
                $listener($entry, $this->state);
            } catch (\Throwable) {}
        }
    }

    public function updateState(array $patch): void
    {
        $this->state = array_merge($this->state, $patch);
        $this->saveState();
    }

    public function getState(): array
    {
        return $this->state;
    }

    public function getRecentLogs(int $limit = 50): array
    {
        if (!file_exists($this->logFile)) {
            return [];
        }
        $lines = file($this->logFile, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) ?: [];
        $slice = array_slice($lines, -$limit);
        $logs = [];
        foreach ($slice as $line) {
            $dec = json_decode($line, true);
            if ($dec) {
                $logs[] = $dec;
            }
        }
        return $logs;
    }

    public function clear(): void
    {
        if (file_exists($this->logFile)) {
            @unlink($this->logFile);
        }
        $stateFile = $this->getStateFile();
        if (file_exists($stateFile)) {
            @unlink($stateFile);
        }
    }

    private function getStateFile(): string
    {
        return dirname($this->logFile) . DIRECTORY_SEPARATOR . 'state_' . basename($this->logFile, '.jsonl') . '.json';
    }

    private function saveState(): void
    {
        $stateFile = $this->getStateFile();
        @file_put_contents($stateFile, json_encode($this->state, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT));
    }

    private function loadState(): void
    {
        $stateFile = $this->getStateFile();
        if (file_exists($stateFile)) {
            $data = json_decode((string)file_get_contents($stateFile), true);
            if (is_array($data)) {
                $this->state = array_merge($this->state, $data);
            }
        }
    }
}
