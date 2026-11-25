"""OA 本地身份与组织绑定。

底座只传 actorId；OA 用本地绑定派生员工、项目、审批人、业务角色。
不信任 X-Actor-Roles。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from flow_agent.domain.common.enums import SecurityLevel
from flow_agent.domain.leave.schema import EmployeeBinding
from flow_agent.persistence.db import get_session_factory
from flow_agent.persistence.models import UserBinding

_DEFAULTS = [
    {
        "actor_id": "10001",
        "employee_no": "E0001",
        "display_name": "系统管理员",
        "dept_id": "综合管理部",
        "project_id": "P-3",
        "position_id": "系统管理员",
        "approver_actor_id": "30010",
        "dept_head_actor_id": "30011",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "SECRET",
        "business_roles": ["ADMIN", "OA_ADMIN"],
    },
    {
        "actor_id": "10002",
        "employee_no": "E1002",
        "display_name": "物业普通员工",
        "dept_id": "客服部",
        "project_id": "P-3",
        "position_id": "客服专员",
        "approver_actor_id": "20002",
        "dept_head_actor_id": "30011",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "INTERNAL",
        "business_roles": ["PROPERTY_STAFF", "OA_APPLICANT"],
    },
    {
        "actor_id": "10003",
        "employee_no": "E1003",
        "display_name": "租户",
        "dept_id": "客服部",
        "project_id": "P-3",
        "position_id": "租户",
        "approver_actor_id": "30010",
        "dept_head_actor_id": "30011",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "PUBLIC",
        "business_roles": ["TENANT", "OA_APPLICANT"],
    },
    {
        "actor_id": "10004",
        "employee_no": "E1004",
        "display_name": "物业普通员工B",
        "dept_id": "客服部",
        "project_id": "P-3",
        "position_id": "客服专员",
        "approver_actor_id": "20002",
        "dept_head_actor_id": "30011",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "INTERNAL",
        "business_roles": ["PROPERTY_STAFF", "OA_APPLICANT"],
    },
    {
        "actor_id": "10005",
        "employee_no": "E1005",
        "display_name": "租户B",
        "dept_id": "客服部",
        "project_id": "P-3",
        "position_id": "租户",
        "approver_actor_id": "30010",
        "dept_head_actor_id": "30011",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "PUBLIC",
        "business_roles": ["TENANT", "OA_APPLICANT"],
    },
    {
        "actor_id": "20002",
        "employee_no": "E2002",
        "display_name": "物业高级员工",
        "dept_id": "综合管理部",
        "project_id": "P-3",
        "position_id": "高级主管",
        "approver_actor_id": "30010",
        "dept_head_actor_id": "30011",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "INTERNAL",
        "business_roles": ["PROPERTY_SENIOR", "OA_APPROVER"],
    },
    {
        "actor_id": "20003",
        "employee_no": "E2003",
        "display_name": "施工工人",
        "dept_id": "施工方",
        "project_id": "P-3",
        "position_id": "工人",
        "approver_actor_id": "20004",
        "dept_head_actor_id": "20004",
        "hr_actor_id": None,
        "hr_head_actor_id": None,
        "leader_actor_id": None,
        "clearance": "INTERNAL",
        "business_roles": ["CONTRACTOR"],
    },
    {
        "actor_id": "20004",
        "employee_no": "E2004",
        "display_name": "监理",
        "dept_id": "监理",
        "project_id": "P-3",
        "position_id": "监理",
        "approver_actor_id": "30010",
        "dept_head_actor_id": "30011",
        "hr_actor_id": None,
        "hr_head_actor_id": None,
        "leader_actor_id": None,
        "clearance": "INTERNAL",
        "business_roles": ["SUPERVISOR"],
    },
    {
        "actor_id": "30010",
        "employee_no": "E30010",
        "display_name": "张经理",
        "dept_id": "客服部",
        "project_id": "P-3",
        "position_id": "项目经理",
        "approver_actor_id": "30014",
        "dept_head_actor_id": "30014",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "INTERNAL",
        "business_roles": ["PROPERTY_MANAGER", "OA_APPROVER"],
    },
    {
        "actor_id": "30011",
        "employee_no": "E30011",
        "display_name": "李主管",
        "dept_id": "综合管理部",
        "project_id": "P-3",
        "position_id": "部门负责人",
        "approver_actor_id": "30014",
        "dept_head_actor_id": "30014",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "INTERNAL",
        "business_roles": ["OA_DEPT_HEAD"],
    },
    {
        "actor_id": "30012",
        "employee_no": "E30012",
        "display_name": "HR",
        "dept_id": "人力",
        "project_id": None,
        "position_id": "HRBP",
        "approver_actor_id": "30013",
        "dept_head_actor_id": "30013",
        "hr_actor_id": "30013",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
        "clearance": "INTERNAL",
        "business_roles": ["OA_HR"],
    },
    {
        "actor_id": "30013",
        "employee_no": "E30013",
        "display_name": "区域/保密负责人",
        "dept_id": "区域管理部",
        "project_id": None,
        "position_id": "区域负责人",
        "approver_actor_id": "30014",
        "dept_head_actor_id": "30014",
        "hr_actor_id": "30014",
        "hr_head_actor_id": "30014",
        "leader_actor_id": "30014",
        "clearance": "SECRET",
        "business_roles": ["OA_REGION", "OA_SECURITY"],
    },
    {
        "actor_id": "30014",
        "employee_no": "E30014",
        "display_name": "公司领导",
        "dept_id": "公司",
        "project_id": None,
        "position_id": "公司领导",
        "approver_actor_id": "30014",
        "dept_head_actor_id": "30014",
        "hr_actor_id": "30014",
        "hr_head_actor_id": "30014",
        "leader_actor_id": "30014",
        "clearance": "SECRET",
        "business_roles": ["OA_LEADER"],
    },
]


BUSINESS_ROLE_LABELS = {
    "ADMIN": "管理员",
    "OA_ADMIN": "OA 管理员",
    "PROPERTY_STAFF": "物业普通员工",
    "PROPERTY_SENIOR": "物业高级员工",
    "PROPERTY_MANAGER": "物业经理",
    "TENANT": "租户/用户",
    "CONTRACTOR": "施工工人",
    "SUPERVISOR": "监理",
    "OA_APPLICANT": "OA 申请人",
    "OA_APPROVER": "OA 审批人",
    "OA_DEPT_HEAD": "部门负责人",
    "OA_HR": "人力",
    "OA_REGION": "区域负责人",
    "OA_SECURITY": "保密负责人",
    "OA_LEADER": "公司领导",
}


def _fallback_profile(actor_id: str) -> dict:
    return {
        "actorId": actor_id,
        "employee_no": actor_id,
        "display_name": f"员工{actor_id}",
        "dept_id": "物业综合部",
        "project_id": "P-3",
        "position_id": "综合主管",
        "approver_actor_id": "20002",
        "dept_head_actor_id": "30011",
        "hr_actor_id": "30012",
        "hr_head_actor_id": "30013",
        "leader_actor_id": "30014",
    }


_BIND_FIELDS = {
    "employee_no",
    "display_name",
    "dept_id",
    "project_id",
    "position_id",
    "approver_actor_id",
    "dept_head_actor_id",
    "hr_actor_id",
    "hr_head_actor_id",
    "leader_actor_id",
    "clearance",
}


class IdentityService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self.session_factory = session_factory or get_session_factory()

    def seed_defaults(self) -> int:
        created = 0
        try:
            with self.session_factory() as session:
                with session.begin():
                    existing = set(
                        session.execute(select(UserBinding.actor_id)).scalars().all()
                    )
                    for item in _DEFAULTS:
                        if item["actor_id"] in existing:
                            continue
                        session.add(
                            UserBinding(
                                **{
                                    key: value
                                    for key, value in item.items()
                                    if key != "business_roles"
                                },
                                business_roles_json=list(item["business_roles"]),
                            )
                        )
                        created += 1
        except Exception:  # noqa: BLE001 - 启动时表未就绪不应阻塞服务
            return 0
        return created

    def resolve(self, actor_id: str) -> UserBinding | None:
        try:
            with self.session_factory() as session:
                return session.execute(
                    select(UserBinding).where(
                        UserBinding.actor_id == str(actor_id),
                        UserBinding.active.is_(True),
                    )
                ).scalar_one_or_none()
        except Exception:  # noqa: BLE001 - 预览/登录不应因表异常不可用
            return None

    def employee_binding(self, actor_id: str) -> EmployeeBinding:
        row = self.resolve(actor_id)
        if row is None:
            return EmployeeBinding(
                employee_no=str(actor_id),
                dept_id="物业综合部",
                position_id="综合主管",
                project_id="P-3",
                approver_actor_id="20002",
                dept_head_actor_id="30011",
                hr_actor_id="30012",
                hr_head_actor_id="30013",
                leader_actor_id="30014",
                clearance=SecurityLevel.INTERNAL,
            )
        return EmployeeBinding(
            employee_no=row.employee_no,
            dept_id=row.dept_id,
            position_id=row.position_id,
            project_id=row.project_id,
            approver_actor_id=row.approver_actor_id or "30010",
            dept_head_actor_id=row.dept_head_actor_id,
            hr_actor_id=row.hr_actor_id,
            hr_head_actor_id=row.hr_head_actor_id,
            leader_actor_id=row.leader_actor_id,
            clearance=SecurityLevel(row.clearance),
        )

    def business_roles(self, actor_id: str) -> list[str]:
        row = self.resolve(actor_id)
        return list(row.business_roles_json) if row else []

    def role_labels(self, actor_id: str) -> list[str]:
        return [
            BUSINESS_ROLE_LABELS.get(role, role)
            for role in self.business_roles(actor_id)
        ]

    def profile(self, actor_id: str) -> dict:
        row = self.resolve(actor_id)
        if row is None:
            return {
                **_fallback_profile(actor_id),
                "businessRoles": [],
                "businessRoleLabels": [],
                "clearance": SecurityLevel.INTERNAL.value,
            }
        roles = list(row.business_roles_json or [])
        return {
            "actorId": row.actor_id,
            "employee_no": row.employee_no,
            "display_name": row.display_name,
            "dept_id": row.dept_id,
            "project_id": row.project_id,
            "position_id": row.position_id,
            "approver_actor_id": row.approver_actor_id,
            "dept_head_actor_id": row.dept_head_actor_id,
            "hr_actor_id": row.hr_actor_id,
            "hr_head_actor_id": row.hr_head_actor_id,
            "leader_actor_id": row.leader_actor_id,
            "clearance": row.clearance,
            "businessRoles": roles,
            "businessRoleLabels": [
                BUSINESS_ROLE_LABELS.get(role, role) for role in roles
            ],
        }

    def list_bindings(self) -> list[dict]:
        try:
            with self.session_factory() as session:
                rows = (
                    session.execute(
                        select(UserBinding)
                        .where(UserBinding.active.is_(True))
                        .order_by(UserBinding.actor_id)
                    )
                    .scalars()
                    .all()
                )
                return [
                    {
                        "actorId": row.actor_id,
                        "display_name": row.display_name,
                        "dept_id": row.dept_id,
                        "position_id": row.position_id,
                        "project_id": row.project_id,
                        "clearance": row.clearance,
                        "businessRoles": list(row.business_roles_json or []),
                        "businessRoleLabels": [
                            BUSINESS_ROLE_LABELS.get(role, role)
                            for role in (row.business_roles_json or [])
                        ],
                    }
                    for row in rows
                ]
        except Exception:  # noqa: BLE001 - 页面初始化失败时降级为空列表
            return []

    def bind(self, actor_id: str, values: dict) -> dict:
        """更新或创建本地绑定；只接受白名单字段，业务角色不由此接口修改。"""

        payload = {
            key: value
            for key, value in values.items()
            if key in _BIND_FIELDS and value not in (None, "")
        }
        with self.session_factory() as session:
            with session.begin():
                row = session.execute(
                    select(UserBinding).where(UserBinding.actor_id == str(actor_id))
                ).scalar_one_or_none()
                if row is None:
                    defaults = next(
                        (
                            item
                            for item in _DEFAULTS
                            if item["actor_id"] == str(actor_id)
                        ),
                        {
                            "actor_id": str(actor_id),
                            "employee_no": str(actor_id),
                            "display_name": f"员工{actor_id}",
                            "dept_id": "物业综合部",
                            "project_id": "P-3",
                            "position_id": "综合主管",
                            "approver_actor_id": "20002",
                            "dept_head_actor_id": "30011",
                            "hr_actor_id": "30012",
                            "hr_head_actor_id": "30013",
                            "leader_actor_id": "30014",
                            "clearance": "INTERNAL",
                            "business_roles": ["OA_APPLICANT"],
                        },
                    )
                    row = UserBinding(
                        **{
                            key: value
                            for key, value in defaults.items()
                            if key != "business_roles"
                        },
                        business_roles_json=list(defaults.get("business_roles") or []),
                    )
                    session.add(row)
                for key, value in payload.items():
                    setattr(row, key, value)
        return self.profile(actor_id)
