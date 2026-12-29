"""Read a JSON array of [center, site, name] rows on stdin. Dry run unless --apply."""
import json
import re
import secrets
import sys
from collections import Counter

from sqlalchemy import select, text

from app.db import SessionLocal
from app.models import Audit, Community, Task, TaskDoctor, User
from app.security import hash_password


def site_key(center, site):
    return center.removesuffix("中心"), site.replace("中心", "").removesuffix("站")


def enroll(db, rows):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("LOCK TABLE users, task_doctors IN SHARE ROW EXCLUSIVE MODE"))
    sites = {}
    for site in db.scalars(select(Community)):
        if "·" in site.name:
            key = site_key(*site.name.split("·", 1))
            if key in sites:
                raise ValueError("站点名称不唯一")
            sites[key] = site.id
    counts = Counter()
    seen = set()
    users = list(db.scalars(select(User)))
    for index, (center, site, name) in enumerate(rows, 1):
        sid = sites[site_key(center.strip(), site.strip())]
        clean = re.sub(r"\s", "", name)
        if not clean:
            raise ValueError(f"第 {index} 项缺少姓名")
        if (sid, clean) in seen:
            counts["duplicate"] += 1
            continue
        seen.add((sid, clean))
        matches = [u for u in users if re.sub(r"\s", "", u.display_name) == clean]
        local = [u for u in matches if u.community_id == sid]
        if len(local) > 1 or (matches and not local):
            raise ValueError(f"第 {index} 项存在重名或跨站冲突")
        if local:
            user = local[0]
            if user.role == "staff":
                counts["existing"] += 1
                continue
            if user.role != "nurse":
                raise ValueError(f"第 {index} 项角色冲突")
            user.role = "staff"
            counts["promoted"] += 1
        else:
            user = User(community_id=sid, username="staff_" + secrets.token_hex(10),
                        display_name=clean, role="staff",
                        password_hash=hash_password(secrets.token_urlsafe(40)))
            users.append(user)
            db.add(user)
            counts["created"] += 1
        db.flush()
        for tid in db.scalars(select(Task.id).where(Task.community_id == sid, Task.is_shared.is_(False))):
            if not db.get(TaskDoctor, (tid, user.id)):
                db.add(TaskDoctor(task_id=tid, user_id=user.id))
                counts["added_assignments"] += 1
        db.add(Audit(action="enroll_followup_staff", target_id=user.id))
    db.flush()
    return dict(counts)


if __name__ == "__main__":
    with SessionLocal() as session:
        result = enroll(session, json.load(sys.stdin))
        if sys.argv[1:] == ["--apply"]:
            session.commit()
        else:
            session.rollback()
        print(result)
