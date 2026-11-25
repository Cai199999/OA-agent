"""组织通讯录（只读演示数据）。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DirectoryEntry:
    actor_id: str
    name: str
    project_id: str
    project_name: str
    dept_id: str
    position: str
    approver_actor_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "actorId": self.actor_id,
            "name": self.name,
            "projectId": self.project_id,
            "projectName": self.project_name,
            "deptId": self.dept_id,
            "position": self.position,
            "approverActorId": self.approver_actor_id,
        }


_ENTRIES = [
    DirectoryEntry(
        "30010", "张经理", "P-3", "3号楼", "物业综合部", "项目经理", "30014"
    ),
    DirectoryEntry(
        "30011", "李主管", "P-3", "3号楼", "物业综合部", "综合主管", "30010"
    ),
    DirectoryEntry("30012", "王工", "P-3", "3号楼", "工程部", "工程主管", "30010"),
    DirectoryEntry("30013", "赵客服", "P-4", "4号楼", "客服部", "客服主管", "30014"),
    DirectoryEntry("30014", "陈总", "P-3", "3号楼", "区域管理部", "区域负责人", None),
]


class DirectoryService:
    def query(self, text: str | None = None) -> list[dict]:
        if not text:
            return [entry.to_dict() for entry in _ENTRIES]
        keyword = text.strip()
        matched = [
            entry
            for entry in _ENTRIES
            if keyword in entry.name
            or keyword in entry.project_name
            or keyword in entry.project_id
            or keyword in entry.dept_id
            or keyword in entry.position
        ]
        return [entry.to_dict() for entry in matched]

    def project_manager(self, project_id: str) -> dict | None:
        entry = next(
            (
                item
                for item in _ENTRIES
                if item.project_id == project_id and item.position == "项目经理"
            ),
            None,
        )
        return entry.to_dict() if entry else None
