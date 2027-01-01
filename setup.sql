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
-- Nested sets. Siblings are ordered by id. r = position in depth-first order, lv = depth (root 0), size = nodes in the subtree.
CREATE TABLE folder_nested (id int PRIMARY KEY, lft int NOT NULL, rgt int NOT NULL, name text NOT NULL);
INSERT INTO folder_nested
WITH RECURSIVE t AS (SELECT id, ARRAY[id] AS p, 0 AS lv FROM folder WHERE parent_id IS NULL
  UNION ALL SELECT f.id, t.p||f.id, t.lv+1 FROM folder f JOIN t ON f.parent_id=t.id),
 o AS (SELECT id, lv, row_number() OVER (ORDER BY p) AS r FROM t),
 s AS (SELECT ancestor AS id, count(*) AS size FROM closure GROUP BY ancestor)
SELECT id, 2*r-1-lv, 2*r-1-lv+2*size-1, name FROM o JOIN s USING (id) JOIN folder USING (id) ORDER BY id;
CREATE INDEX folder_nested_lft ON folder_nested(lft) INCLUDE (rgt, id);
VACUUM (ANALYZE);
