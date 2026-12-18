"""Pick a stable page of review rows before loading takes, media and discussion."""

from sqlalchemy import func, select, text

from .models import Board, Episode, Shot

# One row per take, or one placeholder if a shot has no video. Match notes
# without multiplying takes by the number of notes/resources. Literal search
# treats characters such as % and _ as part of a shot code.
PAGE = text("""
WITH matches AS MATERIALIZED (
  SELECT s.id AS sid, v.id AS vid, e.number AS ep, s.position, v.number AS take,
         coalesce(v.review, '未回片') AS status, t.priority = '紧急' AS urgent,
         b.shot_id IS NOT NULL AS blocked
  FROM episodes e
  JOIN shots s ON s.board_id=e.board_id
  LEFT JOIN media_versions v ON v.shot_id=s.id AND v.slot='video'
  LEFT JOIN tasks t ON t.version_id=v.id AND t.project_id=e.project_id
  LEFT JOIN accounts a ON a.id=t.owner_id
  LEFT JOIN (SELECT DISTINCT shot_id FROM review_issues WHERE status IN ('待处理','已回应')) b ON s.id=b.shot_id
  WHERE e.project_id=:project AND NOT e.archived AND NOT s.archived
    AND (:board='' OR s.board_id=:board)
    AND (:q='' OR strpos(lower(concat_ws(' ',s.code,s.info->>'动作',s.info->>'台词',
         v.name,v.note,a.name,a.username,t.priority)),lower(:q))>0
      OR (:unassigned AND v.review IN ('待返工','返工中') AND t.owner_id IS NULL)
      OR v.id IN (SELECT version_id FROM review_events
         WHERE strpos(lower(concat_ws(' ',message,owner,reviewer,category,priority)),lower(:q))>0
            OR category=ANY(CAST(:labels AS text[])) OR priority=ANY(CAST(:labels AS text[])))
      OR s.id IN (SELECT sr.shot_id FROM shot_resources sr JOIN resources r ON r.id=sr.resource_id
         WHERE r.project_id=:project AND strpos(lower(concat_ws(' ',r.code,r.name)),lower(:q))>0))
), ranked AS MATERIALIZED (
  SELECT sid,vid,row_number() OVER (ORDER BY
    CASE WHEN urgent AND status IN ('待返工','返工中') THEN 0
         WHEN status='待审核' THEN 1 WHEN status='待复审' THEN 2
         WHEN status='待返工' THEN 3 WHEN status='返工中' THEN 4
         WHEN status='已通过' THEN 5 WHEN status='已重交' THEN 6 ELSE 7 END,
    ep,position,sid,take DESC) - 1 AS n
  FROM matches
  WHERE :state='all' OR status=:state OR (:state='blocked' AND blocked)
     OR (:state='rework' AND status IN ('待返工','返工中'))
), chosen AS (
  SELECT coalesce(min(n) FILTER (WHERE sid=CAST(:focus AS uuid)
                 AND (CAST(:version AS uuid) IS NULL OR vid=CAST(:version AS uuid))) / :size,
                 least(:page, greatest(0,count(*)-1) / :size)) AS page
  FROM ranked
)
SELECT page,
  (SELECT jsonb_object_agg(status,num) FROM (SELECT status,count(*) num FROM matches GROUP BY status) counts) AS counts,
  (SELECT count(*) FROM matches WHERE blocked) AS blocked,
  (SELECT jsonb_agg(jsonb_build_array(sid,vid) ORDER BY n) FROM ranked
   WHERE n>=page*:size AND n<(page+1)*:size) AS entries
FROM chosen
""")


def review_page(db, key, size, page, focus, version, state, board, q, labels):
    chosen, counts, blocked, entries = db.execute(
        PAGE,
        {
            "project": key,
            "size": size,
            "page": page,
            "focus": focus,
            "version": version,
            "state": state,
            "board": board,
            "q": q.strip(),
            "labels": labels.split(",") if labels else [],
            "unassigned": "待接手" in labels.split(",") or q.strip() in "待接手",
        },
    ).one()
    counts = counts or {}
    counts["all"] = sum(counts.values())
    counts["blocked"] = blocked
    counts["rework"] = counts.get("待返工", 0) + counts.get("返工中", 0)
    episodes = db.execute(
        select(Episode.board_id, Episode.number, Board.subtitle)
        .join(Board)
        .where(Episode.project_id == key, ~Episode.archived)
        .order_by(Episode.number)
    )
    return {
        "entries": entries or [],
        "counts": counts,
        "page": chosen,
        "episodes": [{"board": b, "number": n, "title": title} for b, n, title in episodes],
    }


def scenes(db, keys):
    scene = Shot.info["场"].as_string()
    groups = db.execute(
        select(Shot.board_id, Episode.number, scene, func.count())
        .join(Episode, Episode.board_id == Shot.board_id)
        .where(Shot.board_id.in_(keys), ~Shot.archived)
        .group_by(Shot.board_id, Episode.number, scene)
        .order_by(Episode.number, func.min(Shot.position))
    )
    return [{"board": b, "number": n, "scene": s, "count": count} for b, n, s, count in groups]
