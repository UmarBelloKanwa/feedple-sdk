<?php

declare(strict_types=1);

namespace Feedple\Sdk;

use Feedple\Sdk\Core\FeedpleWebSocket;
use Feedple\Sdk\Core\Identity;
use Feedple\Sdk\Core\IrBuilder;
use Feedple\Sdk\Core\PolicyEngine;
use Feedple\Sdk\Core\SchemaServices;
use Feedple\Sdk\Core\SqlCompiler;
use Psr\Log\LoggerInterface;
use React\EventLoop\Loop;
use React\EventLoop\LoopInterface;

// ── URL constants (mirrors request.py) ──────────────────────────────────────

/** @internal */
const FEEDPLE_DEV_ENV = true;

/** @internal Base REST API URL (currently unused in the WS-first flow, mirrored for completeness) */
const FEEDPLE_API_BASE_URL = (FEEDPLE_DEV_ENV ? 'http://localhost:8000' : 'https://feedple-ai.onrender.com') . '/api/v1';

/** WebSocket endpoint for tenant connections */
const FEEDPLE_WS_URL = (FEEDPLE_DEV_ENV ? 'ws://localhost:8000' : 'wss://feedple-ai.onrender.com') . '/api/v1/tenants/ws';

/**
 * Main entry point for the Feedple PHP SDK.
 *
 * Mirrors Python's FeedpleSDK class (__init__.py) in every observable detail:
 *  - Constructor validates api_key, verifies DB connectivity, configures
 *    the WebSocket client, and starts the sync loop.
 *  - syncSchema() inspects the database schema, hashes it, and sends only
 *    when the schema has changed.
 *  - _executeIr() validates RBAC, builds a parameterized query from the IR,
 *    executes it, and returns rows / count / duration_ms.
 *  - stop() cleanly shuts down the WebSocket and event loop.
 *
 * Usage:
 * ```php
 * use Feedple\Sdk\FeedpleSDK;
 * use Feedple\Sdk\Core\Identity;
 *
 * $pdo = new PDO('sqlite::memory:');
 * $sdk = new FeedpleSDK(
 *     apiKey:   'sk_live_...',
 *     db:       $pdo,
 *     identity: new Identity(name: 'admin', allTables: true),
 * );
 * $sdk->run(); // blocks — start in a background process or CLI worker
 * ```
 */
class FeedpleSDK
{
    private FeedpleWebSocket  $ws;
    private LoopInterface     $loop;
    private ?string           $previousHash = null;

    /**
     * @param  string              $apiKey              Feedple API key (required, non-empty).
     * @param  \PDO                $db                  PDO database connection (equivalent to SQLAlchemy Engine).
     * @param  Identity            $identity            RBAC identity controlling which tables are exposed.
     * @param  bool                $autoSync            When true, periodically re-syncs the schema.
     * @param  int                 $syncInterval        Seconds between schema sync cycles.
     * @param  bool                $reconnectEnabled    Whether to reconnect on disconnect.
     * @param  int|null            $maxRetries          Maximum reconnect attempts (null = unlimited).
     * @param  bool                $probeBeforeConnect  Perform an HTTP probe before the WS handshake.
     * @param  LoggerInterface|null $logger             PSR-3 logger; a stderr logger is used by default.
     * @param  string|null         $wsUrl               Override the WebSocket URL (defaults to FEEDPLE_WS_URL).
     *
     * @throws \InvalidArgumentException if $apiKey is empty
     * @throws \RuntimeException         if the database connection cannot be established
     */
    public function __construct(
        private readonly string           $apiKey,
        private readonly \PDO             $db,
        private readonly Identity         $identity,
        private readonly bool             $autoSync            = true,
        private readonly int              $syncInterval        = 60,
        bool                              $reconnectEnabled    = true,
        ?int                              $maxRetries          = null,
        bool                              $probeBeforeConnect  = false,
        private readonly ?LoggerInterface $logger              = null,
        ?string                           $wsUrl               = null,
    ) {
        if (empty(trim($apiKey))) {
            throw new \InvalidArgumentException(
                'api_key is required. Please provide a valid Feedple API key.'
            );
        }

        $this->log('info', 'Feedple: initializing SDK...');

        $this->loop = Loop::get();

        // ── WebSocket client ───────────────────────────────────────────────
        $this->ws = new FeedpleWebSocket(
            wsUrl:  $wsUrl ?? FEEDPLE_WS_URL,
            apiKey: $this->apiKey,
            loop:   $this->loop,
            logger: $this->buildLogger(),
        );
        $this->ws->reconnectEnabled   = $reconnectEnabled;
        $this->ws->maxRetries         = $maxRetries;
        $this->ws->probeBeforeConnect = $probeBeforeConnect;

        // Register IR execution handler
        $this->ws->onIrRequest(fn(array $ir): array => $this->executeIr($ir));

        $this->log('info', 'Feedple: WebSocket client configured');

        // ── Verify DB connectivity ─────────────────────────────────────────
        $this->verifyDbConnection();

        if ($this->autoSync) {
            $this->log('info', "Feedple: auto-sync enabled (interval: {$this->syncInterval}s)");
        }

        $this->log('info', 'Feedple: SDK initialized successfully');
    }

    /**
     * Start the SDK. This method is blocking — it runs the ReactPHP event loop
     * and does not return until stop() is called.
     *
     * In the Python SDK the equivalent is instantiation itself (the background
     * thread is started in __init__). In PHP, callers should invoke run() in
     * a dedicated process or a CLI worker.
     *
     * Mirrors: self._thread.start() → _run_loop() → asyncio.gather(ws.connect(), _sync_worker())
     */
    public function run(): void
    {
        $this->log('info', 'Feedple: starting WebSocket and sync worker...');

        // Schedule the schema sync after the loop starts
        if ($this->autoSync) {
            $this->scheduleSyncWorker();
        }

        // This starts the WebSocket connection (non-blocking within the loop)
        $this->ws->connect();

        $this->log('info', 'Feedple: event loop running');
        $this->loop->run();
        $this->log('info', 'Feedple: event loop stopped');
    }

    /**
     * Inspect the database schema, hash it, and send to Feedple if changed.
     *
     * Mirrors: async def sync_schema(self) -> None
     *
     * @throws \RuntimeException on schema inspection or send failure
     */
    public function syncSchema(): void
    {
        $this->log('info', 'Feedple: inspecting database schema...');

        $schema = SchemaServices::getSchema($this->db, $this->identity);

        $this->log('info', sprintf('Feedple: schema inspected (%d tables found)', count($schema)));

        // Skip if schema is unchanged  (mirrors: if self._previous_hash == new_hash: return)
        $newHash = SchemaServices::generateSchemaHash($schema);
        if ($this->previousHash !== null && $this->previousHash === $newHash) {
            $this->log('info', 'Feedple: schema unchanged, skipping sync');
            return;
        }

        $this->log('info', 'Feedple: sending schema via WebSocket...');
        $this->ws->sendSchema($schema);
        $this->previousHash = $newHash;
        $this->log('info', 'Feedple: schema sent successfully');
    }

    /**
     * Stop the SDK cleanly.
     *
     * Mirrors: def stop(self) -> None
     */
    public function stop(): void
    {
        $this->log('info', 'Feedple: stopping SDK...');
        $this->ws->stop();
        $this->loop->stop();
        $this->log('info', 'Feedple: SDK stopped');
    }

    /**
     * Build a SQLCompiler for direct SQL validation/compilation.
     *
     * Mirrors: def _build_compiler(self) -> SQLCompiler
     * Note: Only use for raw SQL cases — prefer IR-based queries.
     */
    public function buildCompiler(): SqlCompiler
    {
        $policy = new PolicyEngine($this->identity);
        return new SqlCompiler($policy);
    }

    // ── Private methods ────────────────────────────────────────────────────

    /**
     * Execute an IR query against the database and return results.
     *
     * Mirrors: async def _execute_ir(self, ir: dict) -> dict
     *
     * @param  array<string, mixed> $ir
     * @return array{rows: list<array<string, mixed>>, count: int, duration_ms: int}
     * @throws \RuntimeException on policy violation or query failure
     */
    private function executeIr(array $ir): array
    {
        $this->log('info', 'Feedple: validating IR request...');

        $policy = new PolicyEngine($this->identity);
        $policy->validateIrAccess($ir);

        $this->log('info', 'Feedple: executing IR request...');

        ['sql' => $sql, 'params' => $params] = IrBuilder::buildQueryFromIr($ir);

        $this->log('info', 'Feedple: executing query against database...');
        $start = microtime(true);

        $stmt = $this->db->prepare($sql);
        $stmt->execute($params);
        $rows = $stmt->fetchAll(\PDO::FETCH_ASSOC);

        $durationMs = (int) ((microtime(true) - $start) * 1000);

        $this->log('info', sprintf(
            'Feedple: IR executed (%d rows, %dms)',
            count($rows),
            $durationMs
        ));

        return [
            'rows'        => $rows,
            'count'       => count($rows),
            'duration_ms' => $durationMs,
        ];
    }

    /**
     * Verify the PDO connection is live by executing SELECT 1.
     *
     * Mirrors: def _verify_db_connection(self) -> None
     *
     * @throws \RuntimeException if the database is unreachable
     */
    private function verifyDbConnection(): void
    {
        $this->log('info', 'Feedple: verifying database connection...');
        try {
            $this->db->query('SELECT 1');
            $this->log('info', 'Feedple: database connection verified');
        } catch (\Throwable $e) {
            throw new \RuntimeException(
                "Feedple SDK could not connect to the database: {$e->getMessage()}",
                previous: $e
            );
        }
    }

    /**
     * Schedule the periodic schema sync worker on the event loop.
     *
     * The Python SDK runs _sync_worker() as an asyncio coroutine alongside
     * the WebSocket connect() coroutine (via asyncio.gather). In PHP we use
     * ReactPHP timers to achieve the same periodic behaviour within the loop.
     *
     * Mirrors: async def _sync_worker(self) -> None
     */
    private function scheduleSyncWorker(): void
    {
        $this->log('info', 'Feedple: sync worker started, waiting for WebSocket authentication...');

        // Initial sync — runs once after a short delay to allow auth to complete
        $this->loop->addTimer(1.0, function (): void {
            $this->runSyncCycle();
        });

        // Periodic sync
        $this->loop->addPeriodicTimer((float) $this->syncInterval, function (): void {
            $this->runSyncCycle();
        });
    }

    /**
     * One execution of the sync cycle: wait for auth, then sync schema.
     *
     * Mirrors the body of _sync_worker()'s while True loop.
     */
    private function runSyncCycle(): void
    {
        try {
            // Best-effort auth check; if not authenticated we skip this cycle.
            // The next periodic tick will try again (mirrors: wait_until_authenticated with timeout).
            $this->ws->waitUntilAuthenticated(timeout: 30.0);
        } catch (\RuntimeException $e) {
            $this->log('warning', 'Feedple: timed out waiting for WebSocket authentication, retrying...');
            return;
        }

        $this->log('info', 'Feedple: sync worker authenticated, running sync...');

        try {
            $this->syncSchema();
        } catch (\Throwable $e) {
            $this->log('warning', "Feedple: schema sync failed: {$e->getMessage()}");
        }

        $this->log('info', "Feedple: next sync in {$this->syncInterval}s");
    }

    /**
     * Log a message via the injected PSR-3 logger or fall back to stderr.
     */
    private function log(string $level, string $message): void
    {
        if ($this->logger !== null) {
            $this->logger->$level($message);
        } else {
            $upper = strtoupper($level);
            fwrite(STDERR, "{$upper}:feedple_sdk:{$message}" . PHP_EOL);
        }
    }

    /**
     * Build a logger instance that forwards to the injected logger or the
     * FeedpleWebSocket's internal logging calls.
     *
     * Returns a simple anonymous PSR-3 implementation backed by stderr so
     * the WebSocket client always has a logger available.
     */
    private function buildLogger(): LoggerInterface
    {
        if ($this->logger !== null) {
            return $this->logger;
        }

        // Inline minimal PSR-3 implementation for zero-dependency defaults
        return new class implements LoggerInterface {
            public function emergency(\Stringable|string $message, array $context = []): void { $this->write('EMERGENCY', $message); }
            public function alert(\Stringable|string $message, array $context = []): void     { $this->write('ALERT',     $message); }
            public function critical(\Stringable|string $message, array $context = []): void  { $this->write('CRITICAL',  $message); }
            public function error(\Stringable|string $message, array $context = []): void     { $this->write('ERROR',     $message); }
            public function warning(\Stringable|string $message, array $context = []): void   { $this->write('WARNING',   $message); }
            public function notice(\Stringable|string $message, array $context = []): void    { $this->write('NOTICE',    $message); }
            public function info(\Stringable|string $message, array $context = []): void      { $this->write('INFO',      $message); }
            public function debug(\Stringable|string $message, array $context = []): void     { $this->write('DEBUG',     $message); }
            public function log($level, \Stringable|string $message, array $context = []): void { $this->write(strtoupper((string)$level), $message); }
            private function write(string $level, string $message): void {
                fwrite(STDERR, "{$level}:feedple_sdk:{$message}" . PHP_EOL);
            }
        };
    }
}
