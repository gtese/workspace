"""把纪要同步成飞书云文档，并转交给员工本人。

- 支持个人云盘（默认）与组织目录（feishu_doc_owner_mode=org + feishu_org_folder_token）；
- 支持对已存在的文档做内容哈希比对，人工修改过则返回 None（由上层提示冲突，禁止静默覆盖）；
- 提供替换内容与删除文档能力（删除录音时清理下游副本）。
"""

from __future__ import annotations

import hashlib
import logging

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)
BASE = "https://open.feishu.cn/open-apis"


def _text(s: str) -> dict:
    return {"text_run": {"content": s}}


def _heading(s: str, level: int = 1) -> dict:
    key = "heading1" if level == 1 else "heading2"
    return {"block_type": 3 + (0 if level == 1 else 1), key: {"elements": [_text(s)], "style": {}}}


def _para(s: str) -> dict:
    return {"block_type": 2, "text": {"elements": [_text(s)], "style": {}}}


def _bullet(s: str) -> dict:
    return {"block_type": 12, "bullet": {"elements": [_text(s)], "style": {}}}


def _blocks_content(summary: dict, share_url: str, warning: str = "") -> list[str]:
    """文档中会写入的全部纯文本（顺序固定），用于内容哈希比对。"""
    out: list[str] = []
    if warning:
        out += ["录音完整性提示", warning]
    if summary.get("summary"):
        out += ["摘要", str(summary["summary"])]
    if summary.get("key_points"):
        out += ["要点"] + [str(x) for x in summary["key_points"]]
    if summary.get("decisions"):
        out += ["结论 / 决策"] + [str(x) for x in summary["decisions"]]
    if summary.get("todos"):
        out.append("待办")
        for t in summary["todos"]:
            who = f"{t.get('owner')} " if t.get("owner") else ""
            due = f"（{t.get('due')}）" if t.get("due") else ""
            out.append(f"{who}{t.get('item')}{due}")
    if summary.get("risks"):
        out += ["风险"] + [str(x) for x in summary["risks"]]
    out += ["在线查看", share_url]
    return out


def _blocks(summary: dict, share_url: str, warning: str = "") -> list[dict]:
    blocks: list[dict] = []
    if warning:
        blocks += [_heading("录音完整性提示"), _para(warning)]
    if summary.get("summary"):
        blocks += [_heading("摘要"), _para(summary["summary"])]
    if summary.get("key_points"):
        blocks.append(_heading("要点"))
        blocks += [_bullet(x) for x in summary["key_points"]]
    if summary.get("decisions"):
        blocks.append(_heading("结论 / 决策"))
        blocks += [_bullet(x) for x in summary["decisions"]]
    if summary.get("todos"):
        blocks.append(_heading("待办"))
        for t in summary["todos"]:
            who = f"{t.get('owner')} " if t.get("owner") else ""
            due = f"（{t.get('due')}）" if t.get("due") else ""
            blocks.append(_bullet(f"{who}{t.get('item')}{due}"))
    if summary.get("risks"):
        blocks.append(_heading("风险"))
        blocks += [_bullet(x) for x in summary["risks"]]
    blocks += [_heading("在线查看"), _para(share_url)]
    return blocks


def summary_doc_hash(summary: dict, share_url: str, warning: str = "") -> str:
    raw = "\n".join(_blocks_content(summary, share_url, warning))
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _extract_block_text(block: dict) -> str:
    for key in ("text", "heading1", "heading2", "bullet", "ordered", "code", "quote"):
        body = block.get(key)
        if isinstance(body, dict):
            parts = []
            for el in body.get("elements") or []:
                run = el.get("text_run") if isinstance(el, dict) else None
                if isinstance(run, dict):
                    parts.append(str(run.get("content") or ""))
            if parts:
                return "".join(parts)
    return ""


class FeishuDocClient:
    def __init__(self) -> None:
        s = get_settings()
        self.app_id = s.feishu_app_id
        self.app_secret = s.feishu_app_secret

    def _token(self) -> str:
        r = httpx.post(
            f"{BASE}/auth/v3/tenant_access_token/internal",
            json={"app_id": self.app_id, "app_secret": self.app_secret},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        if data.get("code") != 0:
            raise RuntimeError(f"tenant token 失败: {data.get('msg')}")
        return data["tenant_access_token"]

    def create_user_folder(self, open_id: str, name: str = "AI录音") -> str:
        """在员工云盘创建「AI录音」文件夹（转交拥有者，应用保留可编辑）。"""
        token = self._token()
        h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        r = httpx.post(
            f"{BASE}/drive/v1/files/create_folder",
            headers=h,
            json={"name": name, "folder_token": ""},
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
        if data.get("code") != 0:
            raise RuntimeError(f"创建文件夹失败: {data.get('msg')}")
        folder = data["data"]["token"]
        httpx.post(
            f"{BASE}/drive/v1/permissions/{folder}/members?type=folder",
            headers=h,
            json={"member_type": "openid", "member_id": open_id, "perm": "full_access"},
            timeout=20,
        )
        httpx.post(
            f"{BASE}/drive/v1/permissions/{folder}/members/transfer_owner?type=folder",
            headers=h,
            json={
                "member_type": "openid",
                "member_id": open_id,
                "old_owner_perm": "full_access",
                "remove_old_owner": False,
                "stay_put": True,
            },
            timeout=20,
        )
        return folder

    def folder_children(self, folder_token: str) -> list[dict] | None:
        """列出目录内容；目录不可用时返回 None（含被删除/回收站）。"""
        if not folder_token:
            return None
        try:
            r = httpx.get(
                f"{BASE}/drive/v1/files",
                headers={"Authorization": f"Bearer {self._token()}"},
                params={"folder_token": folder_token, "page_size": 200},
                timeout=15,
            )
            data = r.json()
        except Exception:  # noqa: BLE001
            log.warning("列出「AI录音」目录失败: %s", folder_token, exc_info=True)
            return None
        if data.get("code") != 0:
            log.warning(
                "「AI录音」目录不可用: %s -> %s %s",
                folder_token, data.get("code"), data.get("msg"),
            )
            return None
        return data.get("data", {}).get("files", [])

    def folder_alive(self, folder_token: str) -> bool:
        """目录 token 是否仍然可用（被删除/移入回收站会返回非 0）。"""
        return self.folder_children(folder_token) is not None

    def move_doc(self, doc_token: str, folder_token: str) -> bool:
        """把文档移动到指定目录（应用身份，文档仍归应用或有 edt 权限时可用）。"""
        if not folder_token:
            return False
        r = httpx.post(
            f"{BASE}/drive/v1/files/{doc_token}/move",
            headers={"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"},
            json={"type": "docx", "folder_token": folder_token},
            timeout=20,
        )
        data = r.json()
        if data.get("code") != 0:
            log.warning(
                "移动文档 %s 到 %s 失败: %s %s",
                doc_token, folder_token, data.get("code"), data.get("msg"),
            )
            return False
        return True

    def _blocks(self, doc: str, h: dict) -> list[dict]:
        items: list[dict] = []
        page_token = ""
        for _ in range(20):
            params = {"page_size": 500}
            if page_token:
                params["page_token"] = page_token
            r = httpx.get(
                f"{BASE}/docx/v1/documents/{doc}/blocks",
                headers=h,
                params=params,
                timeout=20,
            )
            data = r.json()
            if data.get("code") != 0:
                raise RuntimeError(f"读取文档块失败: {data.get('msg')}")
            payload = data.get("data", {})
            items.extend(payload.get("items") or [])
            if not payload.get("has_more"):
                break
            page_token = payload.get("page_token") or ""
        return items

    def doc_text_hash(self, doc_id: str) -> str | None:
        """读取远端文档当前文本哈希；读取失败返回 None（上层按冲突处理，避免覆盖）。"""
        try:
            h = {"Authorization": f"Bearer {self._token()}"}
            blocks = self._blocks(doc_id, h)
            lines = [t for t in (_extract_block_text(b) for b in blocks) if t]
            return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:32]
        except Exception:  # noqa: BLE001
            log.exception("读取飞书文档哈希失败 %s", doc_id)
            return None

    def replace_minutes_doc(
        self, doc_id: str, title: str, summary: dict, share_url: str, warning: str = ""
    ) -> dict:
        """在确认远端未被修改后，替换文档正文（保留同一篇文档）。"""
        h = {"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"}
        blocks = self._blocks(doc_id, h)
        children = [b for b in blocks if b.get("parent_id") == doc_id]
        if children:
            r = httpx.delete(
                f"{BASE}/docx/v1/documents/{doc_id}/blocks/{doc_id}/children/batch_delete",
                headers=h,
                params={"document_revision_id": -1},
                json={"start_index": 0, "end_index": len(children)},
                timeout=20,
            )
            data = r.json()
            if data.get("code") != 0:
                raise RuntimeError(f"清空旧文档块失败: {data.get('msg')}")
        r = httpx.post(
            f"{BASE}/docx/v1/documents/{doc_id}/blocks/{doc_id}/children",
            headers=h,
            json={"children": _blocks(summary, share_url, warning), "index": 0},
            timeout=30,
        )
        data = r.json()
        if data.get("code") != 0:
            raise RuntimeError(f"写入文档失败: {data.get('msg')}")
        return {"updated": True}

    def delete_file(self, token: str, file_type: str = "docx") -> bool:
        """删除云文档（删除录音时清理下游副本，失败仅记录）。"""
        try:
            r = httpx.delete(
                f"{BASE}/drive/v1/files/{token}",
                headers={"Authorization": f"Bearer {self._token()}"},
                params={"type": file_type},
                timeout=20,
            )
            data = r.json()
            if data.get("code") != 0:
                log.warning("删除飞书文件 %s 失败: %s %s", token, data.get("code"), data.get("msg"))
                return False
            return True
        except Exception:  # noqa: BLE001
            log.exception("删除飞书文件异常 %s", token)
            return False

    def _meta_url(self, doc: str, h: dict) -> str:
        url = f"https://feishu.cn/docx/{doc}"
        try:
            meta = httpx.post(
                f"{BASE}/drive/v1/metas/batch_query",
                headers=h,
                json={"request_docs": [{"doc_token": doc, "doc_type": "docx"}], "with_url": True},
                timeout=20,
            ).json()
            url = meta["data"]["metas"][0].get("url") or url
        except Exception:  # noqa: BLE001
            log.warning("取文档 URL 失败，使用默认链接")
        return url

    def create_minutes_doc(
        self,
        title: str,
        summary: dict,
        share_url: str,
        open_id: str,
        folder_token: str = "",
        owner_mode: str = "personal",
        warning: str = "",
    ) -> dict:
        settings = get_settings()
        h = {"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"}
        org_mode = owner_mode == "org" and bool(settings.feishu_org_folder_token)
        create_body: dict = {"title": title}
        if org_mode:
            create_body["folder_token"] = settings.feishu_org_folder_token

        r = httpx.post(f"{BASE}/docx/v1/documents", headers=h, json=create_body, timeout=20)
        r.raise_for_status()
        data = r.json()
        if data.get("code") != 0:
            raise RuntimeError(f"创建文档失败: {data.get('msg')}")
        doc = data["data"]["document"]["document_id"]

        r = httpx.post(
            f"{BASE}/docx/v1/documents/{doc}/blocks/{doc}/children",
            headers=h,
            json={"children": _blocks(summary, share_url, warning), "index": 0},
            timeout=30,
        )
        r.raise_for_status()
        if r.json().get("code") != 0:
            raise RuntimeError(f"写入文档失败: {r.json().get('msg')}")

        moved = False
        if org_mode:
            moved = True
        elif folder_token:
            # 先移动到员工云盘的「AI录音」目录（此时文档仍归应用，移动权限足够）
            m = httpx.post(
                f"{BASE}/drive/v1/files/{doc}/move",
                headers=h,
                json={"type": "docx", "folder_token": folder_token},
                timeout=20,
            )
            moved = m.json().get("code") == 0
            if not moved:
                log.warning("移动到 AI录音 目录失败: %s", m.text[:200])

        # 交给员工本人（个人模式转移拥有者；组织模式仅授予编辑权限，文档留在组织）
        try:
            httpx.post(
                f"{BASE}/drive/v1/permissions/{doc}/members?type=docx",
                headers=h,
                json={"member_type": "openid", "member_id": open_id, "perm": "full_access"},
                timeout=20,
            )
            if not org_mode:
                httpx.post(
                    f"{BASE}/drive/v1/permissions/{doc}/members/transfer_owner?type=docx",
                    headers=h,
                    json={
                        "member_type": "openid",
                        "member_id": open_id,
                        "old_owner_perm": "full_access",
                        "remove_old_owner": False,
                        "stay_put": moved or not folder_token,
                    },
                    timeout=20,
                )
        except Exception:  # noqa: BLE001
            log.exception("文档转交失败（保留在应用空间）")

        url = self._meta_url(doc, h)
        return {"document_id": doc, "url": url, "folder_ok": moved, "owner_mode": "org" if org_mode else "personal"}
