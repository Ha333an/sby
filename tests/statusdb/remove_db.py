import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from sby_status import FileInUseError, SbyStatusDb, remove_db, remove_task_runs


class Task:
    workdir = "workdir"
    name = "task"
    opt_mode = "bmc"


def count_tasks(path):
    db = SbyStatusDb(path, None)
    count = len(db.all_tasks())
    db.con.close()
    return count


with tempfile.TemporaryDirectory() as tmpdir:
    path = Path(tmpdir) / "status.sqlite"

    # unused database: all data is removed
    db = SbyStatusDb(path, Task())
    db.con.close()
    assert count_tasks(path) == 1
    remove_db(path)
    assert count_tasks(path) == 0

    # another process has opened the file, but not used it yet
    con = sqlite3.connect(path)
    remove_db(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE test (id INTEGER)")
    con.close()
    con = sqlite3.connect(path)
    assert con.execute("SELECT count(*) FROM test").fetchone() == (0,)
    con.close()

    # database in use: nothing is removed
    db = SbyStatusDb(path, Task())
    try:
        remove_db(path)
    except FileInUseError:
        pass
    else:
        assert False, "removed a database that is in use"
    db.set_task_status("PASS")
    db.con.close()
    assert count_tasks(path) == 1

    # not a database
    path.write_text("invalid" * 1000)
    remove_db(path)
    assert count_tasks(path) == 0

    # a database of another format is replaced, unless it is in use
    path.unlink()
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE task (id INTEGER, name TEXT)")
    con.execute("INSERT INTO task VALUES (1, 'other')")
    con.commit()
    remove_task_runs(path, "task")
    assert con.execute("SELECT count(*) FROM task").fetchone() == (1,)
    con.close()
    remove_task_runs(path, "task")
    assert count_tasks(path) == 0
