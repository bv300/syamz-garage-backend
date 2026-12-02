# Security model

## Threat boundaries

| Boundary | Assets | Main abuse cases | Controls |
|---|---|---|---|
| Browser to API | Accounts, vehicles, workshop history, payments | Credential stuffing, CSRF, token theft, IDOR | TOTP for staff, short access lifetime, HttpOnly rotating refresh, CSRF, scoped permissions, Axes and rate guards |
| Public booking/forms | Contact data and booking capacity | Bots, spam, oversized input, enumeration | Serializer validation, bounded requests, scoped throttles, shared Redis; production edge/WAF is still required |
| Staff console | Discounts, refunds, customer and token records | Privilege escalation, repudiation | Role checks, admin TOTP, owner-only token controls, append-only audit records |
| Mock service | Synthetic examples only | Exposed dev server or accidental production use | Bind 127.0.0.1, debug-only routes, no upstream access, frontend production build rejects mock mode |
| External providers | OTP, payments, WhatsApp, storage | Forged callbacks, secret leakage, provider outage | No providers configured; add signature validation, timeouts, allowlists, and secret rotation when selected |

## Token policy

- Access token: 5 minutes; held in browser memory and sent as a Bearer header.
- Refresh token: rotating, 7 days, HttpOnly, SameSite=Lax, Secure outside development.
- Rotation blacklists the previous refresh token. Logout blacklists the current refresh token.
- Appointment self-service rechecks ownership under a row lock and allows cancellation or rescheduling only before garage confirmation; staff appointment controls use manager-only routes.
- Staff refresh-token listing and revocation are owner/superuser-only. Responses show user, JTI identifier, issue/expiry timestamps, and status; never the encoded JWT.
- The outstanding-session list excludes expired refresh tokens, private session, job, and customer-finance responses are marked no-store, and token metadata admin pages do not display encoded token fields.
- Revocation affects refresh tokens. A previously issued access token remains valid until its short expiry unless the user is disabled or the signing key is rotated. Do not imply immediate access-token revocation.

## Bot and brute-force protection

The API uses Django Axes for failed password attempts, scoped DRF throttles for ordinary usage limits, a 5-failure per-email/IP cache lockout for all login failures (including staff TOTP failures), and Redis-backed cache outside local development. Public registration also has a hidden honeypot field and a 5-per-hour registration throttle. The honeypot catches basic automated form submissions; it is supplementary and can be bypassed. DRF throttling and app lockouts are usage guards, not stand-alone defenses against distributed brute force or denial-of-service. Production must add edge rate limits/WAF and configure trusted proxy counts deliberately.

The Rust mock API is not a bot defense. It prevents development fixtures from reaching real business data or providers and allows UI request flows to be exercised safely.

## Invoices and payment records

- Only owners/accountants can issue invoices or record payments. Invoice totals come from customer-approved estimate lines; overpayments are rejected under a row lock.
- Payment requests carry a unique idempotency key so a retry cannot create a duplicate receipt. Card-terminal and bank-transfer records require a receipt reference.
- The API does not process card charges. Payment records are immutable through Django admin; mark a receipt only after confirming funds were received through the external terminal/bank.
- A job cannot be marked delivered until its invoice is fully paid. No refund/void workflow is enabled in this slice.

## Inventory controls

- Only owners and store managers can manage the inventory API.
- Stock is read-only on the part serializer and Django admin. All quantity changes create an immutable adjustment with actor, reason, resulting balance, and a unique idempotency key.
- Adjustments lock the part row and reject a negative balance. Purchase-order receipt locks the order and parts, then updates stock, adjustment rows, order status, and audit log in one transaction; repeating receipt is safe.
- Catalogue stock is not reserved or consumed by estimate approval/job completion yet because estimate lines do not reference part IDs.

## Sensitive data

Collect only fields needed for the current workflow. Government IDs, driving licences, card data, and documents are not included in the MVP schema. Payment details belong with a selected payment provider; store provider references, not card numbers. Customer exports/deletion and retention need operational policies before launch.

Customers can change their name, phone and WhatsApp numbers, preferred language, and separate email/SMS/WhatsApp marketing opt-ins. Email and account role are read-only in that profile endpoint. Profile responses use no-store caching; updates create an audit event without copying contact values into the audit summary. Changes to marketing opt-ins update a consent timestamp, which is included in the customer profile and export. Customer support lists are scoped to the authenticated customer. The staff queue requires an owner, advisor, or store manager account, returns no-store responses, limits assignee choices to active staff, and audit-logs status, priority, and assignment changes without copying ticket contents into audit summaries.

The completed-service history endpoint filters by the authenticated customer, paginates records, uses no-store caching, and returns only service identity, vehicle summary, delivery time, and status timestamps. It excludes status-log notes and actor identity.

Workshop status updates are row-locked. Repeating the current status without changing progress or the customer-visible note is a no-op; a repeated request cannot reset progress or add duplicate status-history/audit records. Progress or note edits are audited separately and are not misrepresented as status transitions.

Customer data export uses an authenticated, customer-scoped allowlist and streams JSON without writing an export file to storage. The endpoint is rate-limited and sends `Cache-Control: private, no-store`. Deletion requests are scoped to the signed-in customer, deduplicated while active, and audited. Only owners can review them in OTP-protected admin. The application does not erase account records automatically because the garage's legal retention and financial-record rules have not been supplied.

The in-app notification API filters every list and read update by the signed-in customer and exposes only generic event messages; it does not expose staff-only job notes, support-ticket content, or external-provider payloads. Support receipt/status notifications are written in the same database transaction as the ticket change. Inbox responses are no-store. Email, SMS, WhatsApp, and push delivery are not enabled.

Offer management is restricted to owners and marketing managers, returns no-store responses, validates coupon bounds and offer dates, and audit-logs changes without logging coupon/customer data. Coupon redemption and campaign delivery are not exposed until their policies and providers are configured.

Loyalty customer lookup and manual point adjustments are restricted to owners and marketing managers, require a three-character search, are throttled and never cached, and return only the customer fields needed by the workflow. Adjustments require a bounded non-zero signed amount, a reason, and a unique UUID idempotency key; account balances are locked, cannot become negative or exceed the supported integer range, and each successful change writes an audit event in the same transaction. Retries with the same actor and payload return the existing adjustment; reusing a key for another request conflicts. Manual adjustment does not change tiers or wallet funds. The local Rust mock stores synthetic reward data in memory and is not an authenticated production API or a bot-defense layer.

Loyalty accounts and transactions cannot be created, edited, or deleted through Django admin. Staff must use the permission-checked adjustment endpoint so a balance change always has a corresponding ledger entry and audit event.

Lead contact data is available only to owners, advisors, and marketing managers through a paginated, throttled, no-store API. Lead writes are audit-logged by changed field names; contact values are never copied to audit summaries. Campaign records are planning data and have no send action.

## Before any production deployment

Vehicle responses are never cached. Customers can update only schedule and odometer fields for their own vehicles; owner, advisor, and store-manager updates are role-checked. Odometer values cannot move backwards, changes are audit-logged by field name without recording customer data, and expiry notices stay inside the portal until a notification provider and reminder policy are configured. The last delivered-service timestamp and health state are derived from existing service logs and customer-entered schedule targets; the API does not infer a mileage-based "due soon" threshold.

- Generate independent Django/JWT secrets; use a new PostgreSQL database/user and Redis namespace.
- Set exact allowed hosts/origins, HTTPS, secure cookies, HSTS, trusted proxy count, and a strict Content-Security-Policy on the selected frontend host. The Django API does not serve the React bundle, so its CSP must be configured with the new frontend host and verified there.
- Keep mock mode disabled; use the Rust release binary only for health checks, if deployed at all.
- Configure a WAF/edge rate limiter, backups, log retention, alerting, and secret rotation.
- Select and configure OTP, payment, email, WhatsApp, and storage providers; verify webhook signatures.
- Review applicable UAE privacy, tax, and consumer-policy requirements with the business.
