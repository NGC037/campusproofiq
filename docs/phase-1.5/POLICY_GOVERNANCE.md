# Policy governance

Policy definitions are platform-owned, uniquely keyed contracts with category, description and JSON validation schema. Policy versions contain scoped JSON content, version, change reason, effective/expiry dates, author, reviewer, review reason and lifecycle status: draft, pending approval, approved, rejected, active or retired. Content is protected by a database trigger after creation; review and lifecycle fields remain mutable through governed transitions. A partial unique index permits at most one active version per definition and scope.

Draft creation validates the payload against the definition schema. Submission, approval, rejection and activation are separate authenticated actions; reviewer decisions capture a reason. Activation retires the prior active version in the same scope. Effective lookup selects a valid active version using department, tenant, university and platform precedence. Expired or not-yet-effective content is not returned as effective.

Policy routes live under `/api/v1/governance/policies`. Platform operators own definitions and review authority; scoped administrators can author only within their grant. Forced RLS protects versions. Policy evaluation does not override authorization code or database RLS.
