# Syamz Garage backend

Independent Django REST API for the Syamz Garage platform. Django is the source of truth for customer, vehicle, booking, workshop, billing, loyalty, and CRM data.

## Local setup

Requirements: Python 3.13+, PostgreSQL for shared environments, and Redis for multi-process throttling. SQLite and an in-process cache are available for local development only.

1. Create a virtual environment and install requirements.txt.
2. Copy .env.example to .env; generate separate values for SYAMZ_DJANGO_SECRET_KEY and SYAMZ_JWT_SIGNING_KEY.
3. Run python manage.py migrate, then python manage.py createsuperuser.
4. Start Django with python manage.py runserver 127.0.0.1:8000.
5. In production, schedule `python manage.py flushexpiredtokens` to remove expired JWT registry records.

The Django admin is at /admin/. After creating the owner account, enroll its TOTP authenticator at `/account/login/?next=/account/two_factor/setup/` before accessing admin or staff API features.

Seed the public service list from the blueprint with `python manage.py seed_blueprint_catalog`. The command is safe to repeat and leaves prices blank until the garage supplies approved pricing.

## API outline

- GET /api/v1/health/
- POST /api/v1/auth/register/
- GET /api/v1/auth/csrf/
- POST /api/v1/auth/token/ (staff include an otp_code)
- POST /api/v1/auth/refresh/ (HttpOnly refresh cookie; CSRF protected)
- POST /api/v1/auth/logout/
- GET /api/v1/services/
- GET /api/v1/service-categories/
- GET, POST /api/v1/me/vehicles/ and PATCH /api/v1/me/vehicles/<id>/ (customer-owned service dates/odometer; responses include last delivered-service date and derived service health; staff manager updates are audit-logged)
- GET /api/v1/me/service-history/ (paginated delivered visits with vehicle and delivery-date filters, scoped to the signed-in customer)
- Customer support submissions and staff status changes create generic in-app notifications; customer content, priority, and assignment are not copied into them.
- GET, POST /api/v1/me/appointments/
- GET, PATCH /api/v1/me/profile/ (customer contact details, language, and explicit marketing opt-ins; email is read-only)
- POST /api/v1/me/appointments/<id>/cancel/ and /reschedule/ (customer-owned requests awaiting confirmation only)
- Customer appointment requests can be downloaded as calendar events with the configured service duration.
- GET /api/v1/admin/appointments/ and POST /api/v1/admin/appointments/<id>/status/ (staff appointment management)
- POST /api/v1/admin/appointments/<id>/create-job/ (staff only, confirmed visits)
- GET /api/v1/jobs/ (role-scoped job cards and customer-visible progress)
- GET, POST /api/v1/jobs/<id>/estimate/ (owner/advisor quote drafting with revision snapshots)
- POST /api/v1/jobs/<id>/estimate/send/ (sends the saved version for customer line-item approval)
- POST /api/v1/jobs/<id>/invoice/issue/ (owner/accountant; requires a ready job and approved quote)
- GET /api/v1/jobs/<id>/invoice/ and POST /api/v1/jobs/<id>/invoice/payments/ (owner/accountant; idempotent, balance-limited receipt recording)
- GET /api/v1/me/estimates/ and /api/v1/me/estimates/<id>/ (customer-owned estimates)
- POST /api/v1/me/estimates/<id>/decision/ (customer approve/reject for a sent estimate)
- GET /api/v1/me/invoices/ and /api/v1/me/invoices/<id>/ (customer-owned, issued invoices and payment status)
- GET /api/v1/me/rewards/, /api/v1/me/offers/, /api/v1/me/referrals/, /api/v1/me/support/, and /api/v1/me/feedback/
- POST /api/v1/me/referrals/ (create a referral code), /api/v1/me/support/ (open a support ticket), and /api/v1/me/feedback/ (review a delivered job)
- GET /api/v1/offers/ (active public offers)
- POST /api/v1/jobs/<id>/status/ (staff and assigned technician workflow)
- GET /api/v1/admin/security/tokens/?state=outstanding|blacklisted (owner only; outstanding excludes expired sessions)
- GET /api/v1/admin/customers/ (owner, advisor, and store manager only)
- GET /api/v1/admin/reports/?period=30d|90d|365d (role-filtered operational, finance, and growth summaries)
- GET /api/v1/admin/rewards/customers/?search=<name-or-email> (owner/marketing manager; minimum 3 characters)
- POST /api/v1/admin/rewards/customers/<id>/loyalty-adjustments/ (owner/marketing manager; signed points, reason, UUID idempotency key)
- GET, POST /api/v1/admin/offers/ and GET, PATCH /api/v1/admin/offers/<id>/ (owner/marketing manager)
- POST /api/v1/admin/offers/<id>/coupons/ (create a bounded, unique coupon code)
- GET, POST /api/v1/admin/leads/ and GET, PATCH /api/v1/admin/leads/<id>/ (owner/advisor/marketing manager; supports `?stage=` and bounded `?search=`)
- GET /api/v1/admin/leads/assignees/ (active staff eligible for the lead pipeline)
- GET, POST /api/v1/admin/campaigns/ and GET, PATCH /api/v1/admin/campaigns/<id>/ (owner/marketing manager; planning only)
- POST /api/v1/admin/security/tokens/<id>/revoke/
- GET, POST /api/v1/admin/inventory/parts/ and GET, PATCH /api/v1/admin/inventory/parts/<id>/
- POST /api/v1/admin/inventory/parts/<id>/adjustments/ (owner/store manager; signed quantity, reason, idempotency key)
- GET /api/v1/admin/inventory/adjustments/ (stock ledger; optional `?part=<id>`)
- GET, POST /api/v1/admin/inventory/suppliers/
- GET, POST /api/v1/admin/inventory/purchase-orders/ and POST `/<id>/{order,receive,cancel}/`
- GET /api/v1/admin/support/ (owner, advisor, store manager; paginated queue with optional `?status=`)
- PATCH /api/v1/admin/support/<id>/ (update status, priority, or assigned staff member)
- GET /api/v1/admin/support/assignees/ (active staff available for assignment)

List responses are paginated. The API does not return raw JWT refresh tokens from the login response or raw token strings in session listings.
Invoice issuance copies only customer-approved estimate lines and moves the job to invoice/payment. Staff may record cash received, terminal card receipts, or bank transfers after confirming the funds; bank/card receipt references are required. The API does not charge a card or call a payment gateway. Per-line tax amounts must follow the garage's approved tax policy; the API does not assume a tax rate.

Customer profile, referral, support, and feedback records are customer-scoped. Owners, advisors, and store managers can triage support tickets through the TOTP-protected staff API; status, priority, and assignment changes are audit-logged. Referral codes track registration attribution only. Owners and marketing managers can make bounded, signed loyalty point adjustments with a required reason; each adjustment is idempotent and audit-logged. This manual workflow does not change loyalty tiers or wallet funds, and it does not define automatic reward issuance.

Customers can update vehicle odometer, registration, insurance, warranty, and next-service dates/mileage. The portal shows expiry and due notices without sending external reminders; delivery needs a selected notification provider and reminder policy.

Offers and coupons can be drafted and activated by owners or marketing managers. Offer changes are audit-logged; percentage values are capped at 100%, coupon codes are normalized and unique, and coupon limits are explicit. This management API does not redeem coupons or send campaigns.

Lead contact data is visible only to owners, advisors, and marketing managers through the staff CRM API. Lead creates/updates are audited without copying contact values. Campaigns store plans only; active campaign records do not trigger email, SMS, or WhatsApp sends.

Inventory management is limited to owners and store managers. The part API cannot set stock directly; adjustments are reasoned, idempotent, audit-logged, and cannot make stock negative. Purchase-order receipt updates stock and ledger rows in one transaction; retrying receipt does not add quantities again. Workshop job estimates are not yet linked to catalogue part IDs, so installing a quoted part does not automatically consume stock.

## Stack boundaries

- Django REST Framework owns production business APIs.
- rust-api/ is an isolated, loopback-only Axum mock service for frontend development. Mock routes are compiled only in debug builds and contain synthetic data.
- The Vite app must use VITE_SYAMZ_API_MODE=backend in production. Its build configuration rejects mock mode.
- Payment, SMS/OTP delivery, WhatsApp, Google login, maps, and cloud file storage need provider accounts and credentials. No provider or old project's credentials are configured here.

See docs/IMPLEMENTATION_SPEC.md for the capability map and phased scope, and docs/SECURITY.md for the threat model and deployment requirements.
