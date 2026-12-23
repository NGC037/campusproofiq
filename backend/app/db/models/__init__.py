"""Database ORM models package."""

from app.db.models.audit import AuditChainHead, AuditEvent
from app.db.models.auth import (
    ActivationToken,
    PasswordResetToken,
    RateLimitBucket,
    UserSession,
)
from app.db.models.enums import (
    AccountStatus,
    AvailabilityStatus,
    CollegeStatus,
    DepartmentStatus,
    MembershipStatus,
    OutboxStatus,
    PlacementStatus,
    RoleCode,
    RoleScopeType,
    StudentType,
    UniversityStatus,
)
from app.db.models.governance import (
    ConfigurationChangeRequest,
    ConfigurationDefinition,
    ConfigurationValue,
    ConfigurationVersion,
    FeatureFlag,
    IntegrationRegistry,
    MaintenanceJob,
    MaintenanceJobRun,
    MasterDataCategory,
    MasterDataEntry,
    NotificationTemplate,
    PolicyDefinition,
    PolicyVersion,
)
from app.db.models.hierarchy import College, Department, University
from app.db.models.identity import (
    InstitutionalMembership,
    RoleAssignment,
    RoleDefinition,
    User,
)
from app.db.models.outbox import OutboxEvent
from app.db.models.provisioning import (
    DeliverySecret,
    InstitutionalImportBatch,
    InstitutionalImportRow,
)
from app.db.models.students import StudentProfile

__all__ = [
    "AccountStatus",
    "ActivationToken",
    "AuditChainHead",
    "AuditEvent",
    "AvailabilityStatus",
    "College",
    "CollegeStatus",
    "ConfigurationDefinition",
    "ConfigurationChangeRequest",
    "ConfigurationValue",
    "ConfigurationVersion",
    "DeliverySecret",
    "Department",
    "DepartmentStatus",
    "InstitutionalImportBatch",
    "InstitutionalImportRow",
    "InstitutionalMembership",
    "IntegrationRegistry",
    "MaintenanceJob",
    "MaintenanceJobRun",
    "MasterDataCategory",
    "MasterDataEntry",
    "MembershipStatus",
    "OutboxEvent",
    "OutboxStatus",
    "NotificationTemplate",
    "PasswordResetToken",
    "PlacementStatus",
    "PolicyDefinition",
    "PolicyVersion",
    "RateLimitBucket",
    "RoleAssignment",
    "RoleCode",
    "RoleDefinition",
    "RoleScopeType",
    "StudentProfile",
    "StudentType",
    "University",
    "UniversityStatus",
    "User",
    "UserSession",
    "FeatureFlag",
]
