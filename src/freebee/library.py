"""Private derived search index, editable task review and portable exports."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import threading
import uuid

from .storage import source_revision
from .history import empty_history, append_version, purge_versions, metadata, version


def segments(entry):
    return (entry.get("transcript") or {}).get("segments", [])


class Index:
    def __init__(self, path: Path, vault=None):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.vault = vault
        self.db = sqlite3.connect(":memory:" if vault else path, check_same_thread=False)
        if vault and vault.exists("search"):
            self.db.deserialize(vault.read("search"))
        if not vault: path.chmod(0o600)
        self.lock = threading.RLock()
        self.db.executescript("""
        CREATE VIRTUAL TABLE IF NOT EXISTS notes USING fts5(id UNINDEXED,title,summary,transcript);
        CREATE TABLE IF NOT EXISTS tasks(
          id TEXT PRIMARY KEY, entry_id TEXT, text TEXT, approved INTEGER DEFAULT 0,
          due TEXT, source_start REAL DEFAULT 0, user_edited INTEGER DEFAULT 0, dismissed INTEGER DEFAULT 0);
        """)
        if "user_edited" not in {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}:
            self.db.execute("ALTER TABLE tasks ADD COLUMN user_edited INTEGER DEFAULT 0")
        if "dismissed" not in {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}:
            self.db.execute("ALTER TABLE tasks ADD COLUMN dismissed INTEGER DEFAULT 0")
        self.db.execute("PRAGMA secure_delete=ON")
        if vault:
            self.db.execute("PRAGMA temp_store=MEMORY")
            self.db.execute("PRAGMA journal_mode=MEMORY")
        self.db.execute("CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, revision TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS source_clocks(id TEXT PRIMARY KEY, revision TEXT)")
        if "source_time_revision" not in {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}:
            self.db.execute("ALTER TABLE tasks ADD COLUMN source_time_revision TEXT DEFAULT ''")
        if "source_revision" not in {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}:
            self.db.execute("ALTER TABLE tasks ADD COLUMN source_revision TEXT DEFAULT ''")
        if "task_epoch" not in {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}:
            self.db.execute("ALTER TABLE tasks ADD COLUMN task_epoch TEXT DEFAULT ''")
        self.db.execute("CREATE TABLE IF NOT EXISTS owner_history(id INTEGER PRIMARY KEY CHECK(id=1), document TEXT NOT NULL)")
        self.db.row_factory = sqlite3.Row
        with self._transaction():
            for task in self.db.execute('SELECT * FROM tasks').fetchall():
                self._archive_task(dict(task), reason='migration-baseline')
            self.persist()

    def persist(self):
        if self.vault:
            # FTS pending segments must be committed before serialize. The outer
            # transaction restores the previous RAM image if encryption fails.
            self.db.commit()
            self.vault.write("search", self.db.serialize())

    @contextmanager
    def _transaction(self):
        with self.lock:
            previous = self.db.serialize() if self.vault else None
            try:
                with self.db:
                    yield
            except Exception:
                if previous is not None: self.db.deserialize(previous)
                raise

    def _history(self):
        row = self.db.execute('SELECT document FROM owner_history WHERE id=1').fetchone()
        return json.loads(row[0]) if row else empty_history()

    def _save_history(self, history):
        # The optional plaintext index is a legacy import surface, not an owner
        # history store. Production history requires the encrypted vault.
        if self.vault:
            self.db.execute('INSERT OR REPLACE INTO owner_history VALUES(1,?)', (json.dumps(history),))

    def _archive_task(self, task, reason='changed'):
        if not self.vault: return
        history = self._history()
        append_version(history, task['entry_id'], 'task', task, subject_id=task['id'],
                       source_revision=task.get('source_revision', ''),
                       actor='owner' if task.get('user_edited') else 'processor', reason=reason)
        self._save_history(history)

    def history_list(self, recording_id, kind=None):
        with self.lock:
            return metadata(self._history(), recording_id, kind)

    def history_get(self, recording_id, version_id):
        with self.lock:
            return version(self._history(), recording_id, version_id)

    def reconcile(self,entries):
        """The encrypted catalog is authoritative after a crash between snapshots."""
        with self._transaction():
            self.db.execute("DELETE FROM notes")
            self.db.execute("DELETE FROM sources")
            self.db.execute("DELETE FROM source_clocks")
            for entry in entries:
                self.db.execute("INSERT INTO sources VALUES(?,?)",(entry["id"],entry.get("revision","")))
                self.db.execute("INSERT INTO source_clocks VALUES(?,?)",(entry["id"],source_revision(entry)))
                self.db.execute("INSERT INTO notes VALUES(?,?,?,?)",(entry["id"],entry.get("title") or "Untitled recording",
                    "" if entry.get("summary_stale") else entry.get("summary") or "", " ".join(s["text"] for s in segments(entry))))
            self.db.execute("DELETE FROM tasks WHERE entry_id NOT IN (SELECT id FROM sources)")
            history = self._history()
            live = {row[0] for row in self.db.execute('SELECT id FROM sources')}
            for identity in list(history['references']):
                if identity not in live: purge_versions(history, identity)
            self._save_history(history)
            self.persist()

    def sync(self, entry):
        with self._transaction():
            self.db.execute("DELETE FROM notes WHERE id=?", (entry["id"],))
            if entry.get("status") == "deleted":
                self.db.execute("DELETE FROM sources WHERE id=?", (entry["id"],))
                self.db.execute("DELETE FROM source_clocks WHERE id=?", (entry["id"],))
                self.db.execute("DELETE FROM tasks WHERE entry_id=?", (entry["id"],))
                history = self._history()
                purge_versions(history, entry['id'])
                self._save_history(history)
                self.persist()
                return
            self.db.execute("INSERT OR REPLACE INTO sources VALUES(?,?)", (entry["id"],entry.get("revision", "")))
            self.db.execute("INSERT OR REPLACE INTO source_clocks VALUES(?,?)", (entry["id"],source_revision(entry)))
            self.db.execute("INSERT INTO notes VALUES(?,?,?,?)", (
                entry["id"], entry.get("title") or "Untitled recording",
                ("" if entry.get("summary_stale") else entry.get("summary") or ""), " ".join(s["text"] for s in segments(entry))))
            self.persist()

    def indexed_revision(self, id):
        with self.lock:
            row=self.db.execute('SELECT revision FROM sources WHERE id=?',(id,)).fetchone()
            return row[0] if row else None

    def task_record(self, id):
        with self.lock:
            row=self.db.execute('SELECT * FROM tasks WHERE id=?',(id,)).fetchone()
            return dict(row) if row else None

    def search(self, query, limit=20):
        terms = re.findall(r"\w+", query, flags=re.UNICODE)[:20]
        if not terms:
            return []
        match = " AND ".join('"' + t.replace('"', '""') + '"*' for t in terms)
        with self.lock:
            rows = self.db.execute(
                "SELECT id,title,snippet(notes,3,'','', ' … ',24) AS excerpt "
                "FROM notes WHERE notes MATCH ? ORDER BY rank LIMIT ?",
                (match, max(1, min(int(limit), 50)))).fetchall()
        return [dict(r) for r in rows]

    def propose(self, entry_id, proposals, source_segments):
        """Keep reviewed tasks when processing repeats; new proposals start unapproved."""
        with self._transaction():
            self.db.execute("DELETE FROM tasks WHERE entry_id=? AND approved=0 AND user_edited=0", (entry_id,))
            existing = {r[0] for r in self.db.execute("SELECT text FROM tasks WHERE entry_id=?", (entry_id,))}
            for text in proposals[:30]:
                text = str(text).strip()[:2000]
                if not text or text in existing:
                    continue
                words = set(re.findall(r"\w+", text.lower()))
                best = max(source_segments, key=lambda s: len(words & set(re.findall(r"\w+", s["text"].lower()))), default={})
                source=self.db.execute("SELECT revision FROM sources WHERE id=?",(entry_id,)).fetchone()
                clock=self.db.execute("SELECT revision FROM source_clocks WHERE id=?",(entry_id,)).fetchone()
                self.db.execute("INSERT INTO tasks(id,entry_id,text,source_start,source_revision,source_time_revision) VALUES(?,?,?,?,?,?)",
                                (str(uuid.uuid4()), entry_id, text, best.get("start", 0),source[0] if source else "",clock[0] if clock and best else ""))
                existing.add(text)
            for task in self.db.execute('SELECT * FROM tasks WHERE entry_id=?', (entry_id,)).fetchall():
                self._archive_task(dict(task), reason='proposed')
            self.persist()

    def tasks(self, entry_id=None, approved_only=False):
        sql, params = "SELECT * FROM tasks WHERE dismissed=0", []
        if entry_id:
            sql += " AND entry_id=?"; params.append(entry_id)
        if approved_only:
            sql += " AND approved=1"
        with self.lock:
            rows=[dict(r) for r in self.db.execute(sql + " ORDER BY rowid", params)]
            for task in rows:
                source=self.db.execute("SELECT revision FROM sources WHERE id=?",(task["entry_id"],)).fetchone()
                task["current_source_revision"]=source[0] if source else ""
                task["source_changed"]=bool(source and task["source_revision"]!=source[0])
                if task["source_changed"]:
                    task["previously_approved"]=task["approved"];task["approved"]=0
            return [t for t in rows if not approved_only or t["approved"]]

    def dismiss(self,task_id,dismissed):
        if not isinstance(dismissed,bool):raise ValueError("Explicit dismissal required")
        with self._transaction():
            task = self.db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
            if task is None: raise KeyError(task_id)
            if task['dismissed'] == int(dismissed) and task['user_edited']: return
            self.db.execute("UPDATE tasks SET dismissed=?,user_edited=1,task_epoch=? WHERE id=?",(int(dismissed),str(uuid.uuid4()),task_id))
            self._archive_task(dict(self.db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()), reason='dismissed' if dismissed else 'restored')
            self.persist()

    def review(self, task_id, text, approved, due=None, expected_revision=None):
        text = str(text).strip()
        if not text or len(text) > 2000 or not isinstance(approved, bool):
            raise ValueError("Task needs text and an explicit approval choice")
        if due:
            due = datetime.fromisoformat(due.replace("Z", "+00:00"))
            if due.tzinfo is None:
                raise ValueError("Due time must include a timezone")
            due = due.astimezone(timezone.utc).isoformat()
        with self._transaction():
            if expected_revision is not None:
                current=self.db.execute("SELECT sources.revision FROM sources JOIN tasks ON tasks.entry_id=sources.id WHERE tasks.id=?",(task_id,)).fetchone()
                if not current or current[0]!=expected_revision:raise ValueError("Source changed; review this task again")
            task = self.db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
            if task is None: raise KeyError(task_id)
            source = self.db.execute('SELECT revision FROM sources WHERE id=?', (task['entry_id'],)).fetchone()
            current = source[0] if source else ''
            if (task['text'], task['approved'], task['due'], task['user_edited'], task['source_revision']) == (text, int(approved), due, 1, current): return
            self.db.execute("UPDATE tasks SET text=?,approved=?,due=?,user_edited=1,source_revision=?,task_epoch=? WHERE id=?",
                            (text, int(approved), due, current, str(uuid.uuid4()), task_id))
            self._archive_task(dict(self.db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()), reason='reviewed')
            self.persist()


def task_source_time(task):
    return f"at {task['source_start']:.1f}s" if task.get("source_timing_available", False) else "source timing unavailable"


def markdown(entry, tasks):
    out = ["# " + (entry.get("title") or "Recording"), "", entry.get("summary") or "", "", "## Tasks", ""]
    for task in tasks:
        out.append(f"- [{'x' if task['approved'] else ' '}] {task['text']} "
                   f"({'reviewed' if task['approved'] else 'draft'}; {task_source_time(task)})")
    out += ["", "## Transcript", ""]
    for s in segments(entry):
        prefix = f"[{s['start']:.1f}–{s['end']:.1f}s] " if (entry.get("transcript") or {}).get("audio_timeline")=="retained-framed-audio" else ""
        out.append(prefix + s["text"])
    out += ["", f"Source recording: {entry['id']}", ""]
    return "\n".join(out)


def calendar(tasks):
    def esc(text):
        return text.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;").replace("\r", "")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//FreeBee//Reviewed tasks//EN", "CALSCALE:GREGORIAN"]
    for t in tasks:
        if not t["approved"] or not t.get("due"):
            continue
        start = datetime.fromisoformat(t["due"].replace("Z", "+00:00")).astimezone(timezone.utc)
        fmt = lambda dt: dt.strftime("%Y%m%dT%H%M%SZ")
        lines += ["BEGIN:VEVENT", f"UID:{t['id']}@freebee.local", "DTSTAMP:" + fmt(datetime.now(timezone.utc)),
                  "DTSTART:" + fmt(start), "DTEND:" + fmt(start + timedelta(minutes=30)),
                  "SUMMARY:" + esc(t["text"]),
                  "DESCRIPTION:" + esc(f"Reviewed FreeBee task. Source {t['entry_id']}; {task_source_time(t)}"),
                  "END:VEVENT"]
    lines += ["END:VCALENDAR"]
    folded = []
    for line in lines:
        current = ""
        for char in line:
            if len((current + char).encode()) > 74:
                folded.append(current); current = " "
            current += char
        folded.append(current)
    return "\r\n".join(folded) + "\r\n"
