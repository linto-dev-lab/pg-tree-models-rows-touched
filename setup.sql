\set ON_ERROR_STOP 1
-- 10 children per node, 5 levels below the root: 111,111 nodes. Ids are shuffled so that storage order differs from tree order.
CREATE TEMP TABLE n AS
WITH RECURSIVE t(k, pk, lv) AS (
  SELECT 1::bigint, NULL::bigint, 0
  UNION ALL SELECT (t.k-1)*10+1+g, t.k, lv+1 FROM t, generate_series(1,10) g WHERE lv<5)
SELECT k, pk, lv, row_number() OVER (ORDER BY lv>0, md5(k::text))::int AS id FROM t;
CREATE TABLE folder (id int PRIMARY KEY, parent_id int REFERENCES folder(id), name text NOT NULL);
INSERT INTO folder SELECT n.id, p.id, 'folder ' || n.id FROM n LEFT JOIN n p ON p.k=n.pk ORDER BY n.id;
CREATE INDEX folder_parent ON folder(parent_id) INCLUDE (id);
CREATE TABLE lv AS SELECT id, lv FROM n;
CREATE TABLE folder_path (id int PRIMARY KEY, path text COLLATE "C" NOT NULL, name text NOT NULL);
INSERT INTO folder_path
WITH RECURSIVE t AS (SELECT id, id||'/' AS path, name FROM folder WHERE parent_id IS NULL
  UNION ALL SELECT f.id, t.path||f.id||'/', f.name FROM folder f JOIN t ON f.parent_id=t.id)
SELECT * FROM t ORDER BY id;
CREATE INDEX folder_path_path ON folder_path(path);
CREATE TABLE closure (ancestor int NOT NULL, descendant int NOT NULL, depth int NOT NULL, PRIMARY KEY (ancestor, descendant));
INSERT INTO closure
WITH RECURSIVE t AS (SELECT id a, id d, 0 dp FROM folder
  UNION ALL SELECT f.parent_id, t.d, t.dp+1 FROM t JOIN folder f ON f.id=t.a WHERE f.parent_id IS NOT NULL)
SELECT * FROM t;
CREATE INDEX closure_desc ON closure(descendant, ancestor);
VACUUM (ANALYZE);
