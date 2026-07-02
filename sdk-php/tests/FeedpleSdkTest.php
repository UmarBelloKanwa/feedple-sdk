<?php

declare(strict_types=1);

namespace Feedple\Sdk\Tests;

use Feedple\Sdk\FeedpleSDK;
use Feedple\Sdk\Core\Identity;
use Feedple\Sdk\Core\SqlCompiler;
use PHPUnit\Framework\TestCase;

/**
 * Tests for FeedpleSDK construction and validation.
 *
 * Mirrors the usage pattern in Python's test_sdk.py:
 *
 *   db = create_engine("sqlite:///:memory:")
 *   sdk = FeedpleSDK(db=db, api_key="your_api_key_here", identity=Identity(...))
 *
 * DB-requiring tests are skipped when pdo_sqlite is unavailable.
 * Constructor validation tests use a mock PDO to avoid driver dependency.
 */
class FeedpleSdkTest extends TestCase
{
    // ── Helpers ───────────────────────────────────────────────────────────

    private function hasSqlite(): bool
    {
        return in_array('sqlite', \PDO::getAvailableDrivers(), strict: true);
    }

    private function makePdo(): \PDO
    {
        if ($this->hasSqlite()) {
            return new \PDO('sqlite::memory:');
        }
        $this->markTestSkipped('pdo_sqlite extension is not available');
    }

    // ── Constructor validation (PDO mock — no real driver needed) ─────────

    public function testConstructorThrowsWhenApiKeyIsEmpty(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->expectExceptionMessageMatches('/api_key is required/');

        $pdo = $this->createMock(\PDO::class);
        // The empty-key check runs before DB verification, so the mock is fine
        new FeedpleSDK(
            apiKey:   '',
            db:       $pdo,
            identity: new Identity(name: 'admin', allTables: true),
        );
    }

    public function testConstructorThrowsWhenApiKeyIsWhiteSpaceOnly(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->expectExceptionMessageMatches('/api_key is required/');

        $pdo = $this->createMock(\PDO::class);
        new FeedpleSDK(
            apiKey:   '   ',
            db:       $pdo,
            identity: new Identity(name: 'admin', allTables: true),
        );
    }

    public function testConstructorThrowsWhenDbConnectionFails(): void
    {
        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageMatches('/could not connect to the database/');

        // Mock PDO that throws on query() — simulates a broken connection
        $pdo = $this->createMock(\PDO::class);
        $pdo->method('query')->willThrowException(new \PDOException('connection refused'));

        new FeedpleSDK(
            apiKey:   'test_api_key',
            db:       $pdo,
            identity: new Identity(name: 'admin', allTables: true),
        );
    }

    // ── Full construction (requires SQLite) ────────────────────────────────

    public function testConstructorSucceedsWithValidArguments(): void
    {
        $pdo = $this->makePdo();

        $sdk = new FeedpleSDK(
            apiKey:   'test_api_key',
            db:       $pdo,
            identity: new Identity(name: 'admin', allTables: true),
        );

        $sdk->stop();
        $this->addToAssertionCount(1);
    }

    public function testConstructorAcceptsAllConnectionOptions(): void
    {
        $pdo = $this->makePdo();

        $sdk = new FeedpleSDK(
            apiKey:             'test_api_key',
            db:                 $pdo,
            identity:           new Identity(name: 'admin', allTables: true),
            autoSync:           false,
            syncInterval:       120,
            reconnectEnabled:   false,
            maxRetries:         3,
            probeBeforeConnect: true,
        );

        $sdk->stop();
        $this->addToAssertionCount(1);
    }

    // ── buildCompiler ──────────────────────────────────────────────────────

    public function testBuildCompilerReturnsInstance(): void
    {
        $pdo = $this->makePdo();

        $sdk      = new FeedpleSDK(
            apiKey:   'test_key',
            db:       $pdo,
            identity: new Identity(name: 'admin', allTables: true),
        );
        $compiler = $sdk->buildCompiler();
        $this->assertInstanceOf(SqlCompiler::class, $compiler);

        $sdk->stop();
    }

    // ── syncSchema inspection path ─────────────────────────────────────────

    public function testSyncSchemaInspectsEmptyDatabase(): void
    {
        $pdo = $this->makePdo();

        $sdk = new FeedpleSDK(
            apiKey:   'test_key',
            db:       $pdo,
            identity: new Identity(name: 'admin', allTables: true),
        );

        // An empty SQLite DB should produce an empty schema.
        // sendSchema() is a no-op when not authenticated (not connected).
        // We expect no DB-level exception here.
        try {
            $sdk->syncSchema();
        } catch (\RuntimeException $e) {
            // Only a connection error to the WS is acceptable — not a DB error
            $this->assertStringNotContainsStringIgnoringCase('database', $e->getMessage());
        }

        $sdk->stop();
        $this->addToAssertionCount(1);
    }
}
