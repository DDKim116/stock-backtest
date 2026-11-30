import sqlite3

from sbt import fix_exit


def _db(tmp_path):
    p = tmp_path / "app.sqlite3"
    db = sqlite3.connect(p)
    db.execute("""CREATE TABLE at_positions (id INTEGER PRIMARY KEY, code TEXT, name TEXT, qty INTEGER, entry_date TEXT,
                  entry_price REAL, status TEXT, sold_qty INTEGER, sold_amount REAL, exit_date TEXT, exit_price REAL,
                  ret REAL, exit_reason TEXT, updated_at TEXT)""")
    db.execute("CREATE TABLE at_log (id INTEGER PRIMARY KEY, ts TEXT, text TEXT)")
    db.execute("""INSERT INTO at_positions VALUES (7, '200710', '에이디테크놀로지', 286, '2026-10-29', 17940, 'closed',
                  286, 286 * 19735, '2026-10-30', 19735, 10.0, '목표', 'x')""")
    db.commit()
    db.close()
    return p


def _row(p):
    db = sqlite3.connect(p)
    db.row_factory = sqlite3.Row
    r = dict(db.execute("SELECT * FROM at_positions WHERE id = 7").fetchone())
    n = db.execute("SELECT COUNT(*) FROM at_log").fetchone()[0]
    db.close()
    return r, n


ARGS = ["--id", "7", "--fill", "50@19735:2026-10-30", "--fill", "236@15890:2026-11-30", "--reason", "직접"]


def test_preview_does_not_change(tmp_path):
    p = _db(tmp_path)
    assert fix_exit.main(ARGS, db_path=p) == 0
    r, n = _row(p)
    assert r["sold_amount"] == 286 * 19735 and r["exit_reason"] == "목표" and n == 0
    assert not (tmp_path / "backup").exists()


def test_apply_rewrites_and_backs_up(tmp_path):
    p = _db(tmp_path)
    assert fix_exit.main(ARGS + ["--apply"], db_path=p) == 0
    r, n = _row(p)
    amount = 50 * 19735 + 236 * 15890
    assert r["sold_qty"] == 286 and r["sold_amount"] == amount
    assert abs(r["exit_price"] - amount / 286) < 1e-6
    assert abs(r["ret"] - (amount / (17940 * 286) - 1) * 100) < 1e-9
    assert r["exit_date"] == "2026-11-30" and r["exit_reason"] == "직접" and r["status"] == "closed"
    assert n == 1 and len(list((tmp_path / "backup").iterdir())) == 1


def test_qty_mismatch_refused(tmp_path):
    p = _db(tmp_path)
    assert fix_exit.main(["--id", "7", "--fill", "50@19735:2026-10-30", "--apply"], db_path=p) == 1
    assert _row(p)[0]["sold_amount"] == 286 * 19735
