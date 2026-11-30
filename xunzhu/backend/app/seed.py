from __future__ import annotations

import argparse
import logging

from app.db import init_db, session_scope
from app.models import User

logger = logging.getLogger("xunzhu.seed")


def upsert_user(open_id: str, name: str, role: str, grade: str | None, edition: str = "人教版") -> User:
    with session_scope() as db:
        user = db.query(User).filter(User.feishu_open_id == open_id).one_or_none()
        if user is None:
            user = User(
                feishu_open_id=open_id, name=name, role=role, grade=grade, edition=edition
            )
            db.add(user)
            db.flush()
            logger.info("created user %s (%s)", open_id, role)
        else:
            user.name = name
            user.role = role
            user.grade = grade or user.grade
            logger.info("updated user %s", open_id)
        db.flush()
        db.expunge(user)
        return user


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化管理员/演示账号（幂等）")
    parser.add_argument("--admin", default="dev-admin", help="管理员 open_id")
    parser.add_argument("--student", default="dev-student", help="学生 open_id")
    parser.add_argument("--parent", default="dev-parent", help="家长 open_id")
    parser.add_argument("--grade", default="高一")
    parser.add_argument("--edition", default="人教版")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    init_db()
    upsert_user(args.admin, "管理员", "admin", None, args.edition)
    upsert_user(args.student, "小明", "student", args.grade, args.edition)
    upsert_user(args.parent, "小明家长", "parent", None, args.edition)
    print("seed done")


if __name__ == "__main__":
    main()
