<?php
declare(strict_types=1);

namespace Quizora;

class Config
{
    public const APP_NAME = 'QUIZORA PHP';
    public const APP_VERSION = '4.3.1';

    public const TP_BASE_URL = 'https://me-tp.qureo.education';
    public const PORTAL_BASE_URL = 'https://me-portal.qureo.education';
    public const LOGIN_ENDPOINT = '/oauth2/password-login';

    public const DEFAULT_PORT = 8080;
    public const USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36';

    // Python Grade 2: Level 1 to 15 (المستويات من 1 إلى 15 بايثون ثانية بكالوريا)
    public const PYTHON_LEVELS_1_TO_15 = [
        511001, 511002, 511003, 511004, 511005, 511006, 511007, 511008,
        511009, 511010, 511011, 511012, 511013, 511014, 511015
    ];

    // Python Grade 2: Level 16 to 25 (المستويات من 16 إلى 25 بايثون ثانية بكالوريا)
    public const PYTHON_LEVELS_16_TO_25 = [
        511016, 511017, 511018, 511019, 511020, 511021, 511022, 511023,
        511024, 511025
    ];

    // Python Grade 2: All 25 Chapters
    public const PYTHON_ALL_CHAPTERS = [
        511001, 511002, 511003, 511004, 511005, 511006, 511007, 511008,
        511009, 511010, 511011, 511012, 511013, 511014, 511015, 511016,
        511017, 511018, 511019, 511020, 511021, 511022, 511023, 511024,
        511025
    ];

    // Term 1 Chapters (الترم الأول: الفصول من 1 إلى 17)
    public const TERM_1_CHAPTER_IDS = [
        90001, 90002, 90003, 90004, 90005, 90006, 90007, 90008,
        90009, 90010, 90011, 90012, 90013, 90014, 90015, 90016, 90017
    ];

    // Chapters 1 to 20 (الفصول من 1 إلى 20)
    public const CHAPTERS_1_TO_20 = [
        90001, 90002, 90003, 90004, 90005, 90006, 90007, 90008,
        90009, 90010, 90011, 90012, 90013, 90014, 90015, 90016,
        90017, 90018, 90019, 90020
    ];

    // Chapters 1 to 30 (الفصول من 1 إلى 30)
    public const CHAPTERS_1_TO_30 = [
        90001, 90002, 90003, 90004, 90005, 90006, 90007, 90008,
        90009, 90010, 90011, 90012, 90013, 90014, 90015, 90016,
        90017, 90018, 90019, 90020, 90021, 90022, 90023, 90024,
        90025, 90026, 90027, 90028, 90029, 90030
    ];

    // Full Curriculum 1 to 42 (المنهج كاملاً من 1 إلى 42)
    public const ALL_CHAPTERS_1_TO_42 = [
        90001, 90002, 90003, 90004, 90005, 90006, 90007, 90008,
        90009, 90010, 90011, 90012, 90013, 90014, 90015, 90016,
        90017, 90018, 90019, 90020, 90021, 90022, 90023, 90024,
        90025, 90026, 90027, 90028, 90029, 90030, 90031, 90032,
        90033, 90034, 90035, 90036, 90037, 90038, 90039, 90040,
        90041, 90042
    ];

    // Chapters 43 to 54 (الفصول المتبقية لثانية بكالوريا: من 43 إلى 54)
    public const CHAPTERS_43_TO_54 = [
        90043, 90044, 90045, 90046, 90047, 90048,
        90049, 90050, 90051, 90052, 90053, 90054
    ];

    // Full Curriculum 1 to 54 (المنهج كاملاً من 1 إلى 54)
    public const ALL_CHAPTERS_1_TO_54 = [
        90001, 90002, 90003, 90004, 90005, 90006, 90007, 90008,
        90009, 90010, 90011, 90012, 90013, 90014, 90015, 90016,
        90017, 90018, 90019, 90020, 90021, 90022, 90023, 90024,
        90025, 90026, 90027, 90028, 90029, 90030, 90031, 90032,
        90033, 90034, 90035, 90036, 90037, 90038, 90039, 90040,
        90041, 90042, 90043, 90044, 90045, 90046, 90047, 90048,
        90049, 90050, 90051, 90052, 90053, 90054
    ];

    // Grade 2 JavaScript (30001 to 30054)
    public const ALL_CHAPTERS_GRADE2_1_TO_54 = [
        30001, 30002, 30003, 30004, 30005, 30006, 30007, 30008,
        30009, 30010, 30011, 30012, 30013, 30014, 30015, 30016,
        30017, 30018, 30019, 30020, 30021, 30022, 30023, 30024,
        30025, 30026, 30027, 30028, 30029, 30030, 30031, 30032,
        30033, 30034, 30035, 30036, 30037, 30038, 30039, 30040,
        30041, 30042, 30043, 30044, 30045, 30046, 30047, 30048,
        30049, 30050, 30051, 30052, 30053, 30054
    ];

    public const CHAPTERS_GRADE2_43_TO_54 = [
        30043, 30044, 30045, 30046, 30047, 30048,
        30049, 30050, 30051, 30052, 30053, 30054
    ];

    public static function getTerm1Chapters(): array
    {
        return self::TERM_1_CHAPTER_IDS;
    }

    public static function getChapters1To20(): array
    {
        return self::CHAPTERS_1_TO_20;
    }

    public static function getChapters1To30(): array
    {
        return self::CHAPTERS_1_TO_30;
    }

    public static function getAllChapters(): array
    {
        return self::ALL_CHAPTERS_1_TO_54;
    }

    public static function getChapters1To42(): array
    {
        return self::ALL_CHAPTERS_1_TO_42;
    }

    public static function getChapters43To54(): array
    {
        return self::CHAPTERS_43_TO_54;
    }

    public static function getGrade2AllChapters(): array
    {
        return self::ALL_CHAPTERS_GRADE2_1_TO_54;
    }

    public static function getGrade2Chapters43To54(): array
    {
        return self::CHAPTERS_GRADE2_43_TO_54;
    }

    public static function getPython1To15Chapters(): array
    {
        return self::PYTHON_LEVELS_1_TO_15;
    }

    public static function getPython16To25Chapters(): array
    {
        return self::PYTHON_LEVELS_16_TO_25;
    }

    public static function getPythonAllChapters(): array
    {
        return self::PYTHON_ALL_CHAPTERS;
    }

    public static function getRootPath(): string
    {
        return dirname(__DIR__);
    }

    public static function getDataPath(string $sub = ''): string
    {
        $path = self::getRootPath() . DIRECTORY_SEPARATOR . 'data';
        return $sub !== '' ? $path . DIRECTORY_SEPARATOR . $sub : $path;
    }

    public static function getAnswersPath(string $course = 'javascript_grade1'): string
    {
        return self::getDataPath('answers' . DIRECTORY_SEPARATOR . $course . '.json');
    }

    public static function getStoragePath(string $sub = ''): string
    {
        $path = self::getDataPath('storage');
        return $sub !== '' ? $path . DIRECTORY_SEPARATOR . $sub : $path;
    }

    public static function getCookiePath(string $identifier = 'default'): string
    {
        $safeId = preg_replace('/[^a-zA-Z0-9_-]/', '_', $identifier);
        return self::getStoragePath('cookies' . DIRECTORY_SEPARATOR . 'cookie_' . $safeId . '.txt');
    }

    public static function getLogPath(string $identifier = 'latest'): string
    {
        $safeId = preg_replace('/[^a-zA-Z0-9_-]/', '_', $identifier);
        return self::getStoragePath('logs' . DIRECTORY_SEPARATOR . 'run_' . $safeId . '.jsonl');
    }
}
