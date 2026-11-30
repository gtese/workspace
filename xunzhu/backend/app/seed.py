from __future__ import annotations

import argparse
import getpass
import logging
import sys

from sqlalchemy import func

from app.db import init_db, session_scope
from app.models import User
from app.security import hash_password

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


def _mask(open_id: str) -> str:
    return f"{open_id[:4]}***{open_id[-4:]}" if len(open_id) > 8 else "***"


def list_users() -> None:
    with session_scope() as db:
        rows = db.query(User).order_by(User.id).all()
        for user in rows:
            print(
                f"id={user.id} role={user.role} name={user.name} username={user.username or '-'} "
                f"grade={user.grade} open_id={_mask(user.feishu_open_id)} last_login={user.last_login_at}"
            )


def promote_latest() -> None:
    """把最近一次登录的账号提升为管理员（生产首个管理员引导用）。"""
    with session_scope() as db:
        user = (
            db.query(User)
            .filter(User.status == "active")
            .order_by(User.last_login_at.is_(None), User.last_login_at.desc(), User.id.desc())
            .first()
        )
        if user is None:
            print("没有可提升的用户：请先在飞书中打开应用完成一次登录")
            return
        user.role = "admin"
        db.flush()
        print(f"已提升为管理员：id={user.id} name={user.name} open_id={_mask(user.feishu_open_id)}")


def promote_open_id(open_id: str) -> None:
    with session_scope() as db:
        user = db.query(User).filter(User.feishu_open_id == open_id).one_or_none()
        if user is None:
            print("该 open_id 尚未登录过，无法提升")
            return
        user.role = "admin"
        db.flush()
        print(f"已提升为管理员：id={user.id} open_id={_mask(open_id)}")


def _read_password(prompt: str = "密码: ") -> str:
    """优先从 stdin 读（便于 `printf '%s\n' | docker exec -i ...`），交互时用 getpass。"""
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    line = sys.stdin.readline().rstrip("\n")
    if not line:
        raise SystemExit("未从 stdin 读到密码")
    return line


def create_local_admin(username: str, password: str) -> None:
    username = username.strip()
    if not username:
        raise SystemExit("用户名不能为空")
    with session_scope() as db:
        user = db.query(User).filter(func.lower(User.username) == username.lower()).one_or_none()
        if user is None:
            user = db.query(User).filter(User.feishu_open_id == f"local:{username}").one_or_none()
        if user is None:
            user = User(
                feishu_open_id=f"local:{username}",
                username=username,
                name=username,
                role="admin",
                edition="人教版",
                status="active",
            )
            db.add(user)
        user.username = username
        user.password_hash = hash_password(password)
        user.role = "admin"
        user.status = "active"
        db.flush()
        print(f"管理员就绪：username={username} id={user.id}")


def reset_password(username: str, password: str) -> None:
    with session_scope() as db:
        user = db.query(User).filter(func.lower(User.username) == username.lower()).one_or_none()
        if user is None:
            raise SystemExit("用户名不存在")
        user.password_hash = hash_password(password)
        db.flush()
        print(f"密码已重置：username={username} id={user.id}")


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化/提升账号（幂等）")
    parser.add_argument("--admin", help="直接创建或指定管理员 open_id")
    parser.add_argument("--student", default="dev-student", help="演示学生 open_id")
    parser.add_argument("--parent", default="dev-parent", help="演示家长 open_id")
    parser.add_argument("--grade", default="高一")
    parser.add_argument("--edition", default="人教版")
    parser.add_argument("--list-users", action="store_true", help="列出账号与脱敏 open_id")
    parser.add_argument("--promote-latest", action="store_true", help="把最近登录的账号提升为管理员")
    parser.add_argument("--create-admin", metavar="USERNAME", help="创建/更新本地管理员（密码从 stdin 读）")
    parser.add_argument("--reset-password", metavar="USERNAME", help="重置密码（密码从 stdin 读）")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    init_db()
    if args.list_users:
        list_users()
        return
    if args.promote_latest:
        promote_latest()
        return
    if args.create_admin:
        create_local_admin(args.create_admin, _read_password())
        return
    if args.reset_password:
        reset_password(args.reset_password, _read_password())
        return
    if args.admin:
        upsert_user(args.admin, "管理员", "admin", None, args.edition)
        promote_open_id(args.admin)
        return
    upsert_user("dev-admin", "管理员", "admin", None, args.edition)
    upsert_user(args.student, "小明", "student", args.grade, args.edition)
    upsert_user(args.parent, "小明家长", "parent", None, args.edition)
    print("seed done")


if __name__ == "__main__":
    main()
