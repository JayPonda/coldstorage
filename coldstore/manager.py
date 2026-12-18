"""manager: core engine of coldstorage.

SQLite (manager.db) is the main database. manager.json is a full backup,
rewritten after every change; if the DB file is missing it is rebuilt from it.

Terms
  journal   core category. Every item belongs to exactly one.
  item      one dump file, identified by key "<journal>-<random>".
  recipe    what the dump contains (one per item).
  sparkling tag on an item (many per item).
  parent    exactly one: another item key, a meal name, or none.
  meal      named group of items from any journals. Membership is separate
            from parent. Setting parent=<meal> also makes the item a member.
"""
import json
import os
import re
import secrets
import sqlite3
import string
import tempfile
import time
from pathlib import Path

from shelf import Shelf, ShelfError, SlotExists

try:
    import fcntl
except ImportError:  # non-POSIX: no cross-process lock
    fcntl = None

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_ALPHA = string.ascii_lowercase + string.digits

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  key TEXT PRIMARY KEY, journal TEXT NOT NULL, recipe TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  parent_kind TEXT CHECK(parent_kind IN ('item','meal')), parent_ref TEXT,
  filename TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sparklings(key TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY(key, tag));
CREATE TABLE IF NOT EXISTS meals(name TEXT PRIMARY KEY, note TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS meal_items(meal TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY(meal, key));
CREATE INDEX IF NOT EXISTS i_parent ON items(parent_kind, parent_ref);
CREATE INDEX IF NOT EXISTS i_journal ON items(journal);
CREATE INDEX IF NOT EXISTS i_tag ON sparklings(tag);
"""
TABLES = ("items", "sparklings", "meals", "meal_items")


class ColdError(Exception):
    pass


def human(n: int) -> str:
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{int(n)} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def _name(v: str, what: str) -> str:
    v = (v or "").strip()
    if not _NAME.match(v):
        raise ColdError(f"bad {what} {v!r}: letters, digits, . _ - only (max 64, start alnum)")
    return v


def _tags(tags) -> list:
    if isinstance(tags, str):
        tags = tags.split(",")
    out = []
    for t in tags or []:
        t = t.strip()
        if t:
            out.append(_name(t, "sparkling"))
    return sorted(set(out))


class Manager:
    def __init__(self, home=None):
        self.home = Path(home or os.environ.get("COLDSTORE_HOME", "~/.coldstore")).expanduser()
        self.home.mkdir(parents=True, exist_ok=True)
        self.db_path = self.home / "manager.db"
        self.json_path = self.home / "manager.json"
        self.shelf = Shelf(self.home / "coldstorage")
        fresh = not self.db_path.exists()
        self.db = sqlite3.connect(self.db_path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=30000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        if fresh and self.json_path.exists():
            self._load_json()

    # ---------- backup ----------
    def _dump_json(self):
        """Write the full backup. A file lock serialises writers across processes and the
        DB is read under the lock, so the last writer always holds the newest state."""
        with open(self.home / ".backup.lock", "w") as lock:
            if fcntl:
                fcntl.flock(lock, fcntl.LOCK_EX)
            data = {t: [dict(r) for r in self.db.execute(f"SELECT * FROM {t}")] for t in TABLES}
            data["_saved"] = time.time()
            fd, tmp = tempfile.mkstemp(dir=self.home, prefix="manager.json.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w") as f:
                    json.dump(data, f, indent=1)
                os.replace(tmp, self.json_path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise

    def _load_json(self):
        data = json.loads(self.json_path.read_text())
        with self.db:
            for t in TABLES:
                for row in data.get(t, []):
                    cols = ",".join(row)
                    self.db.execute(f"INSERT OR REPLACE INTO {t}({cols}) VALUES({','.join('?' * len(row))})",
                                    list(row.values()))

    def rebuild_from_json(self) -> dict:
        """Wipe the DB and reload it from manager.json."""
        if not self.json_path.exists():
            raise ColdError("manager.json not found")
        with self.db:
            for t in TABLES:
                self.db.execute(f"DELETE FROM {t}")
        self._load_json()
        return {"items": self._count("items"), "meals": self._count("meals")}

    def _count(self, t):
        return self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]

    # ---------- lookups ----------
    def _item(self, key: str):
        r = self.db.execute("SELECT * FROM items WHERE key=?", (key,)).fetchone()
        if not r:
            raise ColdError(f"no item {key!r}")
        return r

    def _meal(self, name: str):
        r = self.db.execute("SELECT * FROM meals WHERE name=?", (name,)).fetchone()
        if not r:
            raise ColdError(f"no meal {name!r}")
        return r

    def _view(self, r) -> dict:
        tags = [t["tag"] for t in self.db.execute("SELECT tag FROM sparklings WHERE key=? ORDER BY tag", (r["key"],))]
        meals = [m["meal"] for m in self.db.execute("SELECT meal FROM meal_items WHERE key=? ORDER BY meal", (r["key"],))]
        kids = self.db.execute("SELECT COUNT(*) FROM items WHERE parent_kind='item' AND parent_ref=?", (r["key"],)).fetchone()[0]
        parent = f"{r['parent_kind']}:{r['parent_ref']}" if r["parent_kind"] else None
        return {"key": r["key"], "journal": r["journal"], "recipe": r["recipe"], "note": r["note"],
                "sparklings": tags, "parent": parent, "meals": meals, "children": kids,
                "file": r["filename"], "size": r["size"], "size_h": human(r["size"]),
                "sha256": r["sha256"], "created": time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created"]))}

    def _new_key(self, journal: str) -> str:
        while True:
            key = f"{journal}-" + "".join(secrets.choice(_ALPHA) for _ in range(8))
            if not self.db.execute("SELECT 1 FROM items WHERE key=?", (key,)).fetchone():
                return key

    # ---------- store ----------
    def store(self, path: str, journal: str, recipe: str, sparklings=(), note: str = "",
              related: str = "", meal: str = "") -> dict:
        journal = _name(journal, "journal")
        recipe = (recipe or "").strip()
        if not recipe:
            raise ColdError("recipe required: what does this dump contain?")
        tags = _tags(sparklings)
        parent_kind = parent_ref = None
        auto_meals = []
        if related:
            if self.db.execute("SELECT 1 FROM items WHERE key=?", (related,)).fetchone():
                parent_kind, parent_ref = "item", related
            elif self.db.execute("SELECT 1 FROM meals WHERE name=?", (related,)).fetchone():
                parent_kind, parent_ref = "meal", related
                auto_meals.append(related)
            else:
                raise ColdError(f"related {related!r} is neither an item key nor a meal")
        if meal:
            _name(meal, "meal")
            auto_meals.append(meal)
        for _ in range(5):  # retry if another process takes the same random key
            key = self._new_key(journal)
            try:
                info = self.shelf.put(Path(path), journal, key)
            except SlotExists:
                continue
            except ShelfError as e:
                raise ColdError(str(e))
            try:
                with self.db:
                    self.db.execute("INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?)",
                                    (key, journal, recipe, note, parent_kind, parent_ref,
                                     info["filename"], info["size"], info["sha256"], time.time()))
                    self.db.executemany("INSERT INTO sparklings VALUES(?,?)", [(key, t) for t in tags])
                    for m in dict.fromkeys(auto_meals):
                        self.db.execute("INSERT OR IGNORE INTO meals VALUES(?,?,?)", (m, "", time.time()))
                        self.db.execute("INSERT OR IGNORE INTO meal_items VALUES(?,?)", (m, key))
                break
            except sqlite3.IntegrityError:
                self.shelf.remove(journal, key)
                continue
            except BaseException:
                self.shelf.remove(journal, key)
                raise
        else:
            raise ColdError("could not allocate a unique key; try again")
        self._dump_json()
        return self._view(self._item(key))

    # ---------- restore ----------
    def restore(self, key: str, location: str, force: bool = False) -> dict:
        r = self._item(key)
        try:
            dest = self.shelf.get(r["journal"], key, r["filename"], location, force)
        except ShelfError as e:
            raise ColdError(str(e))
        return {"key": key, "restored_to": str(dest), "size_h": human(r["size"])}

    def restore_meal(self, meal: str, location: str, include_children: bool = True, force: bool = False) -> dict:
        self._meal(meal)
        keys = self._meal_nodes(meal) if include_children else self._members(meal)
        base = Path(location).expanduser()
        if base.is_file():
            raise ColdError(f"{base} is a file; meal restore needs a directory")
        out = []
        for k in sorted(keys):
            r = self._item(k)
            try:
                dest = self.shelf.get(r["journal"], k, r["filename"], str(base / k) + os.sep, force)
            except ShelfError as e:
                raise ColdError(f"{k}: {e} (restored so far: {[o['key'] for o in out]})")
            out.append({"key": k, "restored_to": str(dest)})
        return {"meal": meal, "count": len(out), "layout": "<location>/<key>/<file>", "items": out}

    # ---------- read ----------
    def info(self, key: str) -> dict:
        return self._view(self._item(key))

    def list_items(self, journal: str = "", sparklings=(), meal: str = "", query: str = "") -> list:
        sql, args = "SELECT * FROM items WHERE 1=1", []
        if journal:
            sql += " AND journal=?"; args.append(journal)
        for t in _tags(sparklings):
            sql += " AND key IN (SELECT key FROM sparklings WHERE tag=?)"; args.append(t)
        if meal:
            sql += " AND key IN (SELECT key FROM meal_items WHERE meal=?)"; args.append(meal)
        if query:
            sql += " AND (recipe LIKE ? OR note LIKE ?)"; args += [f"%{query}%"] * 2
        rows = self.db.execute(sql + " ORDER BY created", args).fetchall()
        return [{k: v for k, v in self._view(r).items() if k in
                 ("key", "journal", "recipe", "sparklings", "parent", "meals", "size_h", "created")} for r in rows]

    def journals(self) -> list:
        rows = self.db.execute("SELECT journal, COUNT(*) n, SUM(size) b FROM items GROUP BY journal ORDER BY journal")
        return [{"journal": r["journal"], "items": r["n"], "bytes": r["b"], "size_h": human(r["b"])} for r in rows]

    def meals(self) -> list:
        out = []
        for m in self.db.execute("SELECT * FROM meals ORDER BY name"):
            nodes = self._meal_nodes(m["name"])
            b = sum(self._item(k)["size"] for k in nodes)
            out.append({"meal": m["name"], "members": len(self._members(m["name"])), "items_total": len(nodes),
                        "bytes": b, "size_h": human(b), "note": m["note"]})
        return out

    def _members(self, meal: str) -> set:
        return {r["key"] for r in self.db.execute("SELECT key FROM meal_items WHERE meal=?", (meal,))}

    def _children(self, key: str) -> list:
        return [r["key"] for r in self.db.execute(
            "SELECT key FROM items WHERE parent_kind='item' AND parent_ref=? ORDER BY created", (key,))]

    def _descendants(self, key: str) -> set:
        seen, stack = set(), [key]
        while stack:
            for c in self._children(stack.pop()):
                if c not in seen:
                    seen.add(c); stack.append(c)
        return seen

    def _meal_nodes(self, meal: str) -> set:
        nodes = set(self._members(meal))
        for k in list(nodes):
            nodes |= self._descendants(k)
        return nodes

    # ---------- graph ----------
    def _node(self, key: str, allowed=None) -> dict:
        r = self._item(key)
        kids = [self._node(c, allowed) for c in self._children(key) if allowed is None or c in allowed]
        sub = r["size"] + sum(k["subtree_bytes"] for k in kids)
        return {"key": key, "journal": r["journal"], "recipe": r["recipe"], "sparklings": self._view(r)["sparklings"],
                "bytes": r["size"], "subtree_bytes": sub, "children": kids}

    def _render(self, n: dict, depth=0) -> list:
        pad = "  " * depth + ("└─ " if depth else "")
        line = f"{pad}{n['key']} [{n['journal']}] {n['recipe']} · {human(n['bytes'])}"
        if n["children"]:
            line += f" (subtree {human(n['subtree_bytes'])})"
        return [line] + [l for c in n["children"] for l in self._render(c, depth + 1)]

    def graph(self, target: str) -> dict:
        """target = meal name or item key. Meal: members + all descendants. Item: ancestors + descendants."""
        if self.db.execute("SELECT 1 FROM meals WHERE name=?", (target,)).fetchone():
            nodes = self._meal_nodes(target)
            roots = [k for k in sorted(nodes, key=lambda k: self._item(k)["created"])
                     if not (self._item(k)["parent_kind"] == "item" and self._item(k)["parent_ref"] in nodes)]
            tree = [self._node(k, nodes) for k in roots]
            total = sum(self._item(k)["size"] for k in nodes)
            by_j = {}
            for k in nodes:
                r = self._item(k); by_j[r["journal"]] = by_j.get(r["journal"], 0) + r["size"]
            text = [f"meal {target}: {len(nodes)} items, {human(total)}"] + [l for t in tree for l in self._render(t)]
            return {"kind": "meal", "name": target, "items": len(nodes), "total_bytes": total,
                    "total_h": human(total), "by_journal": {j: human(b) for j, b in by_j.items()},
                    "tree": tree, "text": "\n".join(text)}
        r = self._item(target)
        chain, cur = [], r
        while cur["parent_kind"] == "item":
            cur = self._item(cur["parent_ref"]); chain.append(cur["key"])
        top = chain[-1] if chain else target
        tree = self._node(top)
        total = tree["subtree_bytes"]
        extra = f"\nroot parent: meal {cur['parent_ref']}" if cur["parent_kind"] == "meal" else ""
        return {"kind": "item", "name": target, "ancestors": chain, "total_bytes": total, "total_h": human(total),
                "tree": tree, "text": f"lineage of {target} (root {top}): {human(total)}\n" + "\n".join(self._render(tree)) + extra}

    # ---------- edit ----------
    def tag(self, key: str, add=(), remove=()) -> dict:
        self._item(key)
        with self.db:
            for t in _tags(add):
                self.db.execute("INSERT OR IGNORE INTO sparklings VALUES(?,?)", (key, t))
            for t in _tags(remove):
                self.db.execute("DELETE FROM sparklings WHERE key=? AND tag=?", (key, t))
        self._dump_json()
        return self.info(key)

    def meal_create(self, name: str, keys=(), note: str = "") -> dict:
        name = _name(name, "meal")
        if self.db.execute("SELECT 1 FROM meals WHERE name=?", (name,)).fetchone():
            raise ColdError(f"meal {name!r} exists; use meal_add")
        for k in keys:
            self._item(k)
        with self.db:
            self.db.execute("INSERT INTO meals VALUES(?,?,?)", (name, note, time.time()))
            self.db.executemany("INSERT OR IGNORE INTO meal_items VALUES(?,?)", [(name, k) for k in keys])
        self._dump_json()
        return {"meal": name, "members": sorted(self._members(name))}

    def meal_add(self, meal: str, keys) -> dict:
        self._meal(meal)
        for k in keys:
            self._item(k)
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO meal_items VALUES(?,?)", [(meal, k) for k in keys])
        self._dump_json()
        return {"meal": meal, "members": sorted(self._members(meal))}

    def meal_remove_item(self, meal: str, key: str) -> dict:
        self._meal(meal)
        it = self._item(key)
        if it["parent_kind"] == "meal" and it["parent_ref"] == meal:
            raise ColdError(f"{key} is a direct child of meal {meal}; cannot detach it from the meal")
        with self.db:
            self.db.execute("DELETE FROM meal_items WHERE meal=? AND key=?", (meal, key))
        self._dump_json()
        return {"meal": meal, "members": sorted(self._members(meal))}

    # ---------- delete ----------
    def delete_item(self, key: str) -> dict:
        r = self._item(key)
        kids = self._children(key)
        if kids:
            raise ColdError(f"blocked: {key} has child items {kids}. Delete them first.")
        meals = [m["meal"] for m in self.db.execute("SELECT meal FROM meal_items WHERE key=?", (key,))]
        if meals:
            raise ColdError(f"blocked: {key} belongs to meals {meals}. Remove it from them first.")
        with self.db:
            self.db.execute("DELETE FROM items WHERE key=?", (key,))
            self.db.execute("DELETE FROM sparklings WHERE key=?", (key,))
        freed = self.shelf.remove(r["journal"], key)
        self._dump_json()
        return {"deleted": key, "freed": human(freed)}

    def delete_meal(self, name: str) -> dict:
        self._meal(name)
        kids = [r["key"] for r in self.db.execute(
            "SELECT key FROM items WHERE parent_kind='meal' AND parent_ref=?", (name,))]
        if kids:
            raise ColdError(f"blocked: meal {name} is parent of items {kids}. Delete them first.")
        with self.db:
            n = self.db.execute("DELETE FROM meal_items WHERE meal=?", (name,)).rowcount
            self.db.execute("DELETE FROM meals WHERE name=?", (name,))
        self._dump_json()
        return {"deleted_meal": name, "released_items": n, "note": "items kept in coldstorage"}

    # ---------- integrity ----------
    def verify(self, key: str = "") -> dict:
        rows = [self._item(key)] if key else self.db.execute("SELECT * FROM items").fetchall()
        bad = {}
        for r in rows:
            p = self.shelf.verify(r["journal"], r["key"], r["filename"], r["size"], r["sha256"])
            if p:
                bad[r["key"]] = p
        return {"checked": len(rows), "ok": not bad, "problems": bad}
