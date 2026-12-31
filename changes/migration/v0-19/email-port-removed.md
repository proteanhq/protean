---
table: domain-model
order: 10
---
**Email port removed**

`@domain.email`, `Domain.send_email()`, `BaseEmail`, the email providers and the `sendgrid` extra are gone, and code that uses them raises `AttributeError` or `ImportError`.
Protean ignores an `[email_providers]` block.

---fix---

Send email from an event handler or subscriber that calls your own notification service.
Delete `[email_providers]` blocks, including those in environment sections.
