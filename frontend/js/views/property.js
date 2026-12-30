import { state } from "../data.js?v=20261230-auth-session-hardening";
import { brand, button, parcelSvg, status, uiIcon } from "../components.js?v=20261026";

const empty = (title, text) => `<section class="panel resident-empty-state"><div class="empty"><span class="empty-icon">${uiIcon("records")}</span><h2>${title}</h2><p>${text}</p></div></section>`;
const initials = (name) => name.split(/\s+/).filter(Boolean).map((part) => part[0]).slice(0, 2).join("").toUpperCase();
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[character]);
const recordsApi = `${window.location.origin}/api/records`;
const blockName = (value) => String(value ?? "").trim().replace(/^block(?:\s+|$)/i, "").trim();
const displayBlock = (value) => {
  const block = blockName(value);
  return block ? `Block ${block}` : "";
};
const plotLabel = (parcel) => [
  parcel.plot_number ? `Plot ${parcel.plot_number}` : "",
  displayBlock(parcel.block),
].filter(Boolean).join(" · ");
const residentDetail = (label, value) => value === null || value === undefined || value === ""
  ? ""
  : `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`;

export function invitationView() {
  const allocationInvite = Boolean(state.allocationInvitationToken);
  if (allocationInvite && state.invitationLoading) {
    return `<main class="invite-page"><section class="invite-card"><div class="invite-banner"><a class="brand" href="#home">${brand()}</a><p>Checking your secure allocation invitation.</p></div><div class="invite-body"><p class="eyebrow">Property allocation</p><h1>Verifying invitation…</h1><p class="muted">Please wait while TerraLedger confirms this invitation is ready to use.</p></div></section></main>`;
  }
  if (allocationInvite && state.invitationError) {
    return `<main class="invite-page"><section class="invite-card"><div class="invite-banner"><a class="brand" href="#home">${brand()}</a><p>Secure access to your allocated property.</p></div><div class="invite-body"><p class="eyebrow">Invitation unavailable</p><h1>This invitation can’t be used.</h1><p class="muted">${escapeHtml(state.invitationError)} Contact the company that allocated the property to request a new invitation.</p><div class="form-actions">${button("Return to site", "public", "secondary")}</div></div></section></main>`;
  }
  if (allocationInvite) {
    const invitedEmail = escapeHtml(state.allocationInvitation?.email || "");
    const matchesEmail = state.user && state.allocationInvitation?.can_claim === true;
    const actions = state.user
      ? matchesEmail
        ? button("Link allocation to my account", "accept-allocation", "primary")
        : `<p class="auth-error" role="alert">This allocation is tied to a different email address. Sign in with ${invitedEmail} to continue; no property details have been disclosed.</p>${state.invitationActionError ? `<p class="auth-error" role="alert">${escapeHtml(state.invitationActionError)}</p>` : ""}${state.invitationActionLoading ? `<button class="button primary" type="button" disabled>Signing out securely…</button>` : button("Sign out and create account", "allocation-signout", "primary")}`
      : `${button("I have an account", "invitation-auth:signin", "secondary")}${button("Create my account", "invitation-auth:signup", "primary")}`;
    return `<main class="invite-page"><section class="invite-card"><div class="invite-banner"><a class="brand" href="#home">${brand()}</a><p>Secure access to your allocated property.</p></div><div class="invite-body"><p class="eyebrow">Property allocation</p><h1>Claim your TerraLedger allocation.</h1><p class="muted">This invitation is for <strong>${invitedEmail}</strong>. Register with this email address or sign in to an account where it has been verified to securely link the allocation.</p><div class="form-actions">${actions}</div></div></section></main>`;
  }

  const companyAdminInvite = Boolean(state.companyAdminInvitationToken);
  if (state.invitationAccepted) {
    const companyName = state.companyAdminInvitation?.name || "your company";
    return `<main class="invite-page"><section class="invite-card"><div class="invite-banner"><a class="brand" href="#home">${brand()}</a><p>Your Company Admin membership is ready.</p></div><div class="invite-body"><p class="eyebrow">Setup complete</p><h1>Your account is ready.</h1><p class="muted">You now have Company Admin access for <strong>${companyName}</strong>. Your access has been linked to this TerraLedger account.</p><div class="form-actions">${button("Open company workspace", "open-company-workspace", "primary")}</div></div></section></main>`;
  }
  if (companyAdminInvite && state.invitationLoading) {
    return `<main class="invite-page"><section class="invite-card"><div class="invite-banner"><a class="brand" href="#home">${brand()}</a><p>Checking your secure invitation.</p></div><div class="invite-body"><p class="eyebrow">Company Admin invitation</p><h1>Verifying invitation…</h1><p class="muted">Please wait while TerraLedger confirms this invitation is ready to use.</p></div></section></main>`;
  }
  if (companyAdminInvite && state.invitationError) {
    return `<main class="invite-page"><section class="invite-card"><div class="invite-banner"><a class="brand" href="#home">${brand()}</a><p>Company administration access is issued only through a verified Platform Admin invitation.</p></div><div class="invite-body"><p class="eyebrow">Invitation unavailable</p><h1>This invitation can’t be used.</h1><p class="muted">${state.invitationError} Ask your Platform Admin to issue a new Company Admin invitation. No account has been created or changed.</p><div class="form-actions">${button("Return to site", "public", "secondary")}</div></div></section></main>`;
  }
  const companyName = state.companyAdminInvitation?.company?.name || "this company";
  const invitedEmail = state.companyAdminInvitation?.email || "the invited email address";
  const matchesEmail = state.user
    && state.user.email?.toLowerCase() === state.companyAdminInvitation?.email?.toLowerCase();
  const companyAdminActions = state.user
    ? matchesEmail
      ? `${state.invitationActionError ? `<p class="auth-error" role="alert">${escapeHtml(state.invitationActionError)}</p>` : ""}${state.invitationActionLoading ? `<button class="button primary" type="button" disabled>Accepting invitation…</button>` : button("Accept company invitation", "accept-company-admin-invitation", "primary")}`
      : `<p class="auth-error" role="alert">You’re signed in as ${escapeHtml(state.user.email)}. This invitation is for ${escapeHtml(invitedEmail)}. Sign out before creating or signing in to the invited account.</p>${state.invitationActionError ? `<p class="auth-error" role="alert">${escapeHtml(state.invitationActionError)}</p>` : ""}${state.invitationActionLoading ? `<button class="button primary" type="button" disabled>Signing out securely…</button>` : button("Sign out and continue", "company-admin-signout", "primary")}`
    : `${button("I have an account", "invitation-auth:signin", "secondary")}${button("Create my account", "invitation-auth:signup", "primary")}`;
  return `<main class="invite-page"><section class="invite-card"><div class="invite-banner"><a class="brand" href="#home">${brand()}</a><p>${companyAdminInvite ? "Company administration access is issued only through a verified Platform Admin invitation." : "Property access is issued through a verified administrator invitation."}</p></div><div class="invite-body"><p class="eyebrow">${companyAdminInvite ? "Company Admin invitation" : "Property invitation"}</p><h1>${companyAdminInvite ? `You’re invited to manage ${companyName}.` : "Invitation required"}</h1><p class="muted">${companyAdminInvite ? `This invitation is for ${invitedEmail}. Sign in to that TerraLedger account, or create it now. Your Company Admin membership is granted only when you accept this invitation.` : "Open the secure invitation sent by your estate administrator to connect a property record."}</p><div class="form-actions">${companyAdminInvite ? companyAdminActions : button("Sign in", "auth", "primary")}</div></div></section></main>`;
}

const optionalDetail = (label, value) => value === null || value === undefined || value === ""
  ? ""
  : `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`;

const dateLabel = (value) => {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString();
};

function residentBoundaryPanel(allocation) {
  const boundary = state.propertyPassport?.boundary || {};
  const coordinates = boundary.map_coordinates || [];
  const reportedIssues = state.recipientBoundaryIssues || [];
  const available = boundary.map_available === true && coordinates.length >= 3;
  return `<section class="panel resident-section-card resident-boundary-card"><div class="resident-section-heading"><div><p class="eyebrow">Property boundary</p><h2>Boundary visualisation</h2></div></div>${available
    ? `<div class="resident-boundary-map" style="--resident-map-scale:${state.residentMapScale || 1}">${parcelSvg(false, coordinates)}<div class="resident-map-controls"><button type="button" aria-label="Zoom in" data-action="resident-map-zoom-in">+</button><button type="button" aria-label="Zoom out" data-action="resident-map-zoom-out">−</button><button type="button" aria-label="Reset zoom" data-action="resident-map-zoom-reset">Reset</button></div></div><p class="muted">Verified WGS84 boundary${boundary.verified_at ? ` · recorded ${escapeHtml(dateLabel(boundary.verified_at))}` : ""}.</p>${allocation.status === "active" ? `<div class="form-actions">${button("Start GPS guidance", `start-boundary-guidance:${allocation.id}`, "primary")}${button("Report boundary issue", `report-boundary-issue:${allocation.id}`, "secondary")}</div>` : ""}`
    : `<p class="boundary-unavailable">Boundary visualisation is not yet available for this property.</p>${allocation.status === "active" ? `<div class="form-actions">${button("Report boundary issue", `report-boundary-issue:${allocation.id}`, "secondary")}</div>` : ""}`}<dl class="resident-detail-list">${residentDetail("Boundary registration", boundary.registration_status === "registered" ? "Coordinates recorded" : "Not registered")}${residentDetail("Boundary verification", boundary.verification_status?.replaceAll("_", " "))}${residentDetail("Coordinate reference system", boundary.coordinate_reference_system)}${residentDetail("Available boundary points", coordinates.length || "")}</dl>${boundary.registration_status === "registered" && !available ? `<p class="muted">Coordinates are recorded but are not available for resident guidance until verified.</p>` : ""}${reportedIssues.length ? `<h3>Your boundary reports</h3><div class="survey-plan-list">${reportedIssues.map((issue) => `<article class="survey-plan-card"><div><strong>${escapeHtml(issue.reference)} · ${escapeHtml(issue.category.replaceAll("_", " "))}</strong><span>${escapeHtml(issue.status.replaceAll("_", " "))} · ${escapeHtml(dateLabel(issue.submitted_at))}</span>${issue.recipient_update ? `<span>${escapeHtml(issue.recipient_update)}</span>` : ""}${issue.recipient_response ? `<span>Your update: ${escapeHtml(issue.recipient_response)}</span>` : ""}</div>${issue.status === "awaiting_information" ? `<div class="form-actions">${button("Send requested information", `respond-boundary-issue:${issue.id}:${allocation.id}`, "secondary", "small")}</div>` : ""}</article>`).join("")}</div>` : ""}<p class="resident-legal-note">Company verification is not government certification. GPS readings are approximate and are not survey-grade measurements or legal proof of a boundary.</p></section>`;
}

function residentSurveyPlanCard(plan, compact = false) {
  const metadata = [
    plan.surveyor_full_name,
    plan.surveyor_registration_number,
    plan.survey_date ? `Surveyed ${dateLabel(plan.survey_date)}` : "",
    plan.stated_area ? `${plan.stated_area} ${plan.area_unit || ""}`.trim() : "",
    plan.verification_status ? `Status: ${plan.verification_status.replaceAll("_", " ")}` : "",
  ].filter(Boolean);
  return `<article class="survey-plan-card"><div><strong>${escapeHtml(plan.survey_plan_number || plan.name || "Survey plan")}</strong>${!compact && metadata.length ? `<span>${metadata.map(escapeHtml).join(" · ")}</span>` : ""}</div>${plan.download_path ? `<div class="form-actions"><a class="button secondary small" href="${recordsApi}/${plan.download_path}/?inline=1" target="_blank" rel="noopener">Preview</a><a class="button secondary small" href="${recordsApi}/${plan.download_path}/" target="_blank" rel="noopener">Download</a></div>` : `<span class="muted">Document unavailable</span>`}</article>`;
}

function residentPropertyDetail(allocation) {
  if (!allocation) return empty("No allocation found", "There is no property allocation linked to your account.");
  const passport = state.propertyPassport;
  if (!passport) return empty("Property passport unavailable", "This property passport could not be loaded. Return to My Properties and try again.");
  const parcel = passport.parcel;
  const plans = passport.survey_plans || [];
  const allocationHistory = passport.allocation_history || [];
  const history = passport.history || [];
  const location = [passport.estate.local_government_area, passport.estate.state].filter(Boolean).join(", ");
  const features = Array.isArray(parcel.features) ? parcel.features.filter(Boolean).join(", ") : parcel.features;
  const plotSize = parcel.area_sqm === null || parcel.area_sqm === undefined ? "" : `${parcel.area_sqm} m²`;
  const switcher = state.propertyAllocations.length > 1
    ? `<label class="resident-property-switch">Switch property<select id="resident-property-switch">${state.propertyAllocations.map((item) => `<option value="${item.id}" ${item.id === allocation.id ? "selected" : ""}>${escapeHtml(item.parcel.estate.company_name)} · ${escapeHtml(item.parcel.estate.name)} · ${escapeHtml(item.parcel.plot_number)}</option>`).join("")}</select></label>`
    : "";
  const title = plotLabel(parcel) || "Property";
  const tabContent = {
    overview: `<section class="panel resident-section-card resident-property-info"><div class="resident-section-heading"><div><p class="eyebrow">Property identification</p><h2>Overview</h2></div>${status(allocation.status)}</div><dl class="resident-detail-list">${residentDetail("TerraLedger Property ID", passport.property_id)}${residentDetail("Company", passport.company.name)}${residentDetail("Estate", passport.estate.name)}${residentDetail("Location", location)}${residentDetail("Plot number", parcel.plot_number)}${residentDetail("Block", blockName(parcel.block))}${residentDetail("Property type", parcel.property_type)}${residentDetail("Plot features", features)}${residentDetail("Land area", plotSize)}${residentDetail("Record last updated", dateLabel(parcel.updated_at))}</dl><p class="resident-legal-note">An allocation record does not independently establish legal title.</p></section>`,
    allocation: `<section class="panel resident-section-card"><div class="resident-section-heading"><div><p class="eyebrow">Allocation</p><h2>Allocation record</h2></div>${status(allocation.status)}</div><dl class="resident-detail-list">${residentDetail("Recipient", passport.allocation?.recipient_name)}${residentDetail("Allocation date", dateLabel(passport.allocation?.allocated_at))}${residentDetail("Allocation reference", passport.allocation?.reference)}${residentDetail("Allocating company", passport.allocation?.allocating_company)}</dl><p class="muted">${passport.allocation_document ? "Allocation document available." : "No allocation document is currently recorded."}</p><p class="resident-legal-note">An allocation is an administrative record and is not proof of legal ownership.</p></section>`,
    documents: `<section class="panel resident-section-card"><div class="resident-section-heading"><div><p class="eyebrow">Survey records</p><h2>Survey Documents</h2></div>${allocation.status === "active" ? button("Upload survey plan", `upload-property-survey:${allocation.id}`, "secondary small") : ""}</div>${plans.length ? `<div class="survey-plan-list">${plans.map((plan) => residentSurveyPlanCard(plan)).join("")}</div>` : `<p class="muted">No survey plan is available for this allocation.</p>`}<p class="resident-legal-note">Survey verification is a company record and does not represent government certification. Submitted coordinates are not used for guidance until separately verified as the property boundary.</p></section>`,
    boundary: residentBoundaryPanel(allocation),
    history: `<section class="panel resident-section-card"><div class="resident-section-heading"><div><p class="eyebrow">Record history</p><h2>Previous allocations</h2></div></div>${allocationHistory.length ? `<div class="resident-activity-list">${allocationHistory.map((item) => `<article class="resident-activity-item"><div><p class="eyebrow">${escapeHtml(dateLabel(item.allocated_at))}</p><h3>${escapeHtml(item.reference)}</h3><p>${escapeHtml(item.recipient_name)} · ${escapeHtml(item.status.replaceAll("_", " "))}</p></div></article>`).join("")}</div>` : `<p class="muted">No previous allocation history is available for your account.</p>`}</section><section class="panel resident-section-card"><div class="resident-section-heading"><div><p class="eyebrow">Activity</p><h2>Verification and administrative history</h2></div></div>${history.length ? `<div class="resident-activity-list">${history.map((item) => `<article class="resident-activity-item"><div><p class="eyebrow">${escapeHtml(dateLabel(item.date))}${item.actor ? ` · ${escapeHtml(item.actor)}` : ""}</p><h3>${escapeHtml(item.title)}</h3>${item.notes ? `<p>${escapeHtml(item.notes)}</p>` : ""}</div></article>`).join("")}</div>` : `<p class="muted">No additional verification or administrative events are recorded for this property.</p>`}</section>`,
  };
  const tabs = [
    ["overview", "Overview"],
    ["allocation", "Allocation"],
    ["documents", "Survey Documents"],
    ["boundary", "Plot Boundary"],
    ["history", "History"],
  ];
  return `<section class="resident-detail-view">
    <header class="resident-page-heading">
      <div><p class="eyebrow">Digital Property Passport</p><h1>${escapeHtml(passport.estate.name)}</h1><p>${escapeHtml(title)} · ${escapeHtml(passport.company.name)}</p></div>
      <div class="resident-detail-actions">${allocation.status === "active" ? button("Report boundary issue", `report-boundary-issue:${allocation.id}`, "secondary") : ""}${button("All properties", "user-page:properties", "secondary")}${switcher}</div>
    </header>
    <section class="panel"><nav class="record-tabs" aria-label="Property passport sections">${tabs.map(([key, label]) => `<button class="${state.propertyTab === key ? "active" : ""}" data-action="property-tab:${key}">${label}</button>`).join("")}</nav><div class="resident-passport-section">${tabContent[state.propertyTab] || tabContent.overview}</div></section>
  </section>`;
}

function residentPropertyList(allocations) {
  if (!allocations.length) return `<section class="resident-overview">${empty("No properties linked yet", "Properties allocated to this email will appear here after you accept their secure invitation.")}</section>`;
  const cards = allocations.map((allocation) => {
    const parcel = allocation.parcel;
    const facts = [
      ["Property type", parcel.property_type],
      ["Plot size", parcel.area_sqm === null || parcel.area_sqm === undefined ? "" : `${parcel.area_sqm} m²`],
      ["Allocation date", dateLabel(allocation.allocated_at)],
    ].filter(([, value]) => value !== null && value !== undefined && value !== "");
    return `<article class="panel resident-property-card">
      <div class="resident-property-card-head"><div><p class="eyebrow">${escapeHtml(parcel.estate.company_name)}</p><h2>${escapeHtml(parcel.estate.name)}</h2></div>${status(allocation.status)}</div>
      <div class="resident-property-plot"><span>Allocated property</span><strong>${escapeHtml(plotLabel(parcel) || "Property")}</strong></div>
      ${facts.length ? `<dl class="resident-property-facts">${facts.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join("")}</dl>` : ""}
      <div class="resident-property-card-footer">${allocation.reference ? `<span>Reference · ${escapeHtml(allocation.reference)}</span>` : "<span></span>"}${button("View Property Passport", `property-detail:${allocation.id}`, "primary")}</div>
    </article>`;
  }).join("");
  return `<section class="resident-overview"><header class="resident-page-heading"><div><p class="eyebrow">Resident portal</p><h1>Welcome, ${escapeHtml(state.user?.full_name || "Resident")}</h1><p>Your properties and allocation records, securely linked to your account.</p></div><span class="resident-property-count">${allocations.length} ${allocations.length === 1 ? "property" : "properties"}</span></header><div class="resident-properties-grid">${cards}</div></section>`;
}

function residentDocumentsPage(allocations) {
  const documents = allocations.flatMap((allocation) => (allocation.survey_plans || [])
    .filter((plan) => plan.download_path)
    .map((plan) => ({ allocation, plan })));
  if (!documents.length) return `<section class="resident-documents-view"><header class="resident-page-heading"><div><p class="eyebrow">Your records</p><h1>Property documents</h1><p>Documents linked to your own allocations.</p></div></header>${empty("No property documents yet", "Documents associated with your allocations will appear here when they are available.")}</section>`;
  return `<section class="resident-documents-view"><header class="resident-page-heading"><div><p class="eyebrow">Your records</p><h1>Property documents</h1><p>Only documents linked to your own allocations are shown.</p></div><span class="resident-property-count">${documents.length} ${documents.length === 1 ? "document" : "documents"}</span></header><div class="resident-documents-grid">${documents.map(({ allocation, plan }) => `<article class="panel resident-document-card"><div class="resident-section-heading"><div><p class="eyebrow">${escapeHtml(allocation.parcel.estate.name)}</p><h2>${escapeHtml(plan.survey_plan_number || plan.name || "Survey plan")}</h2></div></div><p class="muted">${escapeHtml(plotLabel(allocation.parcel))}${plan.uploaded_at ? ` · Added ${escapeHtml(dateLabel(plan.uploaded_at))}` : ""}</p>${residentSurveyPlanCard(plan, true)}</article>`).join("")}</div><p class="resident-legal-note">Other document types will appear here when they are stored against an allocation.</p></section>`;
}

function residentNotificationsPage(allocations) {
  const notifications = allocations.flatMap((allocation) => {
    const propertyName = `${allocation.parcel.estate.name} · Plot ${allocation.parcel.plot_number}`;
    const items = [];
    if (allocation.invitation?.status === "accepted" && allocation.invitation.accepted_at) {
      items.push({ date: allocation.invitation.accepted_at, title: "Allocation linked to your account", detail: propertyName });
    }
    if (allocation.parcel.updated_at) {
      items.push({ date: allocation.parcel.updated_at, title: "Property record updated", detail: propertyName });
    }
    for (const plan of allocation.survey_plans || []) {
      if (plan.uploaded_at) items.push({ date: plan.uploaded_at, title: "Survey plan added", detail: `${propertyName} · ${plan.survey_plan_number || plan.name}` });
    }
    return items;
  }).concat((state.recipientBoundaryIssues || []).map((issue) => ({
    date: issue.updated_at || issue.submitted_at,
    title: `Boundary report ${issue.status.replaceAll("_", " ")}`,
    detail: `${issue.estate_name} · Plot ${issue.plot_number} · ${issue.reference}${issue.recipient_update ? ` · ${issue.recipient_update}` : ""}`,
  }))).sort((left, right) => new Date(right.date) - new Date(left.date));
  if (!notifications.length) return `<section class="resident-notifications-view"><header class="resident-page-heading"><div><p class="eyebrow">Property activity</p><h1>Notifications</h1><p>Updates based on recorded allocation and document events.</p></div></header>${empty("No updates yet", "Allocation and document activity for your properties will appear here.")}</section>`;
  return `<section class="resident-notifications-view"><header class="resident-page-heading"><div><p class="eyebrow">Property activity</p><h1>Notifications</h1><p>Updates are based on recorded allocation and document events.</p></div><span class="resident-property-count">${notifications.length} ${notifications.length === 1 ? "update" : "updates"}</span></header><div class="resident-activity-list">${notifications.map((item) => `<article class="panel resident-activity-item"><span class="resident-activity-icon">${uiIcon("records")}</span><div><p class="eyebrow">${escapeHtml(dateLabel(item.date))}</p><h2>${escapeHtml(item.title)}</h2><p>${escapeHtml(item.detail)}</p></div></article>`).join("")}</div></section>`;
}

function residentAccountPage() {
  const preferences = state.residentNotificationPreferences || {};
  return `<section class="resident-account">
    <header class="resident-page-heading"><div><p class="eyebrow">Account</p><h1>Your profile</h1><p>Manage your personal details and security. Property records remain read-only.</p></div></header>
    <div class="resident-account-grid">
      <section class="panel resident-section-card"><div class="resident-section-heading"><div><p class="eyebrow">Personal information</p><h2>Profile</h2></div></div><form id="account-profile-form" class="workflow-form"><label>Full name<input name="full_name" value="${escapeHtml(state.user.full_name || "")}" maxlength="200" required /></label><label>Email address<input value="${escapeHtml(state.user.email)}" disabled /><small class="muted">Changing your email requires verification.</small></label><p class="form-error" hidden role="alert"></p><div class="form-actions"><button class="button primary" type="submit">Save profile</button></div></form></section>
      <section class="panel resident-section-card"><div class="resident-section-heading"><div><p class="eyebrow">Security</p><h2>Change password</h2></div></div><form id="password-change-form" class="workflow-form"><label>Current password<input name="current_password" type="password" autocomplete="current-password" required /></label><div class="form-grid"><label>New password<input name="new_password" type="password" autocomplete="new-password" required /></label><label>Confirm new password<input name="confirm_password" type="password" autocomplete="new-password" required /></label></div><p class="form-error" hidden role="alert"></p><div class="form-actions"><button class="button primary" type="submit">Update password</button></div></form></section>
      <section class="panel resident-section-card resident-preferences-card"><div class="resident-section-heading"><div><p class="eyebrow">Preferences</p><h2>Notifications</h2></div></div><form id="resident-notification-settings-form" class="workflow-form"><label class="resident-preference"><input type="checkbox" name="email_enabled" ${preferences.email_enabled ? "checked" : ""} /> Email notifications</label><label class="resident-preference"><input type="checkbox" name="allocation_updates" ${preferences.allocation_updates !== false ? "checked" : ""} /> Allocation updates</label><label class="resident-preference"><input type="checkbox" name="document_updates" ${preferences.document_updates !== false ? "checked" : ""} /> Property document updates</label><label class="resident-preference"><input type="checkbox" name="property_updates" ${preferences.property_updates !== false ? "checked" : ""} /> Property record updates</label><label class="resident-preference"><input type="checkbox" name="estate_announcements" ${preferences.estate_announcements !== false ? "checked" : ""} /> Estate announcements</label><p class="muted">Preferences are saved to your account. Email delivery for resident updates is not currently enabled.</p><p class="form-error" hidden role="alert"></p><div class="form-actions"><button class="button primary" type="submit">Save preferences</button></div></form></section>
    </div>
  </section>`;
}

function residentContent(allocation) {
  if (state.userPage === "documents") return residentDocumentsPage(state.propertyAllocations || []);
  if (state.userPage === "notifications") return residentNotificationsPage(state.propertyAllocations || []);
  if (state.userPage === "allocation") return residentPropertyDetail(allocation);
  if (state.userPage === "settings") return residentAccountPage();
  return residentPropertyList(state.propertyAllocations || []);
}

export function userView() {
  const name = state.user?.full_name || "Account";
  const allocation = state.propertyDetail || state.propertyAllocations?.find((item) => item.id === state.selectedAllocationId) || null;
  const nav = [
    ["properties", "estate", "My Properties"],
    ["documents", "document", "Documents"],
    ["notifications", "records", "Notifications"],
    ["settings", "settings", "Account"],
  ];
  const heading = state.userPage === "allocation" && allocation
    ? `${escapeHtml(allocation.parcel.estate.name)} · Plot ${escapeHtml(allocation.parcel.plot_number)}`
    : state.userPage === "notifications" ? "Notifications"
      : state.userPage === "documents" ? "Documents"
        : state.userPage === "settings" ? "Account"
          : "My Properties";
  return `<div class="app-shell property-shell"><aside class="sidebar resident-sidebar"><a class="brand" href="#user">${brand()}</a><p class="sidebar-label">Resident portal</p><nav class="side-nav" aria-label="Resident portal navigation">${nav.map(([key, icon, label]) => `<button aria-label="${label}" class="${state.userPage === key || (key === "properties" && state.userPage === "allocation") ? "active" : ""}" data-action="user-page:${key}"><span class="nav-icon">${uiIcon(icon)}</span><span>${label}</span></button>`).join("")}</nav></aside><section class="main-area resident-main-area"><header class="app-header resident-app-header"><div class="breadcrumb resident-breadcrumb">Resident Portal <span>/</span> <strong>${heading}</strong></div><div class="header-tools resident-header-tools"><span class="workspace-status">${uiIcon("shield")} Property access</span><div class="profile"><div class="profile-avatar">${initials(name)}</div><span>${escapeHtml(name)}</span></div>${button("Sign out", "logout", "secondary")}</div></header><main class="page property-page resident-page">${residentContent(allocation)}</main></section></div>`;
}
