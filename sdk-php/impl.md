Two separate questions — "where" depends on what kind of PHP project you have, and "how it works" is the same regardless. Let me walk through both.

## Where to put it — depends on your app's shape

**If you have a single front-controller entry point** (like a plain PHP app where every request goes through one `index.php` / `public/index.php`):

```php
// public/index.php — near the top, before your routing/dispatch logic
require __DIR__ . '/../vendor/autoload.php';

use Feedple\Sdk\FeedpleSDK;
use Feedple\Sdk\DbConfig;
use Feedple\Sdk\Core\Identity;

new FeedpleSDK(
    apiKey:   'sk_live_...',
    dbConfig: DbConfig::mysql(host: '127.0.0.1', database: 'vtu_app', username: 'db_user', password: 'db_password'),
    identity: new Identity(name: 'vtu_app', allTables: true),
);

// ... your actual app logic / router continues below
```

This runs on every request, but the idempotency check makes that cheap after the first time (see below).

**If you don't have a single entry point** (a collection of independent scripts, cron jobs, or a legacy app with no front controller) — there's no natural "boot" moment to hook into, so instead create one small dedicated file and run it once:

```php
// start-feedple.php  (sits in your project root, next to vendor/)
require __DIR__ . '/vendor/autoload.php';

use Feedple\Sdk\FeedpleSDK;
use Feedple\Sdk\DbConfig;
use Feedple\Sdk\Core\Identity;

new FeedpleSDK(
    apiKey:   'sk_live_...',
    dbConfig: DbConfig::mysql(host: '127.0.0.1', database: 'vtu_app', username: 'db_user', password: 'db_password'),
    identity: new Identity(name: 'vtu_app', allTables: true),
);
```

Run it once manually (`php start-feedple.php`), or automatically on server boot via a cron `@reboot` entry — either way it's safe to re-run since it won't spawn duplicates.

## How it actually works, step by step

1. `require __DIR__ . '/vendor/autoload.php'` loads Composer's autoloader, which is what makes `FeedpleSDK`, `DbConfig`, and `Identity` resolvable when you `use` them — no manual file includes needed.
2. `new FeedpleSDK(...)` runs the constructor **in the current PHP process** (whatever is executing this script — a web request, or your CLI run):
   - Validates the API key isn't empty.
   - Checks a pid file (in `sys_get_temp_dir()` by default) to see if a worker from a previous run is already alive. First time ever, nothing's there.
   - Builds a `\PDO` from `dbConfig` and runs `SELECT 1` to confirm the DB is reachable *right now*, in this process — so you get an immediate, clear error if it isn't.
   - Since no worker is running yet, it writes a small JSON "control file" (containing the API key, DB config, sync settings) to disk, then calls `proc_open()` to launch a **completely separate, new PHP process** running `worker.php` (which sits right next to `FeedpleSDK.php` inside the package).
   - Grabs that new process's PID, saves it to the pid file, and — critically — **returns immediately**. It does not wait for the worker to do anything.
3. Your script keeps running past that line, does whatever else it does, and finishes normally (or, for a web request, sends its HTTP response and ends).
4. Meanwhile, **completely independently**, the spawned `worker.php` process: loads its own copy of the autoloader, reads the control file, builds its own separate `\PDO` connection from the same `dbConfig`, connects the WebSocket client, and starts a ReactPHP event loop that runs forever — periodically syncing your schema and handling IR query requests from Feedple. This process is not tied to the lifetime of the script that launched it; it keeps running after that script/request ends, until you explicitly `->stop()` it or the server reboots.
5. On the *next* request/run, step 2's pid-file check finds the still-alive worker PID and skips spawning a new one — so `new FeedpleSDK(...)` becomes a cheap no-op-ish check (still opens one `\PDO` for the connectivity verification, but doesn't launch anything new).

## Two things worth confirming on your setup before relying on this

- **`proc_open()` must not be disabled** — check with `php -i | grep disable_functions`. Some shared hosts block it.
- **`sys_get_temp_dir()` must be writable** by whatever user PHP runs as — that's where the control file, pid file, and default log file live. If you want them somewhere specific instead, pass `runtimeDir: '/path/you/control'` to the constructor.