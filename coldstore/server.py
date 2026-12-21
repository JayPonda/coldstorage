"""coldstore MCP server. Any project can use it; state lives in $COLDSTORE_HOME (default ~/.coldstore)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.fastmcp import FastMCP

from manager import ColdError, Manager

mcp = FastMCP("coldstore")
_m = None


def M() -> Manager:
    global _m
    if _m is None:
        _m = Manager()
    return _m


@mcp.tool()
def cold_store(path: str, journal: str, recipe: str, sparklings: list[str] = [], note: str = "",
               related: str = "", meal: str = "") -> dict:
    """Copy one dump FILE into coldstorage, return its new item key (<journal>-<random>).
    journal: core category (one per item). recipe: what the dump contains. sparklings: tags.
    related: exactly one parent, an existing item key (version/child) or meal name.
    meal: also add the item to this meal (created if new)."""
    return M().store(path, journal, recipe, sparklings, note, related, meal)


@mcp.tool()
def cold_restore(key: str, location: str, force: bool = False) -> dict:
    """Copy a stored dump out. location: existing dir (or path ending '/') -> dir/<file>, else exact file path."""
    return M().restore(key, location, force)


@mcp.tool()
def cold_restore_meal(meal: str, location: str, include_children: bool = True, force: bool = False) -> dict:
    """Copy all dumps of a meal into location/<key>/<file>. include_children also restores
    descendants of members (e.g. phase dumps)."""
    return M().restore_meal(meal, location, include_children, force)


@mcp.tool()
def cold_path(target: str, include_children: bool = True) -> dict:
    """Get the absolute coldstorage path of a dump WITHOUT copying it, to read or load it in place.
    target = item key, or meal name (all member files). Files are read-only: never edit, move or
    delete them. Use cold_restore when you need your own writable copy."""
    return M().locate(target, include_children)


@mcp.tool()
def cold_info(key: str) -> dict:
    """Full record of one item: recipe, sparklings, parent, meals, children count, size, hash."""
    return M().info(key)


@mcp.tool()
def cold_list(journal: str = "", sparklings: list[str] = [], meal: str = "", query: str = "") -> list:
    """Find items. Filters combine with AND; sparklings must all match; query searches recipe and note."""
    return M().list_items(journal, sparklings, meal, query)


@mcp.tool()
def cold_journals() -> list:
    """Journals with item count and total size."""
    return M().journals()


@mcp.tool()
def cold_meals() -> list:
    """Meals with member count and total size (members plus descendants)."""
    return M().meals()


@mcp.tool()
def cold_graph(target: str) -> dict:
    """Full graph with sizes. target = meal name (members + all descendants) or item key
    (ancestors + descendants). 'text' field is a ready-to-show tree."""
    return M().graph(target)


@mcp.tool()
def cold_tag(key: str, add: list[str] = [], remove: list[str] = []) -> dict:
    """Add or remove sparklings on an item."""
    return M().tag(key, add, remove)


@mcp.tool()
def cold_meal_create(name: str, keys: list[str] = [], note: str = "") -> dict:
    """Create a meal from existing items (any journals). Fresh items can join later via cold_store(meal=...)."""
    return M().meal_create(name, keys, note)


@mcp.tool()
def cold_meal_add(meal: str, keys: list[str]) -> dict:
    """Add existing items to a meal."""
    return M().meal_add(meal, keys)


@mcp.tool()
def cold_meal_remove_item(meal: str, key: str) -> dict:
    """Detach an item from a meal (item stays in coldstorage)."""
    return M().meal_remove_item(meal, key)


@mcp.tool()
def cold_delete_item(key: str) -> dict:
    """PERMANENTLY delete an item and its stored file. Blocked if it has child items or belongs to a meal."""
    return M().delete_item(key)


@mcp.tool()
def cold_delete_meal(name: str) -> dict:
    """Delete a meal grouping (items are kept). Blocked if items have this meal as parent."""
    return M().delete_meal(name)


@mcp.tool()
def cold_verify(key: str = "") -> dict:
    """Re-hash stored files against recorded sha256. Empty key = all items."""
    return M().verify(key)


if __name__ == "__main__":
    mcp.run()
