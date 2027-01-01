"""Count pages read and rows written by three ways to store a tree in PostgreSQL."""
import json, platform, subprocess, sys, threading

C = "treelab"

def psql(sql, *args):
    r = subprocess.run(["docker", "exec", "-i", C, "psql", "-U", "postgres", "-qAt", "-v", "ON_ERROR_STOP=1", *args],
                       input=sql, capture_output=True, text=True)
    return r.stdout.strip(), r.stderr.strip()

def q(sql):
    out, err = psql(sql)
    if err: sys.exit(err)
    return out

def explain(sql):
    q(sql)  # warm up
    plan = json.loads(q(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}"))[0]["Plan"]
    nodes = []
    def walk(n):
        nodes.append([n["Node Type"], n.get("Index Name") or n.get("Relation Name"), n["Plan Rows"], n["Actual Rows"], n["Actual Loops"]])
        for c in n.get("Plans", []): walk(c)
    walk(plan)
    return {"pages": plan["Shared Hit Blocks"] + plan["Shared Read Blocks"], "rows": plan["Actual Rows"], "nodes": nodes}

def down(x, cols): 
    a, b = ("id", "f.id") if cols == "id" else ("id, name", "f.id, f.name")
    return f"WITH RECURSIVE t AS (SELECT {a} FROM folder WHERE id={x} UNION ALL SELECT {b} FROM folder f JOIN t ON f.parent_id=t.id)"

res = {"env": {"postgres": q("SELECT version()"), "machine": platform.machine()}}
res["table_rows"] = dict(zip(["adjacency", "path", "closure"], map(int, q("SELECT (SELECT count(*) FROM folder),(SELECT count(*) FROM folder_path),(SELECT count(*) FROM closure)").split("|"))))
res["bytes"] = {k: int(q(f"SELECT pg_total_relation_size('{t}')")) for k, t in [("adjacency", "folder"), ("path", "folder_path"), ("closure", "closure")]}

res["subtree"] = {}
for lv in (4, 3, 2, 1):
    x = q(f"SELECT id FROM lv WHERE lv={lv} ORDER BY id LIMIT 1"); p = q(f"SELECT path FROM folder_path WHERE id={x}")
    lo, hi = q(f"SELECT lft, rgt FROM folder_nested WHERE id={x}").split("|")
    names = f"SELECT f.id, f.name FROM closure c JOIN folder f ON f.id=c.descendant WHERE c.ancestor={x}"
    res["subtree"][f"level_{lv}"] = {
        "count": {"adjacency": explain(down(x, "id") + " SELECT count(*) FROM t"),
                  "path": explain(f"SELECT count(*) FROM folder_path WHERE path LIKE '{p}%'"),
                  "closure": explain(f"SELECT count(*) FROM closure WHERE ancestor={x}"),
                  "nested": explain(f"SELECT count(*) FROM folder_nested WHERE lft BETWEEN {lo} AND {hi}")},
        "names": {"adjacency": explain(down(x, "id, name") + " SELECT * FROM t"),
                  "path": explain(f"SELECT id, name FROM folder_path WHERE path LIKE '{p}%'"),
                  "closure": explain(names),
                  "nested": explain(f"SELECT id, name FROM folder_nested WHERE lft BETWEEN {lo} AND {hi}")}}

x = q("SELECT id FROM lv WHERE lv=5 ORDER BY id LIMIT 1"); p = q(f"SELECT path FROM folder_path WHERE id={x}")
res["ancestors"] = {
    "adjacency": explain(f"WITH RECURSIVE t AS (SELECT id, parent_id, name FROM folder WHERE id={x} UNION ALL SELECT f.id, f.parent_id, f.name FROM folder f JOIN t ON f.id=t.parent_id) SELECT * FROM t"),
    "closure": explain(f"SELECT f.id, f.name FROM closure c JOIN folder f ON f.id=c.ancestor WHERE c.descendant={x}")}

lft = q(f"SELECT lft FROM folder_nested WHERE id={x}")
res["ancestors"]["nested"] = explain(f"SELECT id, name FROM folder_nested WHERE lft <= {lft} AND rgt >= {lft}")

# Move one level-2 folder under another level-1 folder, count rows, verify the copies, roll back.
x = q("SELECT id FROM lv WHERE lv=2 ORDER BY id LIMIT 1")
t = q(f"SELECT id FROM lv WHERE lv=1 AND id<>(SELECT parent_id FROM folder WHERE id={x}) ORDER BY id LIMIT 1")
out, err = psql(f"""
BEGIN;
WITH w AS (UPDATE folder SET parent_id={t} WHERE id={x} RETURNING 1) SELECT 'adjacency_updated', count(*) FROM w;
WITH o AS (SELECT path FROM folder_path WHERE id={x}), n AS (SELECT path FROM folder_path WHERE id={t}),
 w AS (UPDATE folder_path f SET path = n.path || substr(f.path, length(o.path) - length('{x}/') + 1) FROM o, n WHERE f.path LIKE o.path || '%' RETURNING 1)
 SELECT 'path_updated', count(*) FROM w;
WITH w AS (DELETE FROM closure c USING closure s, closure a WHERE s.ancestor={x} AND a.descendant={x} AND a.ancestor<>{x}
 AND c.descendant=s.descendant AND c.ancestor=a.ancestor RETURNING 1) SELECT 'closure_deleted', count(*) FROM w;
WITH w AS (INSERT INTO closure SELECT p.ancestor, s.descendant, p.depth+s.depth+1 FROM closure p CROSS JOIN closure s
 WHERE p.descendant={t} AND s.ancestor={x} RETURNING 1) SELECT 'closure_inserted', count(*) FROM w;
WITH RECURSIVE t AS (SELECT id a, id d, 0 dp FROM folder UNION ALL SELECT f.parent_id, t.d, t.dp+1 FROM t JOIN folder f ON f.id=t.a WHERE f.parent_id IS NOT NULL)
 SELECT 'closure_mismatch', (SELECT count(*) FROM (TABLE t EXCEPT TABLE closure) x)+(SELECT count(*) FROM (TABLE closure EXCEPT TABLE t) y);
WITH RECURSIVE t AS (SELECT id, id||'/' AS path FROM folder WHERE parent_id IS NULL UNION ALL SELECT f.id, t.path||f.id||'/' FROM folder f JOIN t ON f.parent_id=t.id)
 SELECT 'path_mismatch', count(*) FROM t JOIN folder_path p USING(id) WHERE p.path<>t.path;
ROLLBACK;""")
if err: sys.exit(err)
res["move"] = {k: int(v) for k, v in (l.split("|") for l in out.splitlines())}

# The same move, but pairs with ancestors shared by the old and new place are left alone (the depth does not change here).
out, err = psql(f"""
BEGIN;
UPDATE folder SET parent_id={t} WHERE id={x};
CREATE TEMP TABLE olda AS SELECT ancestor, depth FROM closure WHERE descendant={x} AND ancestor<>{x};
CREATE TEMP TABLE newa AS SELECT ancestor, depth+1 AS depth FROM closure WHERE descendant={t};
WITH w AS (DELETE FROM closure c USING closure s, (TABLE olda EXCEPT TABLE newa) a WHERE s.ancestor={x}
 AND c.descendant=s.descendant AND c.ancestor=a.ancestor RETURNING 1) SELECT 'closure_deleted', count(*) FROM w;
WITH w AS (INSERT INTO closure SELECT a.ancestor, s.descendant, a.depth+s.depth FROM (TABLE newa EXCEPT TABLE olda) a CROSS JOIN closure s
 WHERE s.ancestor={x} RETURNING 1) SELECT 'closure_inserted', count(*) FROM w;
WITH RECURSIVE t AS (SELECT id a, id d, 0 dp FROM folder UNION ALL SELECT f.parent_id, t.d, t.dp+1 FROM t JOIN folder f ON f.id=t.a WHERE f.parent_id IS NOT NULL)
 SELECT 'closure_mismatch', (SELECT count(*) FROM (TABLE t EXCEPT TABLE closure) x)+(SELECT count(*) FROM (TABLE closure EXCEPT TABLE t) y);
ROLLBACK;""")
if err: sys.exit(err)
res["move_changed_pairs_only"] = {k: int(v) for k, v in (l.split("|") for l in out.splitlines())}

# The same move in nested sets: the folder becomes the last child of the target. Then the numbers are checked against the parent ids.
CHECK = """WITH RECURSIVE t AS (SELECT id a, id d FROM folder UNION ALL SELECT f.parent_id, t.d FROM t JOIN folder f ON f.id=t.a WHERE f.parent_id IS NOT NULL),
 n AS (SELECT a.id a, d.id d FROM folder_nested a JOIN folder_nested d ON d.lft BETWEEN a.lft AND a.rgt)
 SELECT 'nested_mismatch', (SELECT count(*) FROM (TABLE t EXCEPT TABLE n) x)+(SELECT count(*) FROM (TABLE n EXCEPT TABLE t) y);"""
out, err = psql(f"""
BEGIN;
SET LOCAL enable_seqscan=off;
SELECT 'nested_mismatch_before', count(*) FROM folder_nested WHERE rgt<=lft;
CREATE TEMP TABLE m AS SELECT x.lft xl, x.rgt xr, x.rgt-x.lft+1 w, t.rgt tr FROM folder_nested x, folder_nested t WHERE x.id={x} AND t.id={t};
CREATE TEMP TABLE new AS SELECT n.id,
  CASE WHEN n.lft BETWEEN xl AND xr THEN n.lft + CASE WHEN tr>xr THEN tr-1-xr ELSE tr-xl END
       WHEN tr>xr AND n.lft>xr AND n.lft<tr THEN n.lft-w WHEN tr<xl AND n.lft>=tr AND n.lft<xl THEN n.lft+w ELSE n.lft END AS lft,
  CASE WHEN n.lft BETWEEN xl AND xr THEN n.rgt + CASE WHEN tr>xr THEN tr-1-xr ELSE tr-xl END
       WHEN tr>xr AND n.rgt>xr AND n.rgt<tr THEN n.rgt-w WHEN tr<xl AND n.rgt>=tr AND n.rgt<xl THEN n.rgt+w ELSE n.rgt END AS rgt
  FROM folder_nested n, m;
UPDATE folder SET parent_id={t} WHERE id={x};
WITH w AS (UPDATE folder_nested n SET lft=new.lft, rgt=new.rgt FROM new WHERE n.id=new.id AND (n.lft,n.rgt)<>(new.lft,new.rgt) RETURNING 1)
 SELECT 'nested_updated', count(*) FROM w;
ANALYZE folder_nested;
{CHECK}
ROLLBACK;""")
if err: sys.exit(err)
res["move_nested"] = {k: int(v) for k, v in (l.split("|") for l in out.splitlines())}

# Add one folder as the last child of the same level-2 folder: rows written in each model. Nested sets depend on the place, so the mean over all parents is kept too.
res["insert_leaf"] = {"adjacency": 1, "path": 1, "closure": int(q(f"SELECT count(*)+1 FROM closure WHERE descendant={x}")),
    "nested": int(q(f"SELECT count(*)+1 FROM folder_nested WHERE rgt >= (SELECT rgt FROM folder_nested WHERE id={x})")),
    "nested_mean_over_all_parents": float(q("SELECT round(avg(c)+1, 1) FROM (SELECT count(*) OVER (ORDER BY rgt DESC) c FROM folder_nested) z"))}

# A chain of 1,000 nodes.
res["chain_1000"] = {"closure_rows": int(q("WITH RECURSIVE f AS (SELECT g id, nullif(g-1,0) parent_id FROM generate_series(1,1000) g), t AS (SELECT id a, id d FROM f UNION ALL SELECT f.parent_id, t.d FROM t JOIN f ON f.id=t.a WHERE f.parent_id IS NOT NULL) SELECT count(*) FROM t"))}

# Two sessions move two siblings under each other after both checked that no cycle would appear.
q("CREATE TABLE s(id int PRIMARY KEY, parent_id int REFERENCES s(id)); INSERT INTO s VALUES (1,NULL),(2,1),(3,1)")
def move(a, b, iso, lock, errs):
    _, e = psql(f"""BEGIN ISOLATION LEVEL {iso}; {lock}
WITH RECURSIVE t AS (SELECT id FROM s WHERE id={a} UNION ALL SELECT s.id FROM s JOIN t ON s.parent_id=t.id) SELECT 1/(CASE WHEN {b} IN (SELECT id FROM t) THEN 0 ELSE 1 END);
SELECT pg_sleep(2); UPDATE s SET parent_id={b} WHERE id={a}; SELECT pg_sleep(1); COMMIT;""")
    errs.append(e.splitlines()[0] if e else "")
res["concurrent_moves"] = {}
for name, iso, lock in (("READ COMMITTED", "READ COMMITTED", ""), ("SERIALIZABLE", "SERIALIZABLE", ""),
                        ("READ COMMITTED, root row locked first", "READ COMMITTED", "SELECT 1 FROM s WHERE id=1 FOR UPDATE;")):
    q("UPDATE s SET parent_id=1 WHERE id IN (2,3)"); errs = []
    th = [threading.Thread(target=move, args=(*ab, iso, lock, errs)) for ab in ((2, 3), (3, 2))]
    [x.start() for x in th]; [x.join() for x in th]
    res["concurrent_moves"][name] = {"parents": q("SELECT json_object_agg(id, parent_id ORDER BY id) FROM s"), "errors": [e for e in errs if e],
        "reachable_from_root": int(q("WITH RECURSIVE t AS (SELECT id FROM s WHERE parent_id IS NULL UNION ALL SELECT s.id FROM s JOIN t ON s.parent_id=t.id) SELECT count(*) FROM t"))}
print(json.dumps(res, indent=1))
