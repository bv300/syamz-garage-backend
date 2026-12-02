use std::{
    collections::HashMap,
    env,
    net::SocketAddr,
    sync::{
        Arc,
        atomic::{AtomicU64, Ordering},
    },
};

use axum::{
    Json, Router,
    extract::{Path, Query, State},
    http::{HeaderValue, Method, header},
    response::IntoResponse,
    routing::{get, post},
};
use chrono::{DateTime, Duration, NaiveDate, Utc};
use serde::{Deserialize, Serialize};
use tokio::{net::TcpListener, sync::RwLock};
use tower_http::{
    compression::CompressionLayer,
    cors::{AllowOrigin, CorsLayer},
    limit::RequestBodyLimitLayer,
    trace::TraceLayer,
};

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .init();

    let port = env::var("MOCK_API_PORT")
        .ok()
        .and_then(|value| value.parse::<u16>().ok())
        .unwrap_or(4000);
    let app = Router::new().route("/healthz", get(health));

    #[cfg(debug_assertions)]
    let app = app.merge(mock_routes());

    let app = app
        .layer(RequestBodyLimitLayer::new(16 * 1024))
        .layer(CompressionLayer::new())
        .layer(
            CorsLayer::new()
                .allow_origin(AllowOrigin::list([
                    HeaderValue::from_static("http://127.0.0.1:5173"),
                    HeaderValue::from_static("http://localhost:5173"),
                ]))
                .allow_methods([Method::GET, Method::POST, Method::PATCH])
                .allow_headers([header::CONTENT_TYPE]),
        )
        .layer(TraceLayer::new_for_http());

    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let listener = TcpListener::bind(address).await?;
    tracing::info!(%address, mock_routes = cfg!(debug_assertions), "Syamz local API started");
    axum::serve(listener, app).await?;
    Ok(())
}

async fn health() -> impl IntoResponse {
    Json(serde_json::json!({"status": "ok", "service": "syamz-garage-mock-api"}))
}

#[cfg(debug_assertions)]
fn mock_routes() -> Router {
    let state = MockState::new();
    Router::new()
        .route("/mock/v1/services/", get(services))
        .route("/mock/v1/me/vehicles/", get(vehicles).post(create_vehicle))
        .route("/mock/v1/me/vehicles/{id}/", axum::routing::patch(update_vehicle_schedule))
        .route("/mock/v1/me/service-history/", get(customer_service_history))
        .route("/mock/v1/me/profile/", get(customer_profile).patch(update_customer_profile))
        .route("/mock/v1/me/data-export/", get(customer_data_export))
        .route("/mock/v1/me/deletion-requests/", get(customer_deletion_requests).post(create_customer_deletion_request))
        .route("/mock/v1/me/notifications/", get(customer_notifications))
        .route("/mock/v1/me/notifications/read-all/", post(mark_all_customer_notifications_read))
        .route("/mock/v1/me/notifications/{id}/read/", post(mark_customer_notification_read))
        .route("/mock/v1/me/estimates/", get(customer_estimates))
        .route("/mock/v1/me/estimates/{id}/decision/", post(decide_customer_estimate))
        .route("/mock/v1/jobs/{job_card_id}/estimate/", get(job_estimate).post(save_job_estimate))
        .route("/mock/v1/jobs/{job_card_id}/estimate/send/", post(send_job_estimate))
        .route("/mock/v1/me/invoices/", get(customer_invoices))
        .route("/mock/v1/me/rewards/", get(customer_rewards))
        .route("/mock/v1/me/offers/", get(customer_offers))
        .route("/mock/v1/me/referrals/", get(customer_referral).post(create_customer_referral))
        .route("/mock/v1/me/support/", get(customer_support).post(create_support_ticket))
        .route("/mock/v1/me/feedback/", get(customer_feedback).post(create_customer_feedback))
        .route("/mock/v1/admin/inventory/parts/", get(inventory_parts).post(create_inventory_part))
        .route("/mock/v1/admin/inventory/parts/{part_id}/adjustments/", post(adjust_inventory_stock))
        .route("/mock/v1/admin/inventory/suppliers/", get(inventory_suppliers).post(create_inventory_supplier))
        .route("/mock/v1/admin/inventory/adjustments/", get(inventory_adjustments))
        .route("/mock/v1/admin/inventory/purchase-orders/", get(purchase_orders).post(create_purchase_order))
        .route("/mock/v1/admin/inventory/purchase-orders/{id}/order/", post(order_purchase_order))
        .route("/mock/v1/admin/inventory/purchase-orders/{id}/receive/", post(receive_purchase_order))
        .route("/mock/v1/admin/inventory/purchase-orders/{id}/cancel/", post(cancel_purchase_order))
        .route("/mock/v1/admin/support/", get(staff_support_tickets))
        .route("/mock/v1/admin/support/assignees/", get(staff_support_assignees))
        .route("/mock/v1/admin/support/{id}/", get(staff_support_ticket).patch(update_staff_support_ticket))
        .route("/mock/v1/admin/offers/", get(staff_offers).post(create_staff_offer))
        .route("/mock/v1/admin/offers/{id}/", get(staff_offer).patch(update_staff_offer))
        .route("/mock/v1/admin/offers/{id}/coupons/", post(create_staff_coupon))
        .route("/mock/v1/admin/rewards/customers/", get(staff_reward_customers))
        .route("/mock/v1/admin/rewards/customers/{customer_id}/loyalty-adjustments/", post(adjust_staff_loyalty_points))
        .route("/mock/v1/admin/leads/", get(staff_leads).post(create_staff_lead))
        .route("/mock/v1/admin/leads/assignees/", get(staff_lead_assignees))
        .route("/mock/v1/admin/leads/{id}/", get(staff_lead).patch(update_staff_lead))
        .route("/mock/v1/admin/campaigns/", get(staff_campaigns).post(create_staff_campaign))
        .route("/mock/v1/admin/campaigns/{id}/", get(staff_campaign).patch(update_staff_campaign))
        .route("/mock/v1/admin/dashboard/", get(dashboard))
        .route("/mock/v1/admin/reports/", get(reports))
        .route("/mock/v1/admin/customers/", get(customers))
        .route("/mock/v1/admin/appointments/", get(appointments))
        .route("/mock/v1/me/appointments/", get(customer_appointments))
        .route("/mock/v1/me/appointments/{id}/cancel/", post(cancel_customer_appointment))
        .route("/mock/v1/me/appointments/{id}/reschedule/", post(reschedule_customer_appointment))
        .route("/mock/v1/admin/jobs/", get(jobs))
        .route("/mock/v1/admin/security/tokens/", get(token_sessions))
        .route("/mock/v1/admin/security/tokens/{id}/revoke/", post(revoke_token))
        .route("/mock/v1/mock-bookings/", post(create_mock_booking))
        .with_state(state)
}

#[cfg(debug_assertions)]
#[derive(Clone)]
struct MockState {
    sessions: Arc<RwLock<HashMap<String, TokenSession>>>,
    vehicles: Arc<RwLock<Vec<MockVehicle>>>,
    customer_appointments: Arc<RwLock<Vec<serde_json::Value>>>,
    profile: Arc<RwLock<serde_json::Value>>,
    data_deletion_requests: Arc<RwLock<Vec<serde_json::Value>>>,
    notifications: Arc<RwLock<Vec<serde_json::Value>>>,
    estimates: Arc<RwLock<HashMap<u64, serde_json::Value>>>,
    invoices: Arc<RwLock<Vec<serde_json::Value>>>,
    support_tickets: Arc<RwLock<Vec<serde_json::Value>>>,
    feedback: Arc<RwLock<Vec<serde_json::Value>>>,
    reward_customers: Arc<RwLock<Vec<serde_json::Value>>>,
    reward_transactions: Arc<RwLock<Vec<serde_json::Value>>>,
    reward_adjustments: Arc<RwLock<HashMap<String, serde_json::Value>>>,
    inventory_parts: Arc<RwLock<Vec<serde_json::Value>>>,
    inventory_suppliers: Arc<RwLock<Vec<serde_json::Value>>>,
    inventory_adjustments: Arc<RwLock<Vec<serde_json::Value>>>,
    purchase_orders: Arc<RwLock<Vec<serde_json::Value>>>,
    offers: Arc<RwLock<Vec<serde_json::Value>>>,
    leads: Arc<RwLock<Vec<serde_json::Value>>>,
    campaigns: Arc<RwLock<Vec<serde_json::Value>>>,
    next_booking: Arc<AtomicU64>,
    next_vehicle: Arc<AtomicU64>,
    next_support_ticket: Arc<AtomicU64>,
    next_feedback: Arc<AtomicU64>,
    next_part: Arc<AtomicU64>,
    next_supplier: Arc<AtomicU64>,
    next_purchase_order: Arc<AtomicU64>,
    next_adjustment: Arc<AtomicU64>,
    next_reward_transaction: Arc<AtomicU64>,
    next_offer: Arc<AtomicU64>,
    next_coupon: Arc<AtomicU64>,
    next_lead: Arc<AtomicU64>,
    next_campaign: Arc<AtomicU64>,
    next_data_deletion_request: Arc<AtomicU64>,
    next_notification: Arc<AtomicU64>,
}

#[cfg(debug_assertions)]
impl MockState {
    fn new() -> Self {
        let now = Utc::now();
        let records = [
            token("101", "Owner", "owner@syamzgarage.test", now - Duration::hours(1), now + Duration::days(6), TokenState::Outstanding),
            token("102", "Service advisor", "advisor@syamzgarage.test", now - Duration::hours(5), now + Duration::days(6), TokenState::Outstanding),
            token("103", "Technician", "tech@syamzgarage.test", now - Duration::days(8), now - Duration::days(1), TokenState::Expired),
            token("104", "Former staff", "former@syamzgarage.test", now - Duration::days(2), now + Duration::days(5), TokenState::Blacklisted),
        ];
        Self {
            sessions: Arc::new(RwLock::new(records.into_iter().map(|item| (item.id.clone(), item)).collect())),
            vehicles: Arc::new(RwLock::new(vec![MockVehicle {
                id: 1,
                make: "Toyota".to_owned(),
                model: "Land Cruiser".to_owned(),
                variant: String::new(),
                year: 2023,
                plate_number: "D 48291".to_owned(),
                emirate: "Dubai".to_owned(),
                current_odometer_km: 28450,
                registration_expiry: None,
                insurance_expiry: None,
                warranty_expiry: None,
                next_service_due_on: None,
                next_service_due_km: None,
                fuel: "petrol".to_owned(),
                created_at: now.to_rfc3339(),
            }])),
            customer_appointments: Arc::new(RwLock::new(vec![serde_json::json!({
                "id": 5101,
                "vehicle": 1,
                "vehicle_summary": "Toyota Land Cruiser · D 48291",
                "service": 1,
                "service_name": "Periodic maintenance",
                "estimated_minutes": 90,
                "scheduled_for": (now + Duration::days(2)).to_rfc3339(),
                "mode": "dropoff",
                "status": "requested",
                "has_job_card": false,
                "customer_notes": "",
                "created_at": now.to_rfc3339()
            })])),
            profile: Arc::new(RwLock::new(serde_json::json!({
                "full_name": "Mariam Ahmed",
                "email": "mariam@syamzgarage.test",
                "phone_number": "+971500000104",
                "whatsapp_number": "+971500000104",
                "preferred_language": "en",
                "marketing_email_consent": false,
                "marketing_sms_consent": false,
                "marketing_whatsapp_consent": false,
                "consent_updated_at": null,
                "updated_at": now.to_rfc3339()
            }))),
            data_deletion_requests: Arc::new(RwLock::new(Vec::new())),
            notifications: Arc::new(RwLock::new(vec![serde_json::json!({
                "id": 1,
                "event": "appointment_confirmed",
                "title": "Appointment confirmed",
                "message": "Your demo appointment has been confirmed.",
                "resource_type": "appointment",
                "resource_id": "5001",
                "created_at": now.to_rfc3339(),
                "read_at": null
            })])),
            estimates: Arc::new(RwLock::new(HashMap::from([(
                301,
                serde_json::json!({
                    "id": 301,
                    "job_card_id": 1046,
                    "service_name": "Brake inspection",
                    "vehicle_summary": "Mercedes GLC · D 62915",
                    "status": "sent",
                    "version_number": 1,
                    "subtotal_aed": "0.00",
                    "discount_aed": "0.00",
                    "tax_aed": "0.00",
                    "total_aed": "0.00",
                    "approved_subtotal_aed": null,
                    "approved_discount_aed": null,
                    "approved_tax_aed": null,
                    "approved_total_aed": null,
                    "items": [
                        {"id": 1, "description": "Demo brake inspection", "quantity": "1.00", "unit_price_aed": "0.00", "discount_aed": "0.00", "tax_aed": "0.00", "line_total_aed": "0.00", "is_labour": true, "customer_approved": null},
                        {"id": 2, "description": "Demo brake pads", "quantity": "1.00", "unit_price_aed": "0.00", "discount_aed": "0.00", "tax_aed": "0.00", "line_total_aed": "0.00", "is_labour": false, "customer_approved": null}
                    ],
                    "revisions": [{"id": 901, "version_number": 1, "subtotal_aed": "0.00", "discount_aed": "0.00", "tax_aed": "0.00", "total_aed": "0.00", "items_snapshot": [], "created_at": now.to_rfc3339()}],
                    "created_at": now.to_rfc3339(),
                    "updated_at": now.to_rfc3339(),
                    "customer_approved_at": null,
                    "customer_decided_at": null
                }),
            )]))),
            invoices: Arc::new(RwLock::new(vec![serde_json::json!({
                "id": 701,
                "invoice_number": "DEMO-000701",
                "service_name": "Periodic maintenance",
                "vehicle_summary": "Toyota Land Cruiser · D 48291",
                "status": "issued",
                "subtotal_aed": "0.00",
                "discount_aed": "0.00",
                "tax_aed": "0.00",
                "total_aed": "0.00",
                "amount_paid_aed": "0.00",
                "balance_due_aed": "0.00",
                "issued_at": now.to_rfc3339(),
                "payments": []
            })])),
            support_tickets: Arc::new(RwLock::new(vec![serde_json::json!({
                "id": 800,
                "customer": 1,
                "customer_name": "Demo customer",
                "customer_email": "customer@syamzgarage.test",
                "customer_phone": "+971500000104",
                "subject": "Booking update",
                "description": "Could you let me know when my vehicle will be ready?",
                "priority": 2,
                "status": "open",
                "assigned_to": null,
                "assigned_to_name": null,
                "assigned_to_email": null,
                "created_at": (now - Duration::hours(3)).to_rfc3339(),
                "updated_at": (now - Duration::hours(3)).to_rfc3339()
            })])),
            feedback: Arc::new(RwLock::new(Vec::new())),
            reward_customers: Arc::new(RwLock::new(vec![
                serde_json::json!({"id": 1, "full_name": "Demo customer", "email": "customer@syamzgarage.test", "points_balance": 480, "loyalty_tier": "silver"}),
                serde_json::json!({"id": 2, "full_name": "Mariam Ahmed", "email": "mariam@syamzgarage.test", "points_balance": 1250, "loyalty_tier": "gold"}),
                serde_json::json!({"id": 3, "full_name": "Omar Hassan", "email": "omar@syamzgarage.test", "points_balance": 80, "loyalty_tier": "bronze"}),
            ])),
            reward_transactions: Arc::new(RwLock::new(vec![serde_json::json!({
                "customer_id": 1, "kind": "earned", "points": 120, "reason": "Demo completed service", "created_at": now.to_rfc3339()
            })])),
            reward_adjustments: Arc::new(RwLock::new(HashMap::new())),
            inventory_parts: Arc::new(RwLock::new(vec![
                serde_json::json!({"id": 1001, "sku": "DEMO-OIL-5W30", "name": "Demo engine oil 5W-30", "compatible_vehicles": "Synthetic example", "cost_aed": "48.00", "selling_price_aed": "72.00", "stock_quantity": 18, "reorder_level": 5, "needs_reorder": false, "is_active": true, "updated_at": now.to_rfc3339()}),
                serde_json::json!({"id": 1002, "sku": "DEMO-FILTER-01", "name": "Demo oil filter", "compatible_vehicles": "Synthetic example", "cost_aed": "12.00", "selling_price_aed": "20.00", "stock_quantity": 2, "reorder_level": 4, "needs_reorder": true, "is_active": true, "updated_at": now.to_rfc3339()}),
            ])),
            inventory_suppliers: Arc::new(RwLock::new(vec![
                serde_json::json!({"id": 1, "name": "Demo parts supplier", "contact_email": "supplier@syamzgarage.test", "contact_phone": "", "is_active": true, "created_at": now.to_rfc3339()}),
            ])),
            inventory_adjustments: Arc::new(RwLock::new(Vec::new())),
            purchase_orders: Arc::new(RwLock::new(Vec::new())),
            offers: Arc::new(RwLock::new(vec![serde_json::json!({
                "id": 1,
                "title": "Demo service offer",
                "description": "Synthetic offer for the local portal preview.",
                "kind": "percentage",
                "value": "10.00",
                "starts_at": (now - Duration::days(1)).to_rfc3339(),
                "ends_at": (now + Duration::days(30)).to_rfc3339(),
                "is_active": true,
                "created_at": now.to_rfc3339(),
                "coupons": [{"id": 101, "code": "DEMO10", "minimum_bill_aed": "0.00", "maximum_discount_aed": "50.00", "total_redemptions_limit": null, "per_customer_limit": 1, "is_active": true, "created_at": now.to_rfc3339()}]
            })])),
            leads: Arc::new(RwLock::new(vec![serde_json::json!({
                "id": 1,
                "name": "Demo web enquiry",
                "email": "lead@syamzgarage.test",
                "phone": "+971500000102",
                "source": "Website",
                "stage": "new",
                "assigned_to": null,
                "assigned_to_name": null,
                "follow_up_at": null,
                "lost_reason": "",
                "created_at": now.to_rfc3339()
            })])),
            campaigns: Arc::new(RwLock::new(vec![serde_json::json!({
                "id": 1,
                "name": "Seasonal service reminder",
                "channel": "email",
                "segment": "Customers due for scheduled maintenance",
                "starts_at": (now + Duration::days(7)).to_rfc3339(),
                "is_active": false,
                "created_at": now.to_rfc3339()
            })])),
            next_booking: Arc::new(AtomicU64::new(5001)),
            next_vehicle: Arc::new(AtomicU64::new(2)),
            next_support_ticket: Arc::new(AtomicU64::new(801)),
            next_feedback: Arc::new(AtomicU64::new(901)),
            next_part: Arc::new(AtomicU64::new(1003)),
            next_supplier: Arc::new(AtomicU64::new(2)),
            next_purchase_order: Arc::new(AtomicU64::new(2001)),
            next_adjustment: Arc::new(AtomicU64::new(3001)),
            next_reward_transaction: Arc::new(AtomicU64::new(1)),
            next_offer: Arc::new(AtomicU64::new(2)),
            next_coupon: Arc::new(AtomicU64::new(102)),
            next_lead: Arc::new(AtomicU64::new(2)),
            next_campaign: Arc::new(AtomicU64::new(2)),
            next_data_deletion_request: Arc::new(AtomicU64::new(1)),
            next_notification: Arc::new(AtomicU64::new(2)),
        }
    }
}

#[cfg(debug_assertions)]
async fn customer_estimates(State(state): State<MockState>) -> Json<serde_json::Value> {
    let estimates = state.estimates.read().await;
    let results: Vec<_> = estimates.values()
        .filter(|estimate| estimate["status"].as_str() != Some("draft"))
        .cloned()
        .collect();
    Json(serde_json::json!({"count": results.len(), "results": results}))
}

#[cfg(debug_assertions)]
async fn customer_profile(State(state): State<MockState>) -> Json<serde_json::Value> {
    Json(state.profile.read().await.clone())
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockCustomerProfileUpdate {
    full_name: Option<String>,
    phone_number: Option<String>,
    whatsapp_number: Option<String>,
    preferred_language: Option<String>,
    marketing_email_consent: Option<bool>,
    marketing_sms_consent: Option<bool>,
    marketing_whatsapp_consent: Option<bool>,
}

#[cfg(debug_assertions)]
async fn update_customer_profile(
    State(state): State<MockState>,
    Json(input): Json<MockCustomerProfileUpdate>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.full_name.as_ref().is_some_and(|value| value.trim().is_empty() || value.chars().count() > 150)
        || input.phone_number.as_ref().is_some_and(|value| value.chars().count() > 32)
        || input.whatsapp_number.as_ref().is_some_and(|value| value.chars().count() > 32)
        || input.preferred_language.as_ref().is_some_and(|value| !["en", "ar", "ml", "hi"].contains(&value.as_str()))
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Check the profile fields and try again."));
    }
    let mut profile = state.profile.write().await;
    let consent_changed = [
        input.marketing_email_consent.map_or(false, |value| profile["marketing_email_consent"].as_bool() != Some(value)),
        input.marketing_sms_consent.map_or(false, |value| profile["marketing_sms_consent"].as_bool() != Some(value)),
        input.marketing_whatsapp_consent.map_or(false, |value| profile["marketing_whatsapp_consent"].as_bool() != Some(value)),
    ].into_iter().any(|changed| changed);
    if let Some(value) = input.full_name { profile["full_name"] = serde_json::json!(value.trim()); }
    if let Some(value) = input.phone_number { profile["phone_number"] = serde_json::json!(value.trim()); }
    if let Some(value) = input.whatsapp_number { profile["whatsapp_number"] = serde_json::json!(value.trim()); }
    if let Some(value) = input.preferred_language { profile["preferred_language"] = serde_json::json!(value); }
    if let Some(value) = input.marketing_email_consent { profile["marketing_email_consent"] = serde_json::json!(value); }
    if let Some(value) = input.marketing_sms_consent { profile["marketing_sms_consent"] = serde_json::json!(value); }
    if let Some(value) = input.marketing_whatsapp_consent { profile["marketing_whatsapp_consent"] = serde_json::json!(value); }
    let updated_at = Utc::now().to_rfc3339();
    profile["updated_at"] = serde_json::json!(updated_at);
    if consent_changed {
        profile["consent_updated_at"] = serde_json::json!(updated_at);
    }
    Ok(Json(profile.clone()))
}

#[cfg(debug_assertions)]
async fn customer_invoices(State(state): State<MockState>) -> Json<serde_json::Value> {
    let invoices = state.invoices.read().await;
    Json(serde_json::json!({"count": invoices.len(), "results": invoices.clone()}))
}

#[cfg(debug_assertions)]
async fn customer_rewards(State(state): State<MockState>) -> Json<serde_json::Value> {
    let now = Utc::now().to_rfc3339();
    let customer = state.reward_customers.read().await.iter()
        .find(|customer| customer["id"].as_u64() == Some(1)).cloned();
    let points_balance = customer.as_ref().and_then(|row| row["points_balance"].as_i64()).unwrap_or(480);
    let tier = customer.as_ref().and_then(|row| row["loyalty_tier"].as_str()).unwrap_or("silver");
    let transactions = state.reward_transactions.read().await.iter()
        .filter(|entry| entry["customer_id"].as_u64() == Some(1))
        .map(|entry| serde_json::json!({
            "kind": entry["kind"], "points": entry["points"], "reason": entry["reason"], "created_at": entry["created_at"]
        }))
        .take(10)
        .collect::<Vec<_>>();
    Json(serde_json::json!({
        "loyalty": {"tier": tier, "points_balance": points_balance, "updated_at": now, "transactions": transactions},
        "wallet": {"balance_aed": "0.00", "updated_at": now, "transactions": []}
    }))
}

#[cfg(debug_assertions)]
async fn customer_offers(State(state): State<MockState>) -> Json<serde_json::Value> {
    let offers = state.offers.read().await;
    let now = Utc::now();
    let results = offers.iter().filter_map(|offer| {
        let starts_at = offer["starts_at"].as_str()?.parse::<DateTime<Utc>>().ok()?;
        let ends_at = offer["ends_at"].as_str()?.parse::<DateTime<Utc>>().ok()?;
        if offer["is_active"].as_bool() != Some(true) || starts_at > now || ends_at < now { return None; }
        let coupons = offer["coupons"].as_array().into_iter().flatten()
            .filter(|coupon| coupon["is_active"].as_bool() != Some(false))
            .map(|coupon| serde_json::json!({
                "code": coupon["code"],
                "minimum_bill_aed": coupon["minimum_bill_aed"],
                "maximum_discount_aed": coupon["maximum_discount_aed"]
            }))
            .collect::<Vec<_>>();
        Some(serde_json::json!({
            "id": offer["id"], "title": offer["title"], "description": offer["description"],
            "kind": offer["kind"], "value": offer["value"], "starts_at": offer["starts_at"],
            "ends_at": offer["ends_at"], "coupons": coupons
        }))
    }).collect::<Vec<_>>();
    Json(serde_json::json!({"count": results.len(), "results": results}))
}

#[cfg(debug_assertions)]
async fn staff_offers(State(state): State<MockState>) -> Json<serde_json::Value> {
    let offers = state.offers.read().await;
    Json(serde_json::json!({"count": offers.len(), "next": null, "previous": null, "results": offers.clone()}))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockRewardCustomerQuery {
    search: Option<String>,
    page: Option<usize>,
    page_size: Option<usize>,
}

#[cfg(debug_assertions)]
async fn staff_reward_customers(
    State(state): State<MockState>,
    Query(query): Query<MockRewardCustomerQuery>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let search = query.search.unwrap_or_default().trim().to_lowercase();
    if !(3..=80).contains(&search.chars().count()) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Enter 3 to 80 characters to find a customer."));
    }
    let customers = state.reward_customers.read().await;
    let matching = customers.iter().filter(|customer| {
        customer["full_name"].as_str().unwrap_or("").to_lowercase().contains(&search)
            || customer["email"].as_str().unwrap_or("").to_lowercase().contains(&search)
    }).cloned().collect::<Vec<_>>();
    let page = query.page.unwrap_or(1).max(1);
    let page_size = query.page_size.unwrap_or(25).clamp(1, 100);
    let start = (page - 1).saturating_mul(page_size);
    let results = matching.iter().skip(start).take(page_size).cloned().collect::<Vec<_>>();
    let next = (start + results.len() < matching.len()).then(|| format!("?page={}&page_size={}&search={}", page + 1, page_size, search));
    let previous = (page > 1).then(|| format!("?page={}&page_size={}&search={}", page - 1, page_size, search));
    Ok(Json(serde_json::json!({"count": matching.len(), "next": next, "previous": previous, "results": results})))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockLoyaltyAdjustmentInput {
    idempotency_key: String,
    points: i32,
    reason: String,
}

#[cfg(debug_assertions)]
fn valid_mock_uuid(value: &str) -> bool {
    value.len() == 36 && value.bytes().enumerate().all(|(index, byte)| {
        if [8, 13, 18, 23].contains(&index) { byte == b'-' } else { byte.is_ascii_hexdigit() }
    })
}

#[cfg(debug_assertions)]
async fn adjust_staff_loyalty_points(
    State(state): State<MockState>,
    Path(customer_id): Path<u64>,
    Json(input): Json<MockLoyaltyAdjustmentInput>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    let reason = input.reason.trim();
    if !valid_mock_uuid(&input.idempotency_key) || !( -1_000_000..=1_000_000).contains(&input.points) || input.points == 0 || reason.is_empty() || reason.chars().count() > 240 {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Points adjustment requires a UUID key, a non-zero change within 1,000,000 points, and a reason."));
    }

    let mut adjustments = state.reward_adjustments.write().await;
    if let Some(prior) = adjustments.get(&input.idempotency_key) {
        let same_payload = prior["customer_id"].as_u64() == Some(customer_id)
            && prior["points"].as_i64() == Some(input.points as i64)
            && prior["reason"].as_str() == Some(reason);
        if !same_payload {
            return Err(mock_error(axum::http::StatusCode::CONFLICT, "This idempotency key was already used for another adjustment."));
        }
        let mut response = prior["response"].clone();
        response["replayed"] = serde_json::json!(true);
        return Ok((axum::http::StatusCode::OK, Json(response)));
    }

    let mut customers = state.reward_customers.write().await;
    let Some(customer) = customers.iter_mut().find(|row| row["id"].as_u64() == Some(customer_id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Customer not found."));
    };
    let current = customer["points_balance"].as_i64().unwrap_or(0);
    let next = current + input.points as i64;
    if !(0..=2_147_483_647).contains(&next) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "This adjustment would exceed the supported points balance."));
    }
    customer["points_balance"] = serde_json::json!(next);
    let customer_result = customer.clone();
    let transaction = serde_json::json!({
        "id": state.next_reward_transaction.fetch_add(1, Ordering::Relaxed),
        "customer_id": customer_id,
        "kind": "adjusted", "points": input.points, "reason": reason,
        "created_at": Utc::now().to_rfc3339()
    });
    state.reward_transactions.write().await.insert(0, transaction.clone());
    let response = serde_json::json!({
        "customer": customer_result,
        "transaction": {"kind": "adjusted", "points": input.points, "reason": reason, "created_at": transaction["created_at"]},
        "points_balance": next, "replayed": false
    });
    adjustments.insert(input.idempotency_key, serde_json::json!({
        "customer_id": customer_id, "points": input.points, "reason": reason, "response": response
    }));
    Ok((axum::http::StatusCode::CREATED, Json(response)))
}

#[cfg(debug_assertions)]
async fn staff_offer(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let offers = state.offers.read().await;
    offers.iter().find(|offer| offer["id"].as_u64() == Some(id)).cloned()
        .map(Json)
        .ok_or_else(|| mock_error(axum::http::StatusCode::NOT_FOUND, "Offer not found."))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockOfferInput {
    title: String,
    description: String,
    kind: String,
    value: String,
    starts_at: String,
    ends_at: String,
    is_active: bool,
}

#[cfg(debug_assertions)]
fn validate_offer_input(input: &MockOfferInput) -> Result<(), &'static str> {
    let value = input.value.parse::<f64>().ok().filter(|value| value.is_finite() && *value >= 0.0)
        .ok_or("Offer value must be a non-negative amount.")?;
    if input.title.trim().is_empty() || input.title.chars().count() > 140 || input.description.chars().count() > 500 {
        return Err("Offer title or description is invalid.");
    }
    if !["percentage", "fixed", "free_addon"].contains(&input.kind.as_str()) {
        return Err("Choose a supported offer type.");
    }
    if input.kind == "percentage" && value > 100.0 { return Err("Percentage offers cannot exceed 100%."); }
    let starts_at = input.starts_at.parse::<DateTime<Utc>>().map_err(|_| "Offer start time is invalid.")?;
    let ends_at = input.ends_at.parse::<DateTime<Utc>>().map_err(|_| "Offer end time is invalid.")?;
    if starts_at >= ends_at { return Err("Offer end time must be later than the start time."); }
    Ok(())
}

#[cfg(debug_assertions)]
async fn create_staff_offer(
    State(state): State<MockState>,
    Json(input): Json<MockOfferInput>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    validate_offer_input(&input).map_err(|message| mock_error(axum::http::StatusCode::BAD_REQUEST, message))?;
    let now = Utc::now().to_rfc3339();
    let offer = serde_json::json!({
        "id": state.next_offer.fetch_add(1, Ordering::Relaxed),
        "title": input.title.trim(), "description": input.description.trim(), "kind": input.kind,
        "value": input.value, "starts_at": input.starts_at, "ends_at": input.ends_at,
        "is_active": input.is_active, "created_at": now, "coupons": []
    });
    state.offers.write().await.insert(0, offer.clone());
    Ok((axum::http::StatusCode::CREATED, Json(offer)))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockOfferUpdate {
    is_active: Option<bool>,
}

#[cfg(debug_assertions)]
async fn update_staff_offer(
    State(state): State<MockState>,
    Path(id): Path<u64>,
    Json(input): Json<MockOfferUpdate>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let Some(is_active) = input.is_active else {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "No supported offer changes were provided."));
    };
    let mut offers = state.offers.write().await;
    let Some(offer) = offers.iter_mut().find(|offer| offer["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Offer not found."));
    };
    offer["is_active"] = serde_json::json!(is_active);
    Ok(Json(offer.clone()))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockCouponInput {
    code: String,
    minimum_bill_aed: String,
    maximum_discount_aed: Option<String>,
    total_redemptions_limit: Option<u32>,
    per_customer_limit: u16,
}

#[cfg(debug_assertions)]
async fn create_staff_coupon(
    State(state): State<MockState>,
    Path(offer_id): Path<u64>,
    Json(input): Json<MockCouponInput>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    let code = input.code.trim().to_ascii_uppercase();
    let minimum = input.minimum_bill_aed.parse::<f64>().ok().filter(|value| value.is_finite() && *value >= 0.0);
    let maximum = input.maximum_discount_aed.as_ref().map(|value| value.parse::<f64>().ok().filter(|amount| amount.is_finite() && *amount >= 0.0));
    if code.len() < 3 || code.len() > 40 || !code.chars().all(|ch| ch.is_ascii_alphanumeric() || ch == '-' || ch == '_')
        || minimum.is_none()
        || maximum.as_ref().is_some_and(Option::is_none)
        || input.per_customer_limit == 0
        || input.total_redemptions_limit.is_some_and(|limit| limit == 0)
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Coupon settings are invalid."));
    }
    let mut offers = state.offers.write().await;
    if offers.iter().any(|offer| offer["coupons"].as_array().into_iter().flatten().any(|coupon| coupon["code"].as_str() == Some(code.as_str()))) {
        return Err(mock_error(axum::http::StatusCode::CONFLICT, "That coupon code already exists."));
    }
    let Some(offer) = offers.iter_mut().find(|offer| offer["id"].as_u64() == Some(offer_id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Offer not found."));
    };
    let coupon = serde_json::json!({
        "id": state.next_coupon.fetch_add(1, Ordering::Relaxed),
        "code": code,
        "minimum_bill_aed": input.minimum_bill_aed,
        "maximum_discount_aed": input.maximum_discount_aed,
        "total_redemptions_limit": input.total_redemptions_limit,
        "per_customer_limit": input.per_customer_limit,
        "is_active": true,
        "created_at": Utc::now().to_rfc3339()
    });
    offer["coupons"].as_array_mut().expect("Offer coupon collection is an array").push(coupon.clone());
    Ok((axum::http::StatusCode::CREATED, Json(coupon)))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockLeadListQuery {
    search: Option<String>,
    stage: Option<String>,
}

#[cfg(debug_assertions)]
async fn staff_leads(
    State(state): State<MockState>,
    Query(query): Query<MockLeadListQuery>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    if query.search.as_ref().is_some_and(|search| search.chars().count() > 100) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Search text must be 100 characters or fewer."));
    }
    let leads = state.leads.read().await;
    let search = query.search.map(|term| term.trim().to_lowercase()).filter(|term| !term.is_empty());
    let results = leads.iter().filter(|lead| {
        query.stage.as_ref().map_or(true, |stage| lead["stage"].as_str() == Some(stage.as_str()))
            && search.as_ref().map_or(true, |term| {
                ["name", "email", "phone"].iter().any(|field| lead[*field].as_str().unwrap_or("").to_lowercase().contains(term.as_str()))
            })
    }).cloned().collect::<Vec<_>>();
    Ok(Json(serde_json::json!({"count": results.len(), "next": null, "previous": null, "results": results})))
}

#[cfg(debug_assertions)]
async fn staff_lead_assignees() -> Json<serde_json::Value> {
    Json(serde_json::json!([
        {"id": 1, "full_name": "Demo Garage Owner", "email": "owner@syamzgarage.test", "role": "owner"},
        {"id": 2, "full_name": "Demo Service Advisor", "email": "advisor@syamzgarage.test", "role": "advisor"},
        {"id": 3, "full_name": "Demo Store Manager", "email": "store@syamzgarage.test", "role": "store_manager"},
        {"id": 4, "full_name": "Demo Marketing Manager", "email": "marketing@syamzgarage.test", "role": "marketing_manager"}
    ]))
}

#[cfg(debug_assertions)]
async fn staff_lead(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let leads = state.leads.read().await;
    leads.iter().find(|lead| lead["id"].as_u64() == Some(id)).cloned()
        .map(Json)
        .ok_or_else(|| mock_error(axum::http::StatusCode::NOT_FOUND, "Lead not found."))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockLeadInput {
    name: String,
    email: String,
    phone: String,
    source: String,
    stage: String,
    assigned_to: Option<u64>,
    follow_up_at: Option<String>,
    lost_reason: String,
}

#[cfg(debug_assertions)]
fn valid_lead_stage(stage: &str) -> bool {
    ["new", "contacted", "quote_sent", "follow_up", "booked", "won", "lost"].contains(&stage)
}

#[cfg(debug_assertions)]
fn mock_assignee(id: u64) -> Option<(&'static str, &'static str)> {
    match id {
        1 => Some(("Demo Garage Owner", "owner@syamzgarage.test")),
        2 => Some(("Demo Service Advisor", "advisor@syamzgarage.test")),
        3 => Some(("Demo Store Manager", "store@syamzgarage.test")),
        4 => Some(("Demo Marketing Manager", "marketing@syamzgarage.test")),
        _ => None,
    }
}

#[cfg(debug_assertions)]
async fn create_staff_lead(
    State(state): State<MockState>,
    Json(input): Json<MockLeadInput>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.name.trim().is_empty() || input.name.chars().count() > 140
        || (input.email.trim().is_empty() && input.phone.trim().is_empty())
        || input.email.chars().count() > 254 || input.phone.chars().count() > 32 || input.source.chars().count() > 40
        || !valid_lead_stage(&input.stage)
        || (input.stage == "lost" && input.lost_reason.trim().is_empty())
        || input.assigned_to.is_some_and(|id| mock_assignee(id).is_none())
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Lead fields are invalid; provide contact details and a valid stage."));
    }
    let assignee = input.assigned_to.and_then(mock_assignee);
    let lead = serde_json::json!({
        "id": state.next_lead.fetch_add(1, Ordering::Relaxed),
        "name": input.name.trim(), "email": input.email.trim(), "phone": input.phone.trim(), "source": input.source.trim(),
        "stage": input.stage, "assigned_to": input.assigned_to,
        "assigned_to_name": assignee.map(|(name, _)| name),
        "follow_up_at": input.follow_up_at, "lost_reason": input.lost_reason.trim(),
        "created_at": Utc::now().to_rfc3339()
    });
    state.leads.write().await.insert(0, lead.clone());
    Ok((axum::http::StatusCode::CREATED, Json(lead)))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockLeadUpdate {
    stage: Option<String>,
    #[serde(default, deserialize_with = "deserialize_present_json")]
    assigned_to: Option<serde_json::Value>,
    #[serde(default, deserialize_with = "deserialize_present_json")]
    follow_up_at: Option<serde_json::Value>,
    lost_reason: Option<String>,
}

#[cfg(debug_assertions)]
fn deserialize_present_json<'de, D>(deserializer: D) -> Result<Option<serde_json::Value>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    Ok(Some(serde_json::Value::deserialize(deserializer)?))
}

#[cfg(debug_assertions)]
async fn update_staff_lead(
    State(state): State<MockState>,
    Path(id): Path<u64>,
    Json(input): Json<MockLeadUpdate>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.stage.as_ref().is_some_and(|stage| !valid_lead_stage(stage)) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose a supported lead stage."));
    }
    if input.assigned_to.as_ref().is_some_and(|value| !value.is_null() && value.as_u64().and_then(mock_assignee).is_none()) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose an active staff member."));
    }
    if input.follow_up_at.as_ref().is_some_and(|value| !value.is_null() && value.as_str().is_none()) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Follow-up date is invalid."));
    }
    let mut leads = state.leads.write().await;
    let Some(lead) = leads.iter_mut().find(|lead| lead["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Lead not found."));
    };
    let final_stage = input.stage.as_deref().unwrap_or(lead["stage"].as_str().unwrap_or("new"));
    let final_lost_reason = input.lost_reason.as_deref().unwrap_or(lead["lost_reason"].as_str().unwrap_or(""));
    if final_stage == "lost" && final_lost_reason.trim().is_empty() {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Add a reason before marking a lead as lost."));
    }
    if let Some(value) = input.stage { lead["stage"] = serde_json::json!(value); }
    if let Some(value) = input.lost_reason { lead["lost_reason"] = serde_json::json!(value); }
    if let Some(value) = input.follow_up_at { lead["follow_up_at"] = value; }
    if let Some(value) = input.assigned_to {
        let assignee = value.as_u64().and_then(mock_assignee);
        lead["assigned_to"] = value;
        lead["assigned_to_name"] = assignee.map_or(serde_json::Value::Null, |(name, _)| serde_json::json!(name));
    }
    Ok(Json(lead.clone()))
}

#[cfg(debug_assertions)]
async fn staff_campaigns(State(state): State<MockState>) -> Json<serde_json::Value> {
    let campaigns = state.campaigns.read().await;
    Json(serde_json::json!({"count": campaigns.len(), "next": null, "previous": null, "results": campaigns.clone()}))
}

#[cfg(debug_assertions)]
async fn staff_campaign(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let campaigns = state.campaigns.read().await;
    campaigns.iter().find(|campaign| campaign["id"].as_u64() == Some(id)).cloned()
        .map(Json)
        .ok_or_else(|| mock_error(axum::http::StatusCode::NOT_FOUND, "Campaign plan not found."))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockCampaignInput {
    name: String,
    channel: String,
    segment: String,
    starts_at: Option<String>,
    is_active: bool,
}

#[cfg(debug_assertions)]
async fn create_staff_campaign(
    State(state): State<MockState>,
    Json(input): Json<MockCampaignInput>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.name.trim().is_empty() || input.name.chars().count() > 140 || input.segment.chars().count() > 120
        || !["email", "sms", "whatsapp"].contains(&input.channel.as_str())
        || input.starts_at.as_ref().is_some_and(|date| date.parse::<DateTime<Utc>>().is_err())
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Campaign plan fields are invalid."));
    }
    let campaign = serde_json::json!({
        "id": state.next_campaign.fetch_add(1, Ordering::Relaxed),
        "name": input.name.trim(), "channel": input.channel, "segment": input.segment.trim(),
        "starts_at": input.starts_at, "is_active": input.is_active, "created_at": Utc::now().to_rfc3339()
    });
    state.campaigns.write().await.insert(0, campaign.clone());
    Ok((axum::http::StatusCode::CREATED, Json(campaign)))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockCampaignUpdate {
    is_active: Option<bool>,
}

#[cfg(debug_assertions)]
async fn update_staff_campaign(
    State(state): State<MockState>,
    Path(id): Path<u64>,
    Json(input): Json<MockCampaignUpdate>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let Some(is_active) = input.is_active else {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "No supported campaign changes were provided."));
    };
    let mut campaigns = state.campaigns.write().await;
    let Some(campaign) = campaigns.iter_mut().find(|campaign| campaign["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Campaign plan not found."));
    };
    campaign["is_active"] = serde_json::json!(is_active);
    Ok(Json(campaign.clone()))
}

#[cfg(debug_assertions)]
async fn customer_referral() -> Json<serde_json::Value> {
    Json(serde_json::json!({"code": "DEMO-SYAMZ-7K2P", "referral_count": 2, "created_at": "2026-11-15T08:00:00Z"}))
}

#[cfg(debug_assertions)]
async fn create_customer_referral() -> (axum::http::StatusCode, Json<serde_json::Value>) {
    (axum::http::StatusCode::CREATED, customer_referral().await)
}

#[cfg(debug_assertions)]
async fn customer_data_export(State(state): State<MockState>) -> Json<serde_json::Value> {
    let profile = state.profile.read().await.clone();
    let vehicles = state.vehicles.read().await.clone();
    Json(serde_json::json!({
        "schema_version": 1,
        "generated_at": Utc::now().to_rfc3339(),
        "demo_data": true,
        "customer": {
            "id": 1,
            "email": profile["email"],
            "full_name": profile["full_name"],
            "phone_number": profile["phone_number"]
        },
        "profile": profile,
        "vehicles": vehicles
    }))
}

#[cfg(debug_assertions)]
async fn customer_deletion_requests(State(state): State<MockState>) -> Json<serde_json::Value> {
    let requests = state.data_deletion_requests.read().await;
    Json(serde_json::json!({"count": requests.len(), "results": requests.clone()}))
}

#[cfg(debug_assertions)]
async fn create_customer_deletion_request(
    State(state): State<MockState>,
    Json(input): Json<serde_json::Value>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    if !input.as_object().is_some_and(|object| object.is_empty()) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "A deletion request does not accept additional fields."));
    }
    let mut requests = state.data_deletion_requests.write().await;
    if let Some(existing) = requests.iter().find(|item| {
        matches!(item["status"].as_str(), Some("requested" | "in_review" | "approved"))
    }) {
        return Ok((axum::http::StatusCode::OK, Json((*existing).clone())));
    }
    let request = serde_json::json!({
        "id": state.next_data_deletion_request.fetch_add(1, Ordering::Relaxed),
        "status": "requested",
        "requested_at": Utc::now().to_rfc3339(),
        "resolved_at": null
    });
    requests.insert(0, request.clone());
    Ok((axum::http::StatusCode::CREATED, Json(request)))
}

#[cfg(debug_assertions)]
async fn customer_notifications(State(state): State<MockState>) -> Json<serde_json::Value> {
    let notifications = state.notifications.read().await;
    Json(serde_json::json!({"count": notifications.len(), "results": notifications.clone()}))
}

#[cfg(debug_assertions)]
async fn mark_customer_notification_read(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let mut notifications = state.notifications.write().await;
    let Some(notification) = notifications.iter_mut().find(|item| item["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Notification not found."));
    };
    if notification["read_at"].is_null() {
        notification["read_at"] = serde_json::json!(Utc::now().to_rfc3339());
    }
    Ok(Json(notification.clone()))
}

#[cfg(debug_assertions)]
async fn mark_all_customer_notifications_read(State(state): State<MockState>) -> Json<serde_json::Value> {
    let mut notifications = state.notifications.write().await;
    let now = Utc::now().to_rfc3339();
    let mut updated = 0;
    for notification in notifications.iter_mut() {
        if notification["read_at"].is_null() {
            notification["read_at"] = serde_json::json!(now);
            updated += 1;
        }
    }
    Json(serde_json::json!({"updated": updated}))
}

#[cfg(debug_assertions)]
async fn customer_support(State(state): State<MockState>) -> Json<serde_json::Value> {
    let tickets = state.support_tickets.read().await;
    Json(serde_json::json!({"count": tickets.len(), "results": tickets.clone()}))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockSupportTicketInput {
    subject: String,
    description: String,
}

#[cfg(debug_assertions)]
async fn create_support_ticket(
    State(state): State<MockState>,
    Json(input): Json<MockSupportTicketInput>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.subject.trim().is_empty() || input.subject.chars().count() > 180 || input.description.trim().is_empty() || input.description.chars().count() > 5000 {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Enter a subject and a message up to 5,000 characters."));
    }
    let now = Utc::now().to_rfc3339();
    let id = state.next_support_ticket.fetch_add(1, Ordering::Relaxed);
    let ticket = serde_json::json!({
        "id": id,
        "customer": 1,
        "customer_name": "Demo customer",
        "customer_email": "customer@syamzgarage.test",
        "customer_phone": "+971500000104",
        "subject": input.subject.trim(),
        "description": input.description.trim(),
        "priority": 2,
        "status": "open",
        "created_at": now,
        "updated_at": now
    });
    state.support_tickets.write().await.insert(0, ticket.clone());
    state.notifications.write().await.insert(0, serde_json::json!({
        "id": state.next_notification.fetch_add(1, Ordering::Relaxed),
        "event": "support_ticket_received",
        "title": "Support request received",
        "message": "The garage received your support request and will follow up.",
        "resource_type": "support_ticket",
        "resource_id": id.to_string(),
        "created_at": now,
        "read_at": null
    }));
    Ok((axum::http::StatusCode::CREATED, Json(ticket)))
}

#[cfg(debug_assertions)]
async fn staff_support_tickets(
    State(state): State<MockState>,
    Query(query): Query<MockSupportListQuery>,
) -> Json<serde_json::Value> {
    let tickets = state.support_tickets.read().await;
    let filtered = tickets.iter().filter(|ticket| {
        query.status.as_ref().map_or(true, |status| ticket["status"].as_str() == Some(status.as_str()))
    }).cloned().collect::<Vec<_>>();
    Json(serde_json::json!({"count": filtered.len(), "next": null, "previous": null, "results": filtered}))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockSupportListQuery {
    status: Option<String>,
}

#[cfg(debug_assertions)]
async fn staff_support_assignees() -> Json<serde_json::Value> {
    Json(serde_json::json!([
        {"id": 1, "full_name": "Demo Garage Owner", "email": "owner@syamzgarage.test", "role": "owner"},
        {"id": 2, "full_name": "Demo Service Advisor", "email": "advisor@syamzgarage.test", "role": "advisor"},
        {"id": 3, "full_name": "Demo Technician", "email": "tech@syamzgarage.test", "role": "technician"}
    ]))
}

#[cfg(debug_assertions)]
async fn staff_support_ticket(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let tickets = state.support_tickets.read().await;
    tickets.iter().find(|ticket| ticket["id"].as_u64() == Some(id)).cloned()
        .map(Json)
        .ok_or_else(|| mock_error(axum::http::StatusCode::NOT_FOUND, "Support ticket not found."))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockSupportTicketUpdate {
    status: Option<String>,
    priority: Option<u8>,
    #[serde(default, deserialize_with = "deserialize_nullable_u64")]
    assigned_to: Option<Option<u64>>,
}

#[cfg(debug_assertions)]
fn deserialize_nullable_u64<'de, D>(deserializer: D) -> Result<Option<Option<u64>>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    Ok(Some(Option::<u64>::deserialize(deserializer)?))
}

#[cfg(debug_assertions)]
async fn update_staff_support_ticket(
    State(state): State<MockState>,
    Path(id): Path<u64>,
    Json(input): Json<MockSupportTicketUpdate>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.status.as_ref().is_some_and(|status| !["open", "in_progress", "resolved", "closed"].contains(&status.as_str()))
        || input.priority.is_some_and(|priority| !(1..=3).contains(&priority))
        || input.assigned_to.flatten().is_some_and(|id| !(1..=3).contains(&id))
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Check the ticket status and priority."));
    }
    let mut tickets = state.support_tickets.write().await;
    let Some(ticket) = tickets.iter_mut().find(|row| row["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Support ticket not found."));
    };
    let status_changed = input.status.as_ref().is_some_and(|status| ticket["status"].as_str() != Some(status.as_str()));
    if let Some(value) = input.status { ticket["status"] = serde_json::json!(value); }
    if let Some(value) = input.priority { ticket["priority"] = serde_json::json!(value); }
    if let Some(assigned_to) = input.assigned_to {
        ticket["assigned_to"] = assigned_to.map_or(serde_json::Value::Null, |id| serde_json::json!(id));
        let assignee = match assigned_to {
            Some(1) => Some(("Demo Garage Owner", "owner@syamzgarage.test")),
            Some(2) => Some(("Demo Service Advisor", "advisor@syamzgarage.test")),
            Some(3) => Some(("Demo Technician", "tech@syamzgarage.test")),
            _ => None,
        };
        ticket["assigned_to_name"] = assignee.map_or(serde_json::Value::Null, |(name, _)| serde_json::json!(name));
        ticket["assigned_to_email"] = assignee.map_or(serde_json::Value::Null, |(_, email)| serde_json::json!(email));
    }
    ticket["updated_at"] = serde_json::json!(Utc::now().to_rfc3339());
    let updated_ticket = ticket.clone();
    let status_label = updated_ticket["status"].as_str().unwrap_or("updated").replace('_', " ");
    drop(tickets);
    if status_changed {
        state.notifications.write().await.insert(0, serde_json::json!({
            "id": state.next_notification.fetch_add(1, Ordering::Relaxed),
            "event": "support_ticket_status",
            "title": "Support request updated",
            "message": format!("Your support request is now {status_label}."),
            "resource_type": "support_ticket",
            "resource_id": id.to_string(),
            "created_at": Utc::now().to_rfc3339(),
            "read_at": null
        }));
    }
    Ok(Json(updated_ticket))
}

#[cfg(debug_assertions)]
async fn customer_feedback(State(state): State<MockState>) -> Json<serde_json::Value> {
    let feedback = state.feedback.read().await;
    Json(serde_json::json!({"count": feedback.len(), "results": feedback.clone()}))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockFeedbackInput {
    job_card: u64,
    rating: u8,
    #[serde(default)]
    comment: String,
}

#[cfg(debug_assertions)]
async fn create_customer_feedback(
    State(state): State<MockState>,
    Json(input): Json<MockFeedbackInput>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.job_card != 1044 || !(1..=5).contains(&input.rating) || input.comment.chars().count() > 1500 {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose the delivered demo job and a rating from 1 to 5."));
    }
    let mut feedback = state.feedback.write().await;
    if feedback.iter().any(|review| review["job_card"].as_u64() == Some(input.job_card)) {
        return Err(mock_error(axum::http::StatusCode::CONFLICT, "This demo job has already been reviewed."));
    }
    let review = serde_json::json!({
        "id": state.next_feedback.fetch_add(1, Ordering::Relaxed),
        "job_card": input.job_card,
        "rating": input.rating,
        "comment": input.comment.trim(),
        "created_at": Utc::now().to_rfc3339()
    });
    feedback.insert(0, review.clone());
    Ok((axum::http::StatusCode::CREATED, Json(review)))
}

#[cfg(debug_assertions)]
fn valid_demo_amount(value: &str, allow_zero: bool) -> bool {
    value.parse::<f64>().is_ok_and(|amount| amount.is_finite() && if allow_zero { amount >= 0.0 } else { amount > 0.0 })
}

#[cfg(debug_assertions)]
#[derive(Deserialize, Default)]
struct MockInventoryQuery {
    low_stock: Option<bool>,
    page: Option<usize>,
    page_size: Option<usize>,
}

#[cfg(debug_assertions)]
async fn inventory_parts(
    State(state): State<MockState>,
    Query(query): Query<MockInventoryQuery>,
) -> Json<serde_json::Value> {
    let parts = state.inventory_parts.read().await;
    let mut rows: Vec<_> = parts.iter()
        .filter(|part| query.low_stock != Some(true) || part["needs_reorder"].as_bool() == Some(true))
        .cloned()
        .collect();
    let count = rows.len();
    rows.sort_by(|left, right| left["name"].as_str().cmp(&right["name"].as_str()));
    let page_size = query.page_size.unwrap_or(25).clamp(1, 100);
    let page = query.page.unwrap_or(1).max(1);
    let start = page.saturating_sub(1).saturating_mul(page_size);
    let results: Vec<_> = rows.into_iter().skip(start).take(page_size).collect();
    Json(serde_json::json!({"count": count, "results": results}))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockCreatePart {
    sku: String,
    name: String,
    #[serde(default)]
    compatible_vehicles: String,
    cost_aed: String,
    selling_price_aed: String,
    reorder_level: u64,
}

#[cfg(debug_assertions)]
async fn create_inventory_part(
    State(state): State<MockState>,
    Json(input): Json<MockCreatePart>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    let sku = input.sku.trim().to_uppercase();
    let name = input.name.trim();
    if sku.is_empty() || sku.chars().count() > 64 || name.is_empty() || name.chars().count() > 160
        || input.compatible_vehicles.chars().count() > 500
        || !valid_demo_amount(&input.cost_aed, true) || !valid_demo_amount(&input.selling_price_aed, true)
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Check the part fields and try again."));
    }
    let mut parts = state.inventory_parts.write().await;
    if parts.iter().any(|part| part["sku"].as_str().is_some_and(|value| value.eq_ignore_ascii_case(&sku))) {
        return Err(mock_error(axum::http::StatusCode::CONFLICT, "A part with this SKU already exists."));
    }
    let part = serde_json::json!({
        "id": state.next_part.fetch_add(1, Ordering::Relaxed),
        "sku": sku,
        "name": name,
        "compatible_vehicles": input.compatible_vehicles.trim(),
        "cost_aed": input.cost_aed,
        "selling_price_aed": input.selling_price_aed,
        "stock_quantity": 0,
        "reorder_level": input.reorder_level,
        "needs_reorder": true,
        "is_active": true,
        "updated_at": Utc::now().to_rfc3339()
    });
    parts.push(part.clone());
    Ok((axum::http::StatusCode::CREATED, Json(part)))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockStockAdjustment {
    idempotency_key: String,
    quantity_delta: i64,
    reason: String,
}

#[cfg(debug_assertions)]
async fn adjust_inventory_stock(
    State(state): State<MockState>,
    Path(part_id): Path<u64>,
    Json(input): Json<MockStockAdjustment>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    let reason = input.reason.trim();
    if input.idempotency_key.len() != 36 || input.quantity_delta == 0 || input.quantity_delta.abs() > 100000
        || reason.is_empty() || reason.chars().count() > 240
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Enter a valid idempotency key, quantity change, and reason."));
    }
    let mut parts = state.inventory_parts.write().await;
    let mut adjustments = state.inventory_adjustments.write().await;
    if let Some(existing) = adjustments.iter().find(|row| row["idempotency_key"] == input.idempotency_key) {
        if existing["part"].as_u64() == Some(part_id)
            && existing["quantity_delta"].as_i64() == Some(input.quantity_delta)
            && existing["reason"].as_str() == Some(reason)
        {
            return Ok((axum::http::StatusCode::OK, Json(serde_json::json!({
                "adjustment": existing.clone(),
                "stock_quantity": existing["stock_quantity_after"].clone()
            }))));
        }
        return Err(mock_error(axum::http::StatusCode::CONFLICT, "This key was already used for another stock change."));
    }
    let Some(part) = parts.iter_mut().find(|row| row["id"].as_u64() == Some(part_id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Inventory part not found."));
    };
    let current = part["stock_quantity"].as_u64().unwrap_or(0) as i64;
    let next = current + input.quantity_delta;
    if next < 0 {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Stock cannot fall below zero."));
    }
    part["stock_quantity"] = serde_json::json!(next);
    part["needs_reorder"] = serde_json::json!(next as u64 <= part["reorder_level"].as_u64().unwrap_or(0));
    part["updated_at"] = serde_json::json!(Utc::now().to_rfc3339());
    let adjustment = serde_json::json!({
        "id": state.next_adjustment.fetch_add(1, Ordering::Relaxed),
        "part": part_id,
        "part_sku": part["sku"].clone(),
        "purchase_order": null,
        "quantity_delta": input.quantity_delta,
        "stock_quantity_after": next,
        "reason": reason,
        "idempotency_key": input.idempotency_key,
        "performed_by": "owner@syamzgarage.test",
        "created_at": Utc::now().to_rfc3339()
    });
    adjustments.insert(0, adjustment.clone());
    Ok((axum::http::StatusCode::CREATED, Json(serde_json::json!({"adjustment": adjustment, "stock_quantity": next}))))
}

#[cfg(debug_assertions)]
async fn inventory_adjustments(State(state): State<MockState>) -> Json<serde_json::Value> {
    let adjustments = state.inventory_adjustments.read().await;
    Json(serde_json::json!({"count": adjustments.len(), "results": adjustments.clone()}))
}

#[cfg(debug_assertions)]
async fn inventory_suppliers(State(state): State<MockState>) -> Json<serde_json::Value> {
    let suppliers = state.inventory_suppliers.read().await;
    Json(serde_json::json!({"count": suppliers.len(), "results": suppliers.clone()}))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockCreateSupplier {
    name: String,
    #[serde(default)]
    contact_email: String,
    #[serde(default)]
    contact_phone: String,
}

#[cfg(debug_assertions)]
async fn create_inventory_supplier(
    State(state): State<MockState>,
    Json(input): Json<MockCreateSupplier>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    let name = input.name.trim();
    if name.is_empty() || name.chars().count() > 160 || input.contact_email.chars().count() > 254 || input.contact_phone.chars().count() > 32 {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Check the supplier details and try again."));
    }
    let mut suppliers = state.inventory_suppliers.write().await;
    if suppliers.iter().any(|supplier| supplier["name"].as_str().is_some_and(|value| value.eq_ignore_ascii_case(name))) {
        return Err(mock_error(axum::http::StatusCode::CONFLICT, "A supplier with this name already exists."));
    }
    let supplier = serde_json::json!({
        "id": state.next_supplier.fetch_add(1, Ordering::Relaxed),
        "name": name,
        "contact_email": input.contact_email.trim(),
        "contact_phone": input.contact_phone.trim(),
        "is_active": true,
        "created_at": Utc::now().to_rfc3339()
    });
    suppliers.push(supplier.clone());
    Ok((axum::http::StatusCode::CREATED, Json(supplier)))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockPurchaseOrderLineInput {
    part: u64,
    quantity: u64,
    unit_cost_aed: String,
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockCreatePurchaseOrder {
    supplier: u64,
    expected_at: Option<String>,
    items: Vec<MockPurchaseOrderLineInput>,
}

#[cfg(debug_assertions)]
async fn purchase_orders(State(state): State<MockState>) -> Json<serde_json::Value> {
    let orders = state.purchase_orders.read().await;
    Json(serde_json::json!({"count": orders.len(), "results": orders.clone()}))
}

#[cfg(debug_assertions)]
async fn create_purchase_order(
    State(state): State<MockState>,
    Json(input): Json<MockCreatePurchaseOrder>,
) -> Result<(axum::http::StatusCode, Json<serde_json::Value>), (axum::http::StatusCode, Json<serde_json::Value>)> {
    if input.items.is_empty() || input.items.len() > 100 || input.items.iter().any(|line| line.quantity == 0 || line.quantity > 100000 || !valid_demo_amount(&line.unit_cost_aed, false)) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Add 1 to 100 valid purchase-order lines."));
    }
    let supplier = state.inventory_suppliers.read().await.iter()
        .find(|row| row["id"].as_u64() == Some(input.supplier) && row["is_active"].as_bool() == Some(true))
        .cloned();
    let Some(supplier) = supplier else { return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose an active supplier.")); };
    let parts = state.inventory_parts.read().await;
    let mut unique_parts = std::collections::HashSet::new();
    let mut order_lines = Vec::new();
    for (index, line) in input.items.into_iter().enumerate() {
        if !unique_parts.insert(line.part) {
            return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Add each part once and combine its quantity."));
        }
        let Some(part) = parts.iter().find(|row| row["id"].as_u64() == Some(line.part) && row["is_active"].as_bool() == Some(true)) else {
            return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose an active inventory part."));
        };
        order_lines.push(serde_json::json!({
            "id": index + 1,
            "part": line.part,
            "part_sku": part["sku"].clone(),
            "part_name": part["name"].clone(),
            "quantity": line.quantity,
            "unit_cost_aed": line.unit_cost_aed
        }));
    }
    drop(parts);
    let id = state.next_purchase_order.fetch_add(1, Ordering::Relaxed);
    let order = serde_json::json!({
        "id": id,
        "supplier": input.supplier,
        "supplier_name": supplier["name"].clone(),
        "status": "draft",
        "created_by_email": "owner@syamzgarage.test",
        "ordered_at": null,
        "expected_at": input.expected_at,
        "created_at": Utc::now().to_rfc3339(),
        "items": order_lines
    });
    state.purchase_orders.write().await.insert(0, order.clone());
    Ok((axum::http::StatusCode::CREATED, Json(order)))
}

#[cfg(debug_assertions)]
async fn order_purchase_order(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let mut orders = state.purchase_orders.write().await;
    let Some(order) = orders.iter_mut().find(|row| row["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Purchase order not found."));
    };
    let current_status = order["status"].as_str().unwrap_or_default().to_owned();
    match current_status.as_str() {
        Some("ordered") => Ok(Json(order.clone())),
        Some("draft") => {
            order["status"] = serde_json::json!("ordered");
            order["ordered_at"] = serde_json::json!(Utc::now().to_rfc3339());
            Ok(Json(order.clone()))
        }
        _ => Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Only draft purchase orders can be ordered.")),
    }
}

#[cfg(debug_assertions)]
async fn receive_purchase_order(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let mut orders = state.purchase_orders.write().await;
    let Some(order_index) = orders.iter().position(|row| row["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Purchase order not found."));
    };
    if orders[order_index]["status"].as_str() == Some("received") {
        return Ok(Json(orders[order_index].clone()));
    }
    if orders[order_index]["status"].as_str() != Some("ordered") {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Only ordered purchase orders can be received."));
    }
    let order = orders[order_index].clone();
    let lines = order["items"].as_array().cloned().unwrap_or_default();
    let mut parts = state.inventory_parts.write().await;
    let mut adjustments = state.inventory_adjustments.write().await;
    for line in lines {
        let part_id = line["part"].as_u64().unwrap_or(0);
        let quantity = line["quantity"].as_u64().unwrap_or(0);
        let Some(part) = parts.iter_mut().find(|row| row["id"].as_u64() == Some(part_id)) else {
            return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Purchase-order part not found."));
        };
        let next = part["stock_quantity"].as_u64().unwrap_or(0) + quantity;
        part["stock_quantity"] = serde_json::json!(next);
        part["needs_reorder"] = serde_json::json!(next <= part["reorder_level"].as_u64().unwrap_or(0));
        part["updated_at"] = serde_json::json!(Utc::now().to_rfc3339());
        adjustments.insert(0, serde_json::json!({
            "id": state.next_adjustment.fetch_add(1, Ordering::Relaxed),
            "part": part_id,
            "part_sku": part["sku"].clone(),
            "purchase_order": id,
            "quantity_delta": quantity,
            "stock_quantity_after": next,
            "reason": format!("Received purchase order {id}."),
            "idempotency_key": format!("mock-po-{id}-part-{part_id}"),
            "performed_by": "owner@syamzgarage.test",
            "created_at": Utc::now().to_rfc3339()
        }));
    }
    orders[order_index]["status"] = serde_json::json!("received");
    Ok(Json(orders[order_index].clone()))
}

#[cfg(debug_assertions)]
async fn cancel_purchase_order(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let mut orders = state.purchase_orders.write().await;
    let Some(order) = orders.iter_mut().find(|row| row["id"].as_u64() == Some(id)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Purchase order not found."));
    };
    let current_status = order["status"].as_str().unwrap_or_default().to_owned();
    match current_status.as_str() {
        Some("cancelled") => Ok(Json(order.clone())),
        Some("draft" | "ordered") => {
            order["status"] = serde_json::json!("cancelled");
            Ok(Json(order.clone()))
        }
        _ => Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Received stock cannot be cancelled.")),
    }
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockEstimateDecision {
    decision: String,
    #[serde(default)]
    approved_item_ids: Option<Vec<u64>>,
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockEstimateLineInput {
    description: String,
    quantity: String,
    unit_price_aed: String,
    #[serde(default = "zero_amount")]
    discount_aed: String,
    #[serde(default = "zero_amount")]
    tax_aed: String,
    #[serde(default)]
    is_labour: bool,
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockEstimateWrite {
    items: Vec<MockEstimateLineInput>,
}

#[cfg(debug_assertions)]
fn zero_amount() -> String {
    "0.00".to_owned()
}

#[cfg(debug_assertions)]
fn mock_job_number(job_card_id: &str) -> Option<u64> {
    job_card_id.rsplit('-').next()?.parse().ok()
}

#[cfg(debug_assertions)]
fn mock_error(status: axum::http::StatusCode, detail: &str) -> (axum::http::StatusCode, Json<serde_json::Value>) {
    (status, Json(serde_json::json!({"detail": detail})))
}

#[cfg(debug_assertions)]
async fn job_estimate(
    State(state): State<MockState>,
    Path(job_card_id): Path<String>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let Some(job_number) = mock_job_number(&job_card_id) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Job card not found."));
    };
    let estimates = state.estimates.read().await;
    estimates
        .values()
        .find(|estimate| estimate["job_card_id"].as_u64() == Some(job_number))
        .cloned()
        .map(Json)
        .ok_or_else(|| mock_error(axum::http::StatusCode::NOT_FOUND, "Estimate not found."))
}

#[cfg(debug_assertions)]
async fn save_job_estimate(
    State(state): State<MockState>,
    Path(job_card_id): Path<String>,
    Json(input): Json<MockEstimateWrite>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let Some(job_number) = mock_job_number(&job_card_id) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Job card not found."));
    };
    if input.items.is_empty() || input.items.len() > 100 {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Add between 1 and 100 estimate lines."));
    }

    let mut line_values = Vec::with_capacity(input.items.len());
    let mut subtotal = 0.0_f64;
    let mut discount = 0.0_f64;
    let mut tax = 0.0_f64;
    for (index, item) in input.items.iter().enumerate() {
        let parsed = (
            item.quantity.parse::<f64>(),
            item.unit_price_aed.parse::<f64>(),
            item.discount_aed.parse::<f64>(),
            item.tax_aed.parse::<f64>(),
        );
        let (Ok(quantity), Ok(unit_price), Ok(line_discount), Ok(line_tax)) = parsed else {
            return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Enter valid numeric values for each estimate line."));
        };
        let line_subtotal = (quantity * unit_price * 100.0).round() / 100.0;
        if item.description.trim().is_empty() || quantity <= 0.0 || unit_price < 0.0 || line_discount < 0.0 || line_tax < 0.0 || line_discount > line_subtotal {
            return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Check each estimate description, quantity, price, discount and tax."));
        }
        subtotal += line_subtotal;
        discount += line_discount;
        tax += line_tax;
        line_values.push(serde_json::json!({
            "id": index as u64 + 1,
            "description": item.description.trim(),
            "quantity": format!("{quantity:.2}"),
            "unit_price_aed": format!("{unit_price:.2}"),
            "discount_aed": format!("{line_discount:.2}"),
            "tax_aed": format!("{line_tax:.2}"),
            "line_total_aed": format!("{:.2}", line_subtotal - line_discount + line_tax),
            "is_labour": item.is_labour,
            "customer_approved": serde_json::Value::Null
        }));
    }
    let subtotal = (subtotal * 100.0).round() / 100.0;
    let discount = (discount * 100.0).round() / 100.0;
    let tax = (tax * 100.0).round() / 100.0;
    let total = (subtotal - discount + tax) * 100.0_f64;
    let total = total.round() / 100.0;
    let now = Utc::now().to_rfc3339();

    let mut estimates = state.estimates.write().await;
    let existing_id = estimates.iter()
        .find(|(_, estimate)| estimate["job_card_id"].as_u64() == Some(job_number))
        .map(|(id, _)| *id);
    if let Some(id) = existing_id {
        let estimate = estimates.get_mut(&id).expect("existing estimate was found");
        if !matches!(estimate["status"].as_str(), Some("draft" | "rejected")) {
            return Err(mock_error(axum::http::StatusCode::CONFLICT, "A sent or approved estimate cannot be edited."));
        }
        let version = estimate["version_number"].as_u64().unwrap_or(1) + 1;
        let revision = serde_json::json!({
            "id": version + 900,
            "version_number": version,
            "subtotal_aed": format!("{subtotal:.2}"),
            "discount_aed": format!("{discount:.2}"),
            "tax_aed": format!("{tax:.2}"),
            "total_aed": format!("{total:.2}"),
            "items_snapshot": line_values,
            "created_at": now
        });
        estimate["version_number"] = serde_json::json!(version);
        estimate["status"] = serde_json::json!("draft");
        estimate["subtotal_aed"] = serde_json::json!(format!("{subtotal:.2}"));
        estimate["discount_aed"] = serde_json::json!(format!("{discount:.2}"));
        estimate["tax_aed"] = serde_json::json!(format!("{tax:.2}"));
        estimate["total_aed"] = serde_json::json!(format!("{total:.2}"));
        estimate["approved_subtotal_aed"] = serde_json::Value::Null;
        estimate["approved_discount_aed"] = serde_json::Value::Null;
        estimate["approved_tax_aed"] = serde_json::Value::Null;
        estimate["approved_total_aed"] = serde_json::Value::Null;
        estimate["items"] = serde_json::json!(line_values);
        estimate["revisions"].as_array_mut().map(|rows| rows.push(revision));
        estimate["updated_at"] = serde_json::json!(now);
        return Ok(Json(estimate.clone()));
    }

    let estimate_id = job_number + 1000;
    let snapshot = serde_json::json!({
        "id": 1900 + job_number,
        "version_number": 1,
        "subtotal_aed": format!("{subtotal:.2}"),
        "discount_aed": format!("{discount:.2}"),
        "tax_aed": format!("{tax:.2}"),
        "total_aed": format!("{total:.2}"),
        "items_snapshot": line_values,
        "created_at": now
    });
    let estimate = serde_json::json!({
        "id": estimate_id,
        "job_card_id": job_number,
        "service_name": "Workshop inspection",
        "vehicle_summary": "Local demo vehicle",
        "status": "draft",
        "version_number": 1,
        "subtotal_aed": format!("{subtotal:.2}"),
        "discount_aed": format!("{discount:.2}"),
        "tax_aed": format!("{tax:.2}"),
        "total_aed": format!("{total:.2}"),
        "approved_subtotal_aed": null,
        "approved_discount_aed": null,
        "approved_tax_aed": null,
        "approved_total_aed": null,
        "items": line_values,
        "revisions": [snapshot],
        "created_at": now,
        "updated_at": now,
        "customer_approved_at": null,
        "customer_decided_at": null
    });
    estimates.insert(estimate_id, estimate.clone());
    Ok(Json(estimate))
}

#[cfg(debug_assertions)]
async fn send_job_estimate(
    State(state): State<MockState>,
    Path(job_card_id): Path<String>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let Some(job_number) = mock_job_number(&job_card_id) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Job card not found."));
    };
    let mut estimates = state.estimates.write().await;
    let Some(estimate) = estimates.values_mut()
        .find(|estimate| estimate["job_card_id"].as_u64() == Some(job_number)) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Save an estimate before sending it."));
    };
    if estimate["status"].as_str() != Some("draft") || estimate["items"].as_array().map_or(true, Vec::is_empty) {
        return Err(mock_error(axum::http::StatusCode::CONFLICT, "Only a complete draft estimate can be sent."));
    }
    estimate["status"] = serde_json::json!("sent");
    estimate["updated_at"] = serde_json::json!(Utc::now().to_rfc3339());
    Ok(Json(estimate.clone()))
}

#[cfg(debug_assertions)]
async fn decide_customer_estimate(
    State(state): State<MockState>,
    Path(id): Path<u64>,
    Json(input): Json<MockEstimateDecision>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    if !["approved", "rejected"].contains(&input.decision.as_str()) {
        return Err((
            axum::http::StatusCode::BAD_REQUEST,
            Json(serde_json::json!({"detail": "Choose approved or rejected."})),
        ));
    }

    let mut estimates = state.estimates.write().await;
    let Some(estimate) = estimates.get_mut(&id) else {
        return Err((
            axum::http::StatusCode::NOT_FOUND,
            Json(serde_json::json!({"detail": "Estimate not found."})),
        ));
    };
    if estimate["status"].as_str() != Some("sent") {
        return Err((
            axum::http::StatusCode::CONFLICT,
            Json(serde_json::json!({"detail": "This estimate is no longer awaiting your decision."})),
        ));
    }

    let valid_ids: Vec<u64> = estimate["items"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|item| item["id"].as_u64())
        .collect();
    let approved_ids = if input.decision == "approved" {
        input.approved_item_ids.unwrap_or_else(|| valid_ids.clone())
    } else {
        if input.approved_item_ids.is_some() {
            return Err((
                axum::http::StatusCode::BAD_REQUEST,
                Json(serde_json::json!({"detail": "A rejected estimate cannot include approved items."})),
            ));
        }
        Vec::new()
    };
    let approved = input.decision == "approved";
    if (approved && approved_ids.is_empty())
        || approved_ids.len() != approved_ids.iter().collect::<std::collections::HashSet<_>>().len()
        || approved_ids.iter().any(|item_id| !valid_ids.contains(item_id))
    {
        return Err((
            axum::http::StatusCode::BAD_REQUEST,
            Json(serde_json::json!({"detail": "Choose valid estimate items to approve."})),
        ));
    }

    let timestamp = Utc::now().to_rfc3339();
    let next_status = if !approved {
        "rejected"
    } else if approved_ids.len() == valid_ids.len() {
        "approved"
    } else {
        "partially_approved"
    };
    estimate["status"] = serde_json::json!(next_status);
    estimate["updated_at"] = serde_json::json!(&timestamp);
    estimate["customer_approved_at"] = if approved { serde_json::json!(&timestamp) } else { serde_json::Value::Null };
    estimate["customer_decided_at"] = serde_json::json!(&timestamp);
    let mut approved_subtotal = 0.0_f64;
    let mut approved_discount = 0.0_f64;
    let mut approved_tax = 0.0_f64;
    if let Some(items) = estimate["items"].as_array_mut() {
        for item in items {
            let item_approved = item["id"]
                .as_u64()
                .is_some_and(|item_id| approved && approved_ids.contains(&item_id));
            item["customer_approved"] = serde_json::json!(item_approved);
            if item_approved {
                let quantity = item["quantity"].as_str().and_then(|value| value.parse::<f64>().ok()).unwrap_or(0.0);
                let unit_price = item["unit_price_aed"].as_str().and_then(|value| value.parse::<f64>().ok()).unwrap_or(0.0);
                let discount = item["discount_aed"].as_str().and_then(|value| value.parse::<f64>().ok()).unwrap_or(0.0);
                let tax = item["tax_aed"].as_str().and_then(|value| value.parse::<f64>().ok()).unwrap_or(0.0);
                approved_subtotal += (quantity * unit_price * 100.0).round() / 100.0;
                approved_discount += discount;
                approved_tax += tax;
            }
        }
    }
    approved_subtotal = (approved_subtotal * 100.0).round() / 100.0;
    approved_discount = (approved_discount * 100.0).round() / 100.0;
    approved_tax = (approved_tax * 100.0).round() / 100.0;
    estimate["approved_subtotal_aed"] = serde_json::json!(format!("{approved_subtotal:.2}"));
    estimate["approved_discount_aed"] = serde_json::json!(format!("{approved_discount:.2}"));
    estimate["approved_tax_aed"] = serde_json::json!(format!("{approved_tax:.2}"));
    estimate["approved_total_aed"] = serde_json::json!(format!("{:.2}", approved_subtotal - approved_discount + approved_tax));
    let result = estimate.clone();
    drop(estimates);
    Ok(Json(result))
}

#[cfg(debug_assertions)]
#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "snake_case")]
enum TokenState {
    Outstanding,
    Blacklisted,
    Expired,
}

#[cfg(debug_assertions)]
#[derive(Clone, Serialize)]
struct MockVehicle {
    id: u64,
    make: String,
    model: String,
    variant: String,
    year: u16,
    plate_number: String,
    emirate: String,
    current_odometer_km: u32,
    registration_expiry: Option<String>,
    insurance_expiry: Option<String>,
    warranty_expiry: Option<String>,
    next_service_due_on: Option<String>,
    next_service_due_km: Option<u32>,
    fuel: String,
    created_at: String,
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockVehicleInput {
    make: String,
    model: String,
    #[serde(default)]
    variant: String,
    year: u16,
    plate_number: String,
    #[serde(default)]
    emirate: String,
    #[serde(default)]
    current_odometer_km: u32,
    #[serde(default)]
    registration_expiry: Option<String>,
    #[serde(default)]
    insurance_expiry: Option<String>,
    #[serde(default)]
    warranty_expiry: Option<String>,
    #[serde(default)]
    next_service_due_on: Option<String>,
    #[serde(default)]
    next_service_due_km: Option<u32>,
    #[serde(default = "default_fuel")]
    fuel: String,
}

#[cfg(debug_assertions)]
fn default_fuel() -> String {
    "petrol".to_owned()
}

#[cfg(debug_assertions)]
async fn vehicles(State(state): State<MockState>) -> Json<serde_json::Value> {
    let vehicles = state.vehicles.read().await;
    Json(serde_json::json!({"count": vehicles.len(), "results": vehicles.clone()}))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockServiceHistoryQuery {
    page: Option<u32>,
    vehicle: Option<u64>,
    from: Option<String>,
    to: Option<String>,
}

#[cfg(debug_assertions)]
async fn customer_service_history(
    Query(query): Query<MockServiceHistoryQuery>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let date_from = query.from.as_deref().map(|value| {
        NaiveDate::parse_from_str(value, "%Y-%m-%d")
            .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Use a valid from date in YYYY-MM-DD format."))
    }).transpose()?;
    let date_to = query.to.as_deref().map(|value| {
        NaiveDate::parse_from_str(value, "%Y-%m-%d")
            .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Use a valid to date in YYYY-MM-DD format."))
    }).transpose()?;
    if date_from.zip(date_to).is_some_and(|(start, end)| start > end) {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose an end date on or after the start date."));
    }
    let delivered_date = NaiveDate::from_ymd_opt(2026, 10, 22).expect("fixed demo date is valid");
    let matches_filters = query.vehicle.map_or(true, |vehicle| vehicle == 1)
        && date_from.map_or(true, |start| delivered_date >= start)
        && date_to.map_or(true, |end| delivered_date <= end);
    let results = if matches_filters && query.page.unwrap_or(1) == 1 {
        vec![serde_json::json!({
            "id": 1040,
            "vehicle": 1,
            "service_name": "Periodic maintenance",
            "vehicle_summary": "Toyota Land Cruiser · D 48291",
            "delivered_at": "2026-10-22T10:30:00Z",
            "timeline": [
                {"status": "Checked-in", "created_at": "2026-10-22T06:15:00Z"},
                {"status": "Inspection", "created_at": "2026-10-22T06:40:00Z"},
                {"status": "Estimate ready", "created_at": "2026-10-22T07:05:00Z"},
                {"status": "Approved", "created_at": "2026-10-22T07:35:00Z"},
                {"status": "Work in progress", "created_at": "2026-10-22T07:50:00Z"},
                {"status": "Quality check", "created_at": "2026-10-22T09:40:00Z"},
                {"status": "Ready", "created_at": "2026-10-22T10:05:00Z"},
                {"status": "Invoice and payment", "created_at": "2026-10-22T10:18:00Z"},
                {"status": "Delivered", "created_at": "2026-10-22T10:30:00Z"}
            ]
        })]
    } else {
        Vec::new()
    };
    Ok(Json(serde_json::json!({
        "count": if matches_filters { 1 } else { 0 },
        "next": null,
        "previous": null,
        "results": results
    })))
}

#[cfg(debug_assertions)]
fn valid_mock_vehicle_date(value: &Option<String>) -> bool {
    value.as_ref().map_or(true, |date| NaiveDate::parse_from_str(date, "%Y-%m-%d").is_ok())
}

#[cfg(debug_assertions)]
async fn create_vehicle(
    State(state): State<MockState>,
    Json(input): Json<MockVehicleInput>,
) -> (axum::http::StatusCode, Json<serde_json::Value>) {
    if input.make.trim().is_empty()
        || input.make.len() > 80
        || input.model.trim().is_empty()
        || input.model.len() > 80
        || !(1950..=2100).contains(&input.year)
        || input.plate_number.trim().is_empty()
        || input.plate_number.len() > 24
        || input.current_odometer_km > 2_147_483_647
        || input.next_service_due_km.is_some_and(|km| km > 2_147_483_647)
        || !valid_mock_vehicle_date(&input.registration_expiry)
        || !valid_mock_vehicle_date(&input.insurance_expiry)
        || !valid_mock_vehicle_date(&input.warranty_expiry)
        || !valid_mock_vehicle_date(&input.next_service_due_on)
        || !["petrol", "diesel", "hybrid", "electric", "other"].contains(&input.fuel.as_str())
    {
        return (
            axum::http::StatusCode::BAD_REQUEST,
            Json(serde_json::json!({"detail": "Vehicle fields are invalid."})),
        );
    }

    let record = MockVehicle {
        id: state.next_vehicle.fetch_add(1, Ordering::Relaxed),
        make: input.make,
        model: input.model,
        variant: input.variant,
        year: input.year,
        plate_number: input.plate_number,
        emirate: input.emirate,
        current_odometer_km: input.current_odometer_km,
        registration_expiry: input.registration_expiry,
        insurance_expiry: input.insurance_expiry,
        warranty_expiry: input.warranty_expiry,
        next_service_due_on: input.next_service_due_on,
        next_service_due_km: input.next_service_due_km,
        fuel: input.fuel,
        created_at: Utc::now().to_rfc3339(),
    };
    state.vehicles.write().await.push(record.clone());
    (axum::http::StatusCode::CREATED, Json(serde_json::json!(record)))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockVehicleSchedulePatch {
    #[serde(default, deserialize_with = "deserialize_present_json")]
    current_odometer_km: Option<serde_json::Value>,
    #[serde(default, deserialize_with = "deserialize_present_json")]
    registration_expiry: Option<serde_json::Value>,
    #[serde(default, deserialize_with = "deserialize_present_json")]
    insurance_expiry: Option<serde_json::Value>,
    #[serde(default, deserialize_with = "deserialize_present_json")]
    warranty_expiry: Option<serde_json::Value>,
    #[serde(default, deserialize_with = "deserialize_present_json")]
    next_service_due_on: Option<serde_json::Value>,
    #[serde(default, deserialize_with = "deserialize_present_json")]
    next_service_due_km: Option<serde_json::Value>,
}

#[cfg(debug_assertions)]
fn parse_mock_date_patch(value: Option<&serde_json::Value>) -> Result<Option<Option<String>>, ()> {
    match value {
        None => Ok(None),
        Some(value) if value.is_null() => Ok(Some(None)),
        Some(value) => {
            let date = value.as_str().ok_or(())?;
            NaiveDate::parse_from_str(date, "%Y-%m-%d").map_err(|_| ())?;
            Ok(Some(Some(date.to_owned())))
        }
    }
}

#[cfg(debug_assertions)]
fn parse_mock_km_patch(value: Option<&serde_json::Value>, allow_null: bool) -> Result<Option<Option<u32>>, ()> {
    match value {
        None => Ok(None),
        Some(value) if value.is_null() && allow_null => Ok(Some(None)),
        Some(value) => {
            let km = value.as_u64().filter(|km| *km <= 2_147_483_647).ok_or(())? as u32;
            Ok(Some(Some(km)))
        }
    }
}

#[cfg(debug_assertions)]
async fn update_vehicle_schedule(
    State(state): State<MockState>,
    Path(id): Path<u64>,
    Json(input): Json<MockVehicleSchedulePatch>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let current_odometer_km = parse_mock_km_patch(input.current_odometer_km.as_ref(), false)
        .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Odometer must be a whole number within the supported range."))?;
    let registration_expiry = parse_mock_date_patch(input.registration_expiry.as_ref())
        .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Registration expiry must be a date or null."))?;
    let insurance_expiry = parse_mock_date_patch(input.insurance_expiry.as_ref())
        .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Insurance expiry must be a date or null."))?;
    let warranty_expiry = parse_mock_date_patch(input.warranty_expiry.as_ref())
        .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Warranty expiry must be a date or null."))?;
    let next_service_due_on = parse_mock_date_patch(input.next_service_due_on.as_ref())
        .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Next service date must be a date or null."))?;
    let next_service_due_km = parse_mock_km_patch(input.next_service_due_km.as_ref(), true)
        .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Next service mileage must be a whole number or null."))?;
    if current_odometer_km.is_none() && registration_expiry.is_none() && insurance_expiry.is_none()
        && warranty_expiry.is_none() && next_service_due_on.is_none() && next_service_due_km.is_none()
    {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Provide at least one vehicle schedule field to update."));
    }

    let mut vehicles = state.vehicles.write().await;
    let Some(vehicle) = vehicles.iter_mut().find(|vehicle| vehicle.id == id) else {
        return Err(mock_error(axum::http::StatusCode::NOT_FOUND, "Vehicle not found."));
    };
    if let Some(Some(next)) = current_odometer_km {
        if next < vehicle.current_odometer_km {
            return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Odometer readings cannot go backwards."));
        }
        vehicle.current_odometer_km = next;
    }
    if let Some(value) = registration_expiry { vehicle.registration_expiry = value; }
    if let Some(value) = insurance_expiry { vehicle.insurance_expiry = value; }
    if let Some(value) = warranty_expiry { vehicle.warranty_expiry = value; }
    if let Some(value) = next_service_due_on { vehicle.next_service_due_on = value; }
    if let Some(value) = next_service_due_km { vehicle.next_service_due_km = value; }
    Ok(Json(serde_json::json!(vehicle)))
}

#[cfg(debug_assertions)]
#[derive(Clone, Serialize)]
struct TokenSession {
    id: String,
    label: String,
    user_email: String,
    jti: String,
    created_at: DateTime<Utc>,
    expires_at: DateTime<Utc>,
    state: TokenState,
}

#[cfg(debug_assertions)]
fn token(
    id: &str,
    label: &str,
    email: &str,
    created_at: DateTime<Utc>,
    expires_at: DateTime<Utc>,
    state: TokenState,
) -> TokenSession {
    TokenSession {
        id: id.to_owned(),
        label: label.to_owned(),
        user_email: email.to_owned(),
        jti: format!("demo-session-{id}"),
        created_at,
        expires_at,
        state,
    }
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct TokenFilter {
    state: Option<String>,
}

#[cfg(debug_assertions)]
async fn token_sessions(
    State(state): State<MockState>,
    Query(filter): Query<TokenFilter>,
) -> Json<serde_json::Value> {
    let sessions = state.sessions.read().await;
    let mut items: Vec<TokenSession> = sessions
        .values()
        .filter(|session| match filter.state.as_deref() {
            Some("blacklisted") => matches!(session.state, TokenState::Blacklisted),
            Some("outstanding") => matches!(session.state, TokenState::Outstanding),
            _ => true,
        })
        .cloned()
        .collect();
    items.sort_by(|left, right| right.created_at.cmp(&left.created_at));
    Json(serde_json::json!({"count": items.len(), "results": items}))
}

#[cfg(debug_assertions)]
async fn revoke_token(
    State(state): State<MockState>,
    Path(id): Path<String>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let mut sessions = state.sessions.write().await;
    let Some(session) = sessions.get_mut(&id) else {
        return Err((
            axum::http::StatusCode::NOT_FOUND,
            Json(serde_json::json!({"detail": "Session not found."})),
        ));
    };
    session.state = TokenState::Blacklisted;
    Ok(Json(serde_json::json!({"state": "blacklisted", "mock": true})))
}

#[cfg(debug_assertions)]
async fn dashboard() -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "appointments_today": 18,
        "active_jobs": 12,
        "estimates_waiting_approval": 4,
        "month_revenue_aed": "48650.00",
        "monthly_revenue": [28, 39, 34, 52, 46, 61, 55, 76, 68, 83, 74, 92],
        "can_view_finance": true,
        "can_view_operations": true,
        "service_mix": [
            {"label": "Periodic maintenance", "value": 34},
            {"label": "Mechanical repair", "value": 27},
            {"label": "AC & diagnostics", "value": 22},
            {"label": "Other", "value": 17}
        ]
    }))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockReportQuery {
    period: Option<String>,
}

#[cfg(debug_assertions)]
async fn reports(
    Query(query): Query<MockReportQuery>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let period = query.period.unwrap_or_else(|| "30d".to_owned());
    let days = match period.as_str() {
        "30d" => 30,
        "90d" => 90,
        "365d" => 365,
        _ => return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose 30d, 90d, or 365d.")),
    };
    let end_date = Utc::now().date_naive();
    let start_date = end_date - Duration::days(days - 1);
    Ok(Json(serde_json::json!({
        "period": period,
        "start_date": start_date,
        "end_date": end_date,
        "operations": {
            "scheduled_visits": 12,
            "appointments_by_status": [{"status": "confirmed", "count": 7}, {"status": "requested", "count": 3}, {"status": "completed", "count": 2}],
            "jobs_created": 8,
            "active_jobs": 3,
            "jobs_delivered": 4,
            "service_mix": [{"category": "Maintenance", "count": 5}, {"category": "Diagnostics", "count": 3}],
            "feedback_average": 4.7
        },
        "finance": {
            "payments_received_aed": "8620.00",
            "successful_payment_count": 12,
            "invoices_issued": 13,
            "outstanding_balance_aed": "1200.00"
        },
        "marketing": {
            "new_customers": 16,
            "new_leads": 11,
            "campaigns_created": 2,
            "active_campaigns": 1,
            "referrals_attributed": 4
        }
    })))
}

#[cfg(debug_assertions)]
async fn customers() -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "count": 3,
        "results": [
            {"id": 201, "full_name": "Mariam A.", "email": "mariam@example.test", "phone_number": "+971500000201", "date_joined": "2026-10-04T08:30:00Z", "vehicle_count": 2, "appointment_count": 5},
            {"id": 202, "full_name": "Omar K.", "email": "omar@example.test", "phone_number": "+971500000202", "date_joined": "2026-09-18T10:00:00Z", "vehicle_count": 1, "appointment_count": 3},
            {"id": 203, "full_name": "Aisha R.", "email": "aisha@example.test", "phone_number": "+971500000203", "date_joined": "2026-08-09T12:15:00Z", "vehicle_count": 1, "appointment_count": 2}
        ]
    }))
}

#[cfg(debug_assertions)]
async fn appointments() -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "count": 4,
        "results": [
            {"id": "SG-2481", "customer": "Mariam A.", "vehicle": "Toyota Land Cruiser", "vehicle_summary": "Toyota Land Cruiser · D 48291", "service": "Periodic maintenance", "service_name": "Periodic maintenance", "time": "09:00", "scheduled_for": "2026-12-03T05:00:00Z", "status": "Checked-in", "initials": "MA"},
            {"id": "SG-2482", "customer": "Omar K.", "vehicle": "Nissan Patrol", "vehicle_summary": "Nissan Patrol · D 19384", "service": "AC diagnostics", "service_name": "AC diagnostics", "time": "09:30", "scheduled_for": "2026-12-03T05:30:00Z", "status": "Confirmed", "initials": "OK"},
            {"id": "SG-2483", "customer": "Aisha R.", "vehicle": "Mercedes GLC", "vehicle_summary": "Mercedes GLC · D 62915", "service": "Brake inspection", "service_name": "Brake inspection", "time": "10:15", "scheduled_for": "2026-12-03T06:15:00Z", "status": "Requested", "initials": "AR"},
            {"id": "SG-2484", "customer": "Yousef M.", "vehicle": "Lexus LX", "vehicle_summary": "Lexus LX · D 31487", "service": "Engine diagnostics", "service_name": "Engine diagnostics", "time": "11:00", "scheduled_for": "2026-12-03T07:00:00Z", "status": "Confirmed", "initials": "YM"}
        ]
    }))
}

#[cfg(debug_assertions)]
async fn customer_appointments(State(state): State<MockState>) -> Json<serde_json::Value> {
    let appointments = state.customer_appointments.read().await;
    Json(serde_json::json!({
        "count": appointments.len(),
        "next": null,
        "previous": null,
        "results": appointments.clone()
    }))
}

#[cfg(debug_assertions)]
async fn cancel_customer_appointment(
    State(state): State<MockState>,
    Path(id): Path<u64>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let (updated, changed) = {
        let mut appointments = state.customer_appointments.write().await;
        let appointment = appointments
            .iter_mut()
            .find(|appointment| appointment["id"].as_u64() == Some(id))
            .ok_or_else(|| mock_error(axum::http::StatusCode::NOT_FOUND, "Appointment not found."))?;
        match appointment["status"].as_str() {
            Some("cancelled") => (appointment.clone(), false),
            Some("requested") => {
                appointment["status"] = serde_json::json!("cancelled");
                (appointment.clone(), true)
            }
            _ => return Err(mock_error(axum::http::StatusCode::CONFLICT, "Only requests awaiting garage confirmation can be cancelled here.")),
        }
    };
    if changed {
        let now = Utc::now().to_rfc3339();
        let notification_id = state.next_notification.fetch_add(1, Ordering::Relaxed);
        state.notifications.write().await.push(serde_json::json!({
            "id": notification_id,
            "event": "appointment_customer_cancelled",
            "title": "Appointment request cancelled",
            "message": "Your appointment request has been cancelled.",
            "resource_type": "appointment",
            "resource_id": updated["id"].to_string(),
            "created_at": now,
            "read_at": null
        }));
    }
    Ok(Json(updated))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockAppointmentReschedule {
    scheduled_for: String,
}

#[cfg(debug_assertions)]
async fn reschedule_customer_appointment(
    State(state): State<MockState>,
    Path(id): Path<u64>,
    Json(input): Json<MockAppointmentReschedule>,
) -> Result<Json<serde_json::Value>, (axum::http::StatusCode, Json<serde_json::Value>)> {
    let scheduled_for = input
        .scheduled_for
        .parse::<DateTime<Utc>>()
        .map_err(|_| mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose a valid appointment time."))?;
    if scheduled_for <= Utc::now() {
        return Err(mock_error(axum::http::StatusCode::BAD_REQUEST, "Choose a future appointment time."));
    }
    let mut appointments = state.customer_appointments.write().await;
    let appointment = appointments
        .iter_mut()
        .find(|appointment| appointment["id"].as_u64() == Some(id))
        .ok_or_else(|| mock_error(axum::http::StatusCode::NOT_FOUND, "Appointment not found."))?;
    if appointment["status"].as_str() != Some("requested") {
        return Err(mock_error(axum::http::StatusCode::CONFLICT, "Only requests awaiting garage confirmation can be rescheduled here."));
    }
    appointment["scheduled_for"] = serde_json::json!(scheduled_for.to_rfc3339());
    Ok(Json(appointment.clone()))
}

#[cfg(debug_assertions)]
async fn jobs(State(state): State<MockState>) -> Json<serde_json::Value> {
    let approved = {
        let estimates = state.estimates.read().await;
        estimates
            .get(&301)
            .is_some_and(|estimate| {
                matches!(
                    estimate["status"].as_str(),
                    Some("approved" | "partially_approved")
                )
            })
    };
    let target_status = if approved { "Approved" } else { "Estimate ready" };
    let target_progress = if approved { 35 } else { 24 };
    let estimate_job_status = {
        let estimates = state.estimates.read().await;
        estimates.values()
            .find(|estimate| estimate["job_card_id"].as_u64() == Some(1049))
            .and_then(|estimate| estimate["status"].as_str())
            .map(|status| match status {
                "sent" => ("Estimate ready", 24),
                "approved" | "partially_approved" => ("Approved", 35),
                _ => ("Inspection", 15),
            })
            .unwrap_or(("Inspection", 15))
    };
    let mut response = serde_json::json!({
        "count": 6,
        "results": [
            {"id": "JC-1048", "customer": "Mariam A.", "vehicle": "Land Cruiser", "vehicle_summary": "Toyota Land Cruiser · D 48291", "plate": "D 48291", "service": "Full service", "service_name": "Full service", "status": "Work in progress", "progress": 72, "progress_percent": 72, "technician": "Rashid", "assigned_technician_name": "Rashid", "expected_completion": "2026-12-03T09:00:00Z", "customer_visible_note": "Routine service is underway.", "updated_at": "2026-12-02T05:00:00Z"},
            {"id": "JC-1047", "customer": "Omar K.", "vehicle": "Nissan Patrol", "vehicle_summary": "Nissan Patrol · D 19384", "plate": "D 19384", "service": "AC repair", "service_name": "AC repair", "status": "Waiting for parts", "progress": 38, "progress_percent": 38, "technician": "Imran", "assigned_technician_name": "Imran", "expected_completion": "2026-12-04T13:00:00Z", "customer_visible_note": "A replacement part has been requested.", "updated_at": "2026-12-02T05:00:00Z"},
            {"id": "JC-1046", "customer": "Aisha R.", "vehicle": "Mercedes GLC", "vehicle_summary": "Mercedes GLC · D 62915", "plate": "D 62915", "service": "Brake inspection", "service_name": "Brake inspection", "status": target_status, "progress": target_progress, "progress_percent": target_progress, "technician": "Rashid", "assigned_technician_name": "Rashid", "expected_completion": "2026-12-03T14:00:00Z", "customer_visible_note": "Review the estimate before work begins.", "updated_at": "2026-12-02T05:00:00Z"},
            {"id": "JC-1045", "customer": "Yousef M.", "vehicle": "Lexus LX", "vehicle_summary": "Lexus LX · D 31487", "plate": "D 31487", "service": "Engine diagnostics", "service_name": "Engine diagnostics", "status": "Quality check", "progress": 91, "progress_percent": 91, "technician": "Sajid", "assigned_technician_name": "Sajid", "expected_completion": "2026-12-03T11:30:00Z", "customer_visible_note": "Final inspection is in progress.", "updated_at": "2026-12-02T05:00:00Z"},
            {"id": "JC-1049", "customer": "Demo customer", "vehicle": "Toyota Camry", "vehicle_summary": "Toyota Camry · D 1049", "plate": "D 1049", "service": "Workshop inspection", "service_name": "Workshop inspection", "status": estimate_job_status.0, "progress": estimate_job_status.1, "progress_percent": estimate_job_status.1, "technician": "Unassigned", "assigned_technician_name": null, "expected_completion": null, "customer_visible_note": "Synthetic local estimate workflow.", "updated_at": "2026-12-02T05:00:00Z"},
            {"id": "JC-1044", "customer": "Demo customer", "vehicle": "Toyota Camry", "vehicle_summary": "Toyota Camry · D 1044", "plate": "D 1044", "service": "Periodic maintenance", "service_name": "Periodic maintenance", "status": "Delivered", "progress": 100, "progress_percent": 100, "technician": "Adeel", "assigned_technician_name": "Adeel", "expected_completion": null, "customer_visible_note": "Synthetic completed visit; you can leave demo feedback.", "updated_at": "2026-11-29T10:00:00Z"}
        ]
    });
    if approved {
        if let Some(job) = response["results"].as_array_mut().and_then(|jobs| jobs.get_mut(2)) {
            job["customer_visible_note"] = serde_json::json!("Your estimate is approved. The workshop can begin the agreed work.");
            job["updated_at"] = serde_json::json!(Utc::now().to_rfc3339());
        }
    }
    if let Some(job) = response["results"].as_array_mut().and_then(|jobs| jobs.get_mut(4)) {
        job["updated_at"] = serde_json::json!(Utc::now().to_rfc3339());
    }
    Json(response)
}

#[cfg(debug_assertions)]
async fn services() -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "count": 10,
        "results": [
            {"id": 1, "slug": "periodic-maintenance", "name": "Periodic maintenance", "category": "Maintenance", "description": "Oil, filters, fluids and a clear inspection report.", "starting_price_aed": null, "estimated_minutes": 90},
            {"id": 2, "slug": "mechanical-repair", "name": "Mechanical repair", "category": "Mechanical", "description": "Diagnosis and repair for engine, suspension and driveline concerns.", "starting_price_aed": null, "estimated_minutes": 120},
            {"id": 3, "slug": "electrical-diagnostics", "name": "Electrical diagnostics", "category": "Diagnostics", "description": "Computer scanning and electrical fault finding.", "starting_price_aed": null, "estimated_minutes": 60},
            {"id": 4, "slug": "ac-service", "name": "AC service", "category": "Comfort", "description": "Air conditioning inspection and cooling system service.", "starting_price_aed": null, "estimated_minutes": 75},
            {"id": 5, "slug": "brakes-tyres", "name": "Brakes and tyres", "category": "Safety", "description": "Brake inspection, tyre care and wheel alignment.", "starting_price_aed": null, "estimated_minutes": 60},
            {"id": 6, "slug": "body-paint", "name": "Body work and paint", "category": "Body work", "description": "Assessment and repair for dents, scratches and paintwork.", "starting_price_aed": null, "estimated_minutes": 180},
            {"id": 7, "slug": "detailing-care", "name": "Detailing and care", "category": "Care", "description": "Interior cleaning, polishing and protective treatments.", "starting_price_aed": null, "estimated_minutes": 120},
            {"id": 8, "slug": "inspection-testing", "name": "Inspection and testing", "category": "Inspection", "description": "Vehicle health checks and pre-purchase inspections.", "starting_price_aed": null, "estimated_minutes": 60},
            {"id": 9, "slug": "emergency-assistance", "name": "Emergency assistance", "category": "Roadside", "description": "Roadside support and recovery coordination.", "starting_price_aed": null, "estimated_minutes": 45},
            {"id": 10, "slug": "accessories", "name": "Accessories", "category": "Accessories", "description": "Accessory consultation and installation.", "starting_price_aed": null, "estimated_minutes": 60}
        ]
    }))
}

#[cfg(debug_assertions)]
#[derive(Deserialize)]
struct MockBookingRequest {
    service_slug: String,
    requested_date: String,
}

#[cfg(debug_assertions)]
async fn create_mock_booking(
    State(state): State<MockState>,
    Json(request): Json<MockBookingRequest>,
) -> (axum::http::StatusCode, Json<serde_json::Value>) {
    if request.service_slug.trim().is_empty()
        || request.service_slug.len() > 64
        || request.requested_date.trim().is_empty()
        || request.requested_date.len() > 64
    {
        return (
            axum::http::StatusCode::BAD_REQUEST,
            Json(serde_json::json!({"detail": "Booking fields are invalid."})),
        );
    }

    let booking_number = state.next_booking.fetch_add(1, Ordering::Relaxed);
    let reference = format!("MOCK-{booking_number}");
    let now = Utc::now().to_rfc3339();
    let notification_id = state.next_notification.fetch_add(1, Ordering::Relaxed);
    state.notifications.write().await.insert(0, serde_json::json!({
        "id": notification_id,
        "event": "appointment_requested",
        "title": "Appointment request received",
        "message": "Your demo appointment request has been received.",
        "resource_type": "booking",
        "resource_id": reference.clone(),
        "created_at": now,
        "read_at": null
    }));
    let _accepted_fields = (request.service_slug, request.requested_date);
    (
        axum::http::StatusCode::ACCEPTED,
        Json(serde_json::json!({"reference": reference, "status": "requested", "mock": true})),
    )
}
