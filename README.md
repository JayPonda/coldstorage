# Dump Manager (coldstore)

An MCP server that keeps dumps (single files such as database dumps) safe in one place, called coldstorage. Dumps are organised by journal, tagged with sparklings, linked into version chains, and grouped into meals. Any project can use the server.

## Terminology

| Term | Meaning |
|---|---|
| **Item** | One dump file stored in coldstorage. Identified by a key such as `spacex-a8f3k2x1` (`<journal>-<random>`). |
| **Journal** | The core category of an item (for example `spacex`). Every item belongs to exactly one journal. |
| **Recipe** | A short description of what the dump contains. One per item. |
| **Sparkling** | A tag on an item. An item can have many. |
| **Parent** | Each item has at most one parent: another item key (a version or child) or a meal name. |
| **Meal** | A named group of items from any journals. Members can be existing items, fresh items, or a mix. |
| **Graph** | The tree of an item or meal, with the size of every recipe and subtree. |

## Layout

```
coldstore/
  manager.py   core engine: rules and SQLite
  migrations.py  versioned schema upgrades
  shelf.py     file storage: copy in, verify, copy out, remove
  server.py    MCP server (tools named cold_*)
.claude/commands/dp.md   the /dp command
.mcp.json                registers the coldstore server
```

Data lives in `$COLDSTORE_HOME` (default `~/.coldstore`):

```
manager.db       the database (SQLite, schema version in PRAGMA user_version)
manager.db.v<N>.bak   copy saved before a schema upgrade
coldstorage/<journal>/<key>/<file>
```

### Schema migrations

The database schema is versioned with `PRAGMA user_version`, and `coldstore/migrations.py` holds an ordered list of upgrade steps. On start the server applies every step the database has not seen, inside one transaction, after saving a copy as `manager.db.v<old>.bak`. Updating the server therefore upgrades an existing store by itself.

To change the structure, append a function to `MIGRATIONS` in `migrations.py`; never edit a shipped one. A database newer than the running code is refused, so an old server cannot damage a store that a newer one upgraded.

## Setup

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Add the MCP server to Claude

Use absolute paths below. `/path/to/coldstorage` is where you cloned this repository.

### Claude Code, this project

`.mcp.json` in this repository already registers the server with relative paths. Open Claude Code in the repository folder, restart it, and approve the `coldstore` server when asked.

### Claude Code, any project

Register the server once at user scope so every project can use it:

```
claude mcp add coldstore --scope user -- /path/to/coldstorage/.venv/bin/python /path/to/coldstorage/coldstore/server.py
```

To store data somewhere other than `~/.coldstore`, add `-e COLDSTORE_HOME=/some/absolute/dir` before the `--`.

Check it with `claude mcp list`. Inside Claude Code, `/mcp` shows its status.

### Claude Desktop

Add this to `claude_desktop_config.json` (on macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`), then restart Claude Desktop:

```json
{
  "mcpServers": {
    "coldstore": {
      "command": "/path/to/coldstorage/.venv/bin/python",
      "args": ["/path/to/coldstorage/coldstore/server.py"]
    }
  }
}
```

The `/dp` command is a Claude Code feature. Copy `.claude/commands/dp.md` into `~/.claude/commands/` to use it in every project. Claude Desktop uses the `cold_*` tools directly.

## Usage

Use the `/dp` command, or call the `cold_*` tools directly.

```
/dp store ~/dumps/base.sql spacex "bareminimum base data" sparklings=minimul,pre-experiment
/dp store ~/dumps/demo.sql spacex "demo data added" sparklings=finalbeforedemo related=spacex-a8f3k2x1
/dp meal create experimentABC spacex-a8f3k2x1 rocketscience-9d2k4m7q
/dp graph experimentABC
/dp restore spacex-a8f3k2x1 ~/restore/
/dp restore-meal experimentABC ~/restore/
```

### Tools

| Tool | Purpose |
|---|---|
| `cold_store` | Copy one file into coldstorage and return its key. Takes journal, recipe, sparklings, note, related, meal. |
| `cold_restore` | Copy one item out. |
| `cold_restore_meal` | Copy every item of a meal out. |
| `cold_path` | Return the coldstorage path of an item or meal so it can be used in place, without a copy. |
| `cold_info`, `cold_list` | Show one item, or search by journal, sparklings, meal, text. |
| `cold_journals`, `cold_meals` | Totals per journal and per meal. |
| `cold_graph` | Tree with sizes for a meal or an item key. |
| `cold_tag` | Add or remove sparklings. |
| `cold_meal_create`, `cold_meal_add`, `cold_meal_remove_item` | Manage meal membership. |
| `cold_delete_item`, `cold_delete_meal` | Delete, with the safety rules below. |
| `cold_verify` | Re-hash stored files against the recorded sha256. |

## Behaviour

- **Parent.** `related` accepts an item key or a meal name. A meal parent also makes the item a member of that meal. `meal` adds membership without making the meal the parent.
- **Restore location.** An existing folder, or a path ending in `/`, receives `<folder>/<original filename>`. Any other path is used as the exact file name. Existing files are never overwritten unless `force` is set.
- **Use in place.** `cold_path` returns the absolute path of the stored file, or of every file in a meal, so a process can read or load a dump without copying it. Stored files are read-only (mode 444). Do not edit, move or delete them; `cold_verify` detects any change. If a process needs to change the data, use `cold_restore` to get its own copy. Deleting an item removes the file, so check that nothing is still reading it first.
- **Meal restore.** Writes `<location>/<key>/<file>` for each item. It includes the descendants of members by default; pass `include_children=false` for members only.
- **Graph.** A meal graph covers its members and all their descendants. An item graph shows its ancestors and descendants. Totals count each item once.
- **Delete rules.** An item cannot be deleted while it has child items or belongs to a meal. A meal cannot be deleted while items have it as their parent. Deleting a meal removes only the grouping; its items stay in coldstorage.
- **Several projects at once.** Each Claude session starts its own server process, and all of them share one store through `COLDSTORE_HOME`. SQLite runs in WAL mode with a busy timeout, only one process runs a migration, and a key collision is retried. Use absolute paths for dump files, because relative paths resolve against the folder the session started in.
- **Integrity.** Every copy is hash-checked on the way in. `cold_verify` checks stored files later.

## Limits

- A dump must be a single file. Directories are rejected; archive them first.
- Files are stored as-is, without compression or deduplication.
