"""Online Content & Dynamic Cosmetics System (v2.5.0).

A DATA-ONLY content delivery layer: it downloads small, validated JSON descriptions of bird and pipe skins from the
configured HTTPS endpoint and hands them to the trusted local renderer. It never downloads or runs code.

    config              endpoint + limits (data/online/content_config.json) and the player's two toggles
    states              connection states, error codes and the player-facing messages
    versioning          dotted version parsing / comparing (game version and content version are separate)
    paths               the downloaded_content/ folder layout, atomic file writes
    connection_manager  HTTPS-only client restricted to the configured origin (no redirects off-origin)
    signature           optional Ed25519 manifest signature check
    manifest_manager    manifest parsing / validation and the update plan
    download_manager    streamed, size-limited, hash-verified downloads into temporary storage
    content_validator   strict whitelist schema for remote cosmetic JSON
    update_history      persistent log of installs, updates and failures
    content_installer   atomic install, backup, rollback, quarantine; the installed manifest
    content_registry    merges built-in + installed content into the item database (main thread only)
    content_updater     OnlineContentService: background worker, state machine, status snapshot for the UI

Threading rule: the worker thread only touches files and lock-protected status. Pygame, the item database and the
shop are touched on the main thread only (OnlineContentService.poll()).
"""
