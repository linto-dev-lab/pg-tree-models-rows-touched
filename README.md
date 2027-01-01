# How many pages and rows do tree models touch in PostgreSQL?

Compares four ways to store the same tree of 111,111 folders (10 children per folder, 5 levels below the root):

- **adjacency list**: each row keeps its parent id, read with `WITH RECURSIVE`
- **path enumeration**: each row keeps the ids from the root as text, read with a prefix `LIKE`
- **closure table**: one row per ancestor and descendant pair, including itself
- **nested sets** (added for the third run): each row keeps two numbers; a folder's descendants have numbers between them

## What is measured

Counts, not speed: pages touched in shared buffers (`EXPLAIN (ANALYZE, BUFFERS)`) when reading a subtree or the ancestors, and rows written when a folder with 1,111 folders (itself included) moves under another parent. After the move, both copies are rebuilt from the parent ids and compared. It also checks the closure row count of a 1,000-node chain, and what happens when two sessions move two siblings under each other.

## Criteria, written before the published run

- Row counts must be identical in all four jobs.
- Page counts are reported only if all four jobs agree on the order of the models and differ by less than 10% for the same model.
- Mismatch counts after the move must be 0.

## Added after the first run

The first run (`results/53067814612`) used the common delete-and-insert procedure, which also rewrites pairs with ancestors shared by the old and new place. `move_changed_pairs_only` was added afterwards to count only the pairs that really change. The criteria above did not change.

Before the third run, nested sets, the rows written when one folder is added, and a third concurrent case (lock the root row, then check, then move) were added. Same criteria. The locked case counts as working only if all three folders stay reachable from the root in every job.

## What did not meet the criteria

Reading names through the closure table for 1,111 folders: 715 pages in seven jobs and 2,781 in one. The planner's row estimate came from a different sample and it chose a nested loop instead of a hash join. This number is not reported. Every other page count was identical in all eight jobs.

## Run it

`./run.sh > result.json` (Docker and Python 3). On GitHub: run the `measure` workflow.

## What this does not say

- Nothing about latency or throughput. All pages are in memory.
- The parent index covers the id (`INCLUDE (id)`), and the path column uses the `C` collation. Other indexes and collations change the page counts.
- One tree shape. Deeper trees need more closure rows; wider trees need fewer.
- PostgreSQL only.
