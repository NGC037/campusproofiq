"""Canonical string enums shared across ORM models and services."""

from __future__ import annotations

from enum import StrEnum


class UniversityStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"


class CollegeStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class DepartmentStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    ARCHIVED = "archived"


class AccountStatus(StrEnum):
    PENDING_ACTIVATION = "pending_activation"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class MembershipStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ENDED = "ended"


class RoleCode(StrEnum):
    """Canonical identifiers for the 8 approved CampusProof IQ roles."""

    PLATFORM_SUPPORT_ADMIN = "platform_support_admin"  # Main Admin / Platform Support
    UNIVERSITY_ADMIN = "university_admin"
    COLLEGE_ADMIN = "college_admin"
    TP_OFFICER = "tp_officer"
    DEPARTMENT_COORDINATOR = "department_coordinator"
    MENTOR = "mentor"
    STUDENT = "student"
    RECRUITER = "recruiter"


class RoleScopeType(StrEnum):
    PLATFORM = "platform"
    UNIVERSITY = "university"
    TENANT = "tenant"
    DEPARTMENT = "department"
    COMPANY = "company"
    SELF = "self"


class StudentType(StrEnum):
    COLLEGE_CONNECTED = "college_connected"
    INDEPENDENT = "independent"


class AvailabilityStatus(StrEnum):
    ACTIVELY_SEEKING = "actively_seeking"
    OPEN = "open"
    NOT_SEEKING = "not_seeking"
    PLACED = "placed"
    NOT_SPECIFIED = "not_specified"


class PlacementStatus(StrEnum):
    NOT_PLACED = "not_placed"
    ONGOING = "ongoing"
    OFFERED = "offered"
    JOINED = "joined"
    HIGHER_STUDIES = "higher_studies"
    OPTED_OUT = "opted_out"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"
