"""Single source of truth for the version numbers the systems package needs.

GAME_VERSION  the program (v2.5.0.py has the same string; a test keeps them equal). Used to decide whether downloaded
              content is compatible (`minimum_game_version`).
CONTENT_SCHEMA  the manifest/item schema this game understands. NOT the content version: that comes from the server
              (e.g. game 2.5.0 can run content 2.5.3).
"""
GAME_VERSION = '2.5.0'
UPDATE_NAME = 'Online Content & Dynamic Cosmetics System'
CONTENT_SCHEMA = 1
