# Reporting a security issue

Please use GitHub’s private vulnerability reporting for this repository if enabled. Otherwise use the operator’s private security contact in the legal notice. The operator must publish a monitored private contact before launch. Avoid public issue reports containing secrets, account data or details that could expose other people. Include the affected build, time, a minimal description, impact and a safe way to follow up.

## Maintainer response

Acknowledge within two business days. Assign a named maintainer. Contain active incidents immediately. Rotate exposed credentials, invalidate sessions where relevant and preserve restricted audit evidence. Triage critical findings within 24 hours, high within three days and others within a week. Target fixes within 48 hours for critical, seven days for high, 30 days for medium and 90 days for low. Escalate missed targets and document mitigations and a recheck date. Review dependencies, base images, scanner images and the software bill of materials weekly. Track exceptions with an owner, compensating controls and expiry. Verify fixes in staging before production.

The release checklist requires independent technical review and a separately authorized assessment on an isolated environment with synthetic data. This document grants no permission to test a live website, external data provider, billing provider or other users' accounts. Coordinate disclosure after remediation.
