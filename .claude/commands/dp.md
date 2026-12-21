---
description: Coldstorage dump manager - store, restore, graph, delete dumps by item key, journal, sparklings, meal (backed by coldstore MCP)
argument-hint: path <key|meal> | store <file> <journal> <recipe> [sparklings=a,b] [related=<key|meal>] [meal=<name>] [note] | restore <key> <location> | restore-meal <meal> <location> | graph <meal|key> | list ... | info <key> | meal create|add|rm|delete ... | tag <key> ... | delete <key> | verify
allowed-tools: mcp__coldstore__cold_store, mcp__coldstore__cold_restore, mcp__coldstore__cold_restore_meal, mcp__coldstore__cold_info, mcp__coldstore__cold_path, mcp__coldstore__cold_list, mcp__coldstore__cold_journals, mcp__coldstore__cold_meals, mcp__coldstore__cold_graph, mcp__coldstore__cold_tag, mcp__coldstore__cold_meal_create, mcp__coldstore__cold_meal_add, mcp__coldstore__cold_meal_remove_item, mcp__coldstore__cold_delete_item, mcp__coldstore__cold_delete_meal, mcp__coldstore__cold_verify
---

Manage dumps through the `coldstore` MCP server. All logic lives in the server; only call its tools. Never copy or hash dump files yourself.

Request: $ARGUMENTS

Terms: journal = core category (one per item). recipe = what the dump contains. sparklings = tags. related = one parent (item key or meal). meal = group of items across journals.

| Request | Tool |
|---|---|
| `store <file> <journal> <recipe> ...` | `cold_store` |
| `restore <key> <location>` | `cold_restore` |
| `restore-meal <meal> <location>` | `cold_restore_meal` |
| `path <key or meal>` | `cold_path` (use in place, no copy) |
| `info <key>` | `cold_info` |
| `list [journal/sparklings/meal/query]` | `cold_list` |
| `journals` / `meals` | `cold_journals` / `cold_meals` |
| `graph <meal or key>` | `cold_graph` (show its `text` field) |
| `tag <key> +a -b` | `cold_tag` |
| `meal create/add/rm/delete` | `cold_meal_create` / `cold_meal_add` / `cold_meal_remove_item` / `cold_delete_meal` |
| `delete <key>` | `cold_delete_item` |
| `verify [key]` | `cold_verify` |

Rules:
- `store` needs journal and recipe. If missing, ask. Dump must be one file.
- Ask confirmation before `delete`, `meal delete`, `force=true`. Server blocks delete when children or meals attached; relay that reason.
- Always report the item key after `store`. Sizes in human units.
