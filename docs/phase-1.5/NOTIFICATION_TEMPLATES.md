# Notification templates

Templates are versioned by key, channel, locale and scope. Supported channels are email, in-app and push. Each version stores subject/body, a declared variables schema and active state. Content versions are immutable at the database layer; activation is a governed state change. Platform or authorized institutional administrators can manage their scopes.

Rendering uses Python's simple `string.Template` substitution only. Variable names must be declared; supplied values must satisfy the JSON schema subset and be scalar text/number/boolean values. Missing or extra variables, malformed placeholders and names suggesting passwords, tokens, credentials, secrets, authorization or confidential data are rejected. There is no expression execution, HTML sanitization contract, or provider delivery in this feature; callers must apply channel-appropriate output encoding and integrate with a real delivery adapter separately.

Preview is available without activating or sending a message. Email integration is currently an explicitly marked sandbox and does not deliver real messages. Routes are under `/api/v1/governance/templates`.
