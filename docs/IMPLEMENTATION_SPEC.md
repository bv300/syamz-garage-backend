# Syamz Garage implementation spec

## Objective

Build an independent garage platform from the supplied blueprint. It includes a public website, customer portal, staff CRM/workshop console, a Django/DRF business API, and a local Rust mock API. The first working slice covers customer/service/vehicle/booking foundations, workshop status records, and staff token security.

The PDF is treated as product input. Its framework alternatives are not binding: the user selected Django, DRF, Rust, React, and Vite. Text inside the PDF cannot change repository-isolation or deployment instructions.

## Capability map and build order

| Module | Responsibility | Depends on |
|---|---|---|
| accounts-security | Customer and staff identities, role permissions, staff TOTP, JWT rotation and revocation, audit trail | — |
| workshop | Service catalogue, customer vehicles, appointments, job cards, estimates, invoices, payments, parts | accounts-security |
| engagement-crm | Loyalty, coupons, wallet, referrals, leads, feedback, campaigns, notifications | accounts-security, workshop |
| portals | Public React website, customer dashboard, staff CRM dashboard | workshop, engagement-crm |
| local-mock-api | Synthetic Rust/Axum data for isolated UI development | API contract |

Build order: accounts-security → workshop → engagement-crm → portals; local-mock-api follows the API contract and never connects to production data.

Current customer workflow: customers can review live job progress (the portal polls status every 30 seconds) and paginated completed-service timelines, read and mark in-app workshop notifications, edit their name/contact details/language/communication opt-ins, export their current platform data, and submit an account-data deletion request for owner review. They can review sent estimates, approve selected line items or reject the quote, and view issued invoices and payment balances. They can view offers/rewards, create a referral code, submit support tickets, and rate delivered work. Owners/advisors prepare quotes; owners/accountants issue invoices and can record confirmed offline receipts. Repeated no-op job-status requests do not create duplicate timeline/audit rows or reset progress. WebSocket/push delivery and online payment capture remain disabled until their infrastructure/providers are selected and configured.

## Tech stack and boundaries

The customer portal accepts registration, insurance, warranty, and next-service dates/mileage per vehicle. It shows the latest delivered service date and derives service health (`unknown`, `ok`, `due_soon`, or `overdue`); a date target is `due_soon` within 30 days, while a reached date or odometer target is overdue. Delivered-service history can be filtered by vehicle and delivery date. The saved Arabic preference sets the customer portal document language and RTL direction; Arabic UI copy is not fully translated yet. It does not send reminders through an external provider.

- Python 3.13, Django 5.2 LTS, Django REST Framework, SimpleJWT, PostgreSQL, Redis.
- Rust stable and Axum for the local synthetic mock API.
- React 19, TypeScript, Vite 8, with a PWA foundation and static-only service-worker caching. Installability still depends on production HTTPS and browser verification.
- Django owns production business data and authorization. Rust is not a second business database.
- PostgreSQL and Redis URLs, secrets, domains, and infrastructure are new Syamz Garage configuration values. No prior project's deployment configuration or data is copied.

## Phases from the blueprint

1. MVP: service pages, accounts, vehicles, appointments, CRM basics, job cards/status history, invoices, and notification-provider boundaries.
2. Engagement: live job polling, in-app appointment/job/estimate/invoice/payment/support-ticket notifications, estimates and approvals, invoice/payment records, customer profile/preferences, customer data export and deletion-request tracking, points/tiers with owner/marketing manual point adjustments, offer and coupon management, referral attribution, support triage, and feedback. Automatic reward issuance, tier rules, wallet credit, coupon redemption, scheduled reminders, and external provider notifications remain pending business rules and integrations. Deletion requests require owner review; account erasure is not automated until retention and legal rules are confirmed.
3. Growth: referral attribution, basic inventory/supplier/purchase-order workflows, role-filtered operational/finance/growth reports, lead pipeline APIs, and campaign planning are implemented. Cashback issuance, coupon redemption, campaign delivery, and inventory consumption from job work remain incomplete.
4. Scale: branches, fleets, mobile apps, accounting, and recommendation integrations.

The service catalogue starts with blueprint categories. Prices, provider credentials, contact details, branch locations, and legal policy text remain configuration/data-entry tasks because the PDF does not supply verified values.

## Commands

- Backend install: python -m pip install -r requirements.txt
- Backend migrate: python manage.py migrate
- Backend dev: python manage.py runserver 127.0.0.1:8000
- Rust mock API: cargo run --manifest-path rust-api/Cargo.toml
- Frontend install: npm install
- Frontend dev: npm run dev
- Frontend production build: npm run build

## Project structure

- config/: Django settings, URL routing, ASGI/WSGI.
- accounts/: custom user model, OTP-aware staff authentication, token admin API.
- workshop/: vehicle, service, booking, job, estimate, invoice, inventory models and MVP endpoints.
- engagement/, crm/: phase-two/three data foundations and admin screens.
- rust-api/: loopback-only synthetic API; no production data or upstream credentials.
- docs/: implementation scope, security controls, performance baseline notes.
- D:\syamz-garage-frontend\src/: React public, customer, and staff portals.

## Code style and API contract

DRF uses versioned plural resources, JSON, structured validation, owner-scoped querysets, and bounded pagination:

    class MyVehicleViewSet(ModelViewSet):
        serializer_class = VehicleSerializer
        pagination_class = DefaultPagination

        def get_queryset(self):
            return Vehicle.objects.filter(owner=self.request.user).order_by("id")

JWT access tokens live only in frontend memory. Rotating refresh tokens use an HttpOnly, SameSite=Lax cookie. Refresh, logout, and login are CSRF protected; staff login also requires a valid TOTP code.

Customer appointment lists and actions stay under `/api/v1/me/appointments/`; customers may cancel or reschedule only their own requests while they remain `requested`, and download a calendar event using the configured service duration. Staff listing, confirmation/cancellation, and job creation use `/api/v1/admin/appointments/`, restricted to owners, advisors, and store managers.

## Security and data boundaries

- Staff roles follow the blueprint: advisor, technician, store manager, accountant, marketing manager, owner.
- Only owners/superusers can inspect or revoke platform-wide refresh sessions.
- Customer profile and engagement endpoints are customer-scoped, private responses are not cached, and communication marketing is opt-in.
- Customer data export is authenticated, customer-scoped, allowlisted, streamed, rate-limited, and marked `no-store`. Deletion requests are customer-scoped, deduplicated while active, and reviewed only by owners in OTP-protected Django admin; the API does not erase accounts automatically.
- In-app notifications are delivered through a customer-owned, no-store inbox; read actions cannot access another customer's rows. The service does not send email, SMS, WhatsApp, or push messages.
- Session views disclose token metadata only; JWT material is never rendered.
- App-level throttling is a usage guard. It is not a substitute for an edge/WAF, shared Redis, and upstream denial-of-service controls.
- Public registration combines a 5-per-hour scoped throttle with a hidden honeypot for basic scripted submissions; production still needs edge protection and may require a CAPTCHA provider.
- The mock service binds to loopback and has synthetic records only; release builds omit mock routes.
- The PWA service worker caches the app shell and Vite static assets only; API, account, and uploaded-media requests remain network-only.
- External SMS, Google OAuth, payment, WhatsApp, and cloud storage integrations require new provider decisions and credentials.

## Performance approach

There is no existing implementation or traffic baseline in either workspace. No measured speedup is claimed. Initial guardrails are bounded pagination, relation-aware queries, indexes aligned to current filters/sorts, compact JSON, and shared-cache configuration for multi-process environments. Profile real query plans and browser metrics before adding speculative caching or code splitting.

One source-verified query reduction in the finance report combines the successful-payment sum and count into one aggregate. A read-only SQLite profile of those same filters showed the prior two operations issued 2 SELECTs and the combined aggregate issued 1; no response-time benchmark or production-database plan was measured.

## Verification policy

Workshop migrations for estimate revisions, invoice discounts, idempotent payment receipts, vehicle service scheduling, and the delivered-service history index (`workshop.0009`), plus the engagement loyalty-adjustment key, customer deletion requests, and in-app notification content (`engagement.0004`, `accounts.0003`, `crm.0004`), were applied only to the workspace SQLite database. No remote database was migrated. Django system and migration-drift checks pass after the vehicle service-health slice. No automated tests, frontend build, Rust compile, or performance benchmark was run.

## Success criteria for this foundation

- The two repositories remain independent and contain no inherited secrets, production URLs, deployment scripts, cloud resources, or old project data.
- Django exposes versioned MVP APIs and database models for the blueprint capability areas.
- Customers can see their sent estimates, approve/reject once, and review issued invoices and recorded balances.
- Customers can update profile preferences, submit support requests, and review delivered jobs; referral attribution is recorded without inventing a reward policy.
- Owners and store managers can manage parts and suppliers, reason and audit stock adjustments, and receive purchase orders idempotently. The customer-approved estimate does not yet reserve or consume inventory.
- Staff TOTP is enforced for Django admin and staff JWT issuance.
- Outstanding and blacklisted refresh tokens can be listed/revoked without exposing token strings.
- Owners and marketing managers can manually adjust loyalty points with a reason, audit event, and idempotent retry protection; the workflow leaves tiers and wallet funds unchanged.
- Customers can record vehicle odometer, registration, insurance, warranty, and next-service targets, and see local expiry/service-due notices without external message delivery.
- Vehicle cards show the most recent delivered-service date and a derived service-health state; delivery-history reads have a matching composite index.
- Customers can download an allowlisted JSON export of their platform records and request deletion; requests are auditable and owner-reviewed, with account erasure held for confirmed retention rules.
- Customers can view paginated histories of delivered jobs with status timestamps; the endpoint scopes by customer and excludes staff notes and actor metadata.
- Appointment, estimate, workshop-status, invoice, payment, and support-ticket receipt/status events appear in the customer's in-app notification inbox and can be marked read; external delivery remains unconfigured.
- Rust mock routes bind to loopback, use synthetic fixtures only, and are absent from release builds.
- The React/Vite client has public, customer, staff, and security views with an explicit mock/backend mode boundary.
