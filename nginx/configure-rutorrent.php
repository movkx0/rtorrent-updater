<?php
// Run by install.sh as www-data. Parse the site's PHP without executing it.
declare(strict_types=1);

const BEGIN_PROXY = '// BEGIN rtorrent-updater nginx';
const END_PROXY = '// END rtorrent-updater nginx';

function proxySettings(string $url): string
{
    $parts = parse_url($url);
    if (!filter_var($url, FILTER_VALIDATE_URL) || empty($parts['host'])
        || !in_array(strtolower($parts['scheme'] ?? ''), ['http', 'https'], true)
        || array_intersect(['user', 'pass', 'query', 'fragment'], array_keys($parts))
        || ($parts['port'] ?? 1) === 0 || str_contains($url, '\\')) {
        throw new RuntimeException('Use a full HTTP(S) URL without credentials, query or fragment.');
    }
    $base = var_export(rtrim($url, '/') . '/', true);
    $host = var_export(strtolower(rtrim($parts['host'], '.')), true);
    return implode("\n", [
        BEGIN_PROXY,
        "\$publicURL = $base;",
        '$enableCSRFCheck = true;',
        "\$enabledOrigins[] = $host;",
        "\$scgi_host = '127.0.0.1';",
        '$scgi_port = 5000;',
        END_PROXY,
    ]);
}

function withProxySettings(string $original, string $block): string
{
    $source = trim($original) === '' ? "<?php\n" : $original;
    $offset = 0;
    $start = $end = $close = null;
    foreach (token_get_all($source, TOKEN_PARSE) as $token) {
        if (is_string($token)) {
            $offset += strlen($token);
            continue;
        }
        [$type, $text] = $token;
        if (in_array($type, [T_RETURN, T_EXIT, T_HALT_COMPILER, T_OPEN_TAG_WITH_ECHO], true)
            || ($type === T_INLINE_HTML && trim($text) !== '')
            || ($type === T_OPEN_TAG && $close !== null)) {
            throw new RuntimeException('Cannot safely append settings to this config.local.php.');
        }
        if ($type === T_CLOSE_TAG) {
            $close = $offset;
        }
        if ($type === T_COMMENT && $text === BEGIN_PROXY) {
            $start = $offset;
        }
        if ($type === T_COMMENT && $text === END_PROXY) {
            $end = $offset + strlen($text);
        }
        $offset += strlen($text);
    }
    if ($start === null && $end === null && !str_contains($source, BEGIN_PROXY)
        && !str_contains($source, END_PROXY)) {
        // A closing PHP tag can serve as the last statement's semicolon.
        $separator = $close !== null && !str_ends_with(rtrim(substr($source, 0, $close)), ';')
            ? "\n;\n" : "\n";
        $candidate = substr_replace($source, $separator . $block . "\n", $close ?? $offset, 0);
    } elseif ($start !== null && $end !== null && $start < $end
        && substr_count($source, BEGIN_PROXY) === 1 && substr_count($source, END_PROXY) === 1) {
        $candidate = substr_replace($source, $block, $start, $end - $start);
    } else {
        throw new RuntimeException('Review the incomplete or duplicate proxy markers in config.local.php.');
    }
    token_get_all($candidate, TOKEN_PARSE);
    return $candidate;
}

function configureProxy(string $mode, string $url, string $directory): void
{
    if (posix_geteuid() === 0 || !in_array($mode, ['plan', 'apply'], true)) {
        throw new RuntimeException('Run through install.sh as a regular login user.');
    }
    $block = proxySettings($url);
    $path = $directory . '/config.local.php';
    if (is_link($directory) || !is_dir($directory) || !is_writable($directory) || is_link($path)) {
        throw new RuntimeException('Expected a writable ruTorrent conf directory without symlinks.');
    }
    $main = file_get_contents($directory . '/config.php');
    if ($main === false || !str_contains($main, 'config.local.php')) {
        throw new RuntimeException('This ruTorrent config.php must support config.local.php overrides.');
    }
    $exists = file_exists($path);
    if ($exists && (!is_file($path) || fileowner($path) !== posix_geteuid() || !is_writable($path))) {
        throw new RuntimeException('Expected config.local.php to be owned and writable by www-data.');
    }
    $original = $exists ? file_get_contents($path) : '';
    if ($original === false) {
        throw new RuntimeException('Cannot read config.local.php.');
    }
    $candidate = withProxySettings($original, $block);
    if ($candidate === $original) {
        echo "ruTorrent proxy settings already current.\n";
        return;
    }
    if ($mode === 'plan') {
        echo "Planned settings for config.local.php\n", $block, "\n";
        return;
    }
    $tmp = tempnam($directory, '.rutorrent-');
    if ($tmp === false) {
        throw new RuntimeException('Cannot create a temporary ruTorrent configuration.');
    }
    try {
        clearstatcache(true, $path);
        if (dirname($tmp) !== realpath($directory)
            || file_put_contents($tmp, $candidate) !== strlen($candidate)
            || ($exists && filegroup($tmp) !== filegroup($path) && !chgrp($tmp, filegroup($path)))
            || !chmod($tmp, $exists ? (fileperms($path) & 0777) : 0600)
            || is_link($path) || file_exists($path) !== $exists
            || ($exists && file_get_contents($path) !== $original)
            || !rename($tmp, $path)) {
            throw new RuntimeException('Could not safely replace config.local.php. Check for concurrent changes.');
        }
    } finally {
        if (file_exists($tmp)) {
            unlink($tmp);
        }
    }
    echo "Configured ruTorrent proxy settings in config.local.php.\n";
}

try {
    if (PHP_SAPI !== 'cli' || $argc !== 4) {
        throw new RuntimeException('Run through install.sh.');
    }
    configureProxy($argv[1], $argv[2], $argv[3]);
} catch (ParseError $error) {
    fwrite(STDERR, "Invalid PHP in config.local.php. No settings written.\n");
    exit(1);
} catch (RuntimeException $error) {
    fwrite(STDERR, $error->getMessage() . "\n");
    exit(1);
}
