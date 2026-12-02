# Local mock API

This Axum service provides synthetic responses for the React/Vite development UI. It has no database, provider integration, production credentials, or connection to Django business data.

Run with cargo run --manifest-path rust-api/Cargo.toml. It binds only to 127.0.0.1:4000. Mock routes exist only in debug builds; release builds expose health only. A token revocation request changes in-memory mock state and resets when the process restarts.

Available development routes:

- GET /healthz
- GET /mock/v1/services/
- GET /mock/v1/admin/dashboard/
- GET /mock/v1/admin/appointments/
- GET /mock/v1/me/appointments/, POST /mock/v1/me/appointments/:id/cancel/, POST /mock/v1/me/appointments/:id/reschedule/ (synthetic customer records; self-service only while requested; includes service duration for calendar export)
- GET /mock/v1/admin/jobs/
- GET, POST /mock/v1/me/vehicles/ and PATCH /mock/v1/me/vehicles/:id/
- GET /mock/v1/me/service-history/ (synthetic delivered job and status timeline; supports vehicle, from, and to filters)
- GET /mock/v1/me/data-export/ (synthetic customer and vehicle data only)
- GET, POST /mock/v1/me/deletion-requests/ (synthetic in-memory request state only)
- GET /mock/v1/me/notifications/, POST /mock/v1/me/notifications/read-all/, POST /mock/v1/me/notifications/:id/read/ (support submission and status changes add synthetic inbox events)
- GET /mock/v1/admin/security/tokens/?state=outstanding
- GET /mock/v1/admin/security/tokens/?state=blacklisted
- POST /mock/v1/admin/security/tokens/:id/revoke/
- POST /mock/v1/mock-bookings/
- GET /mock/v1/admin/rewards/customers/?search=<name-or-email>
- POST /mock/v1/admin/rewards/customers/:id/loyalty-adjustments/

The mock API is not a production bot defense. It isolates UI work from customer data and external providers.
Reward adjustments use synthetic in-memory customers and reset when the process restarts. The mock route is not an authenticated production endpoint or an authorization test.
