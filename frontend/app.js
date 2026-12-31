import { currentEndpoint, data, state } from "./js/data.js?v=20261230-auth-session-hardening";
import {
  API_REQUEST_TIMEOUT_MS,
  API_UPLOAD_TIMEOUT_MS,
  fetchJsonWithTimeout,
  fetchWithTimeout,
} from "./js/api-request.js?v=20261230-auth-session-hardening";
import { adminView } from "./js/views/admin.js?v=20261230-auth-session-hardening";
import { authView } from "./js/views/auth.js?v=20261230-auth-session-hardening";
import {
  allocationModal,
  boundaryGuidanceModal,
  parcelCreationModal,
  parcelModal,
  parcelBoundaryModal,
  parcelBoundaryHistoryModal,
  surveyComparisonModal,
  surveyCoordinatesModal,
  boundaryIssueReportModal,
  boundaryIssueDetailModal,
  propertySurveyPlanUploadModal,
  signOutConfirmationModal,
} from "./js/views/modals.js?v=20261230-auth-session-hardening";
import { invitationView, userView } from "./js/views/property.js?v=20261230-auth-session-hardening";
import { publicView } from "./js/views/public.js?v=20261230-desktop-feature-grid";

const app = document.querySelector("#app");
const apiBase = `${window.location.origin}/api`;
const accountApi = `${apiBase}/accounts`;
const recordsApi = `${apiBase}/records`;
const AUTH_INITIALIZATION_TIMEOUT_MS = 12_000;
let boundaryGuidanceWatchId = null;
let authGeneration = 0;
let sessionInvalidationStarted = false;
let authenticationRequestInFlight = false;
let authChannel = null;
try {
  if ("BroadcastChannel" in window) authChannel = new BroadcastChannel("terraledger-auth");
} catch {
  authChannel = null;
}

const protectedAccountEndpoints = new Set([
  "me",
  "profile",
  "notification-preferences",
  "email-change",
  "password-change",
]);
const publicAccountEndpoints = new Set([
  "csrf",
  "login",
  "register",
  "password-reset",
  "email-change/confirm",
  "logout",
]);

function pointInsidePolygon([longitude, latitude], polygon) {
  let inside = false;
  for (let index = 0, previous = polygon.length - 1; index < polygon.length; previous = index++) {
    const [x, y] = polygon[index];
    const [previousX, previousY] = polygon[previous];
    if ((y > latitude) !== (previousY > latitude)
      && longitude < ((previousX - x) * (latitude - y)) / (previousY - y) + x) inside = !inside;
  }
  return inside;
}

function boundaryDistance([longitude, latitude], polygon) {
  const radians = Math.PI / 180;
  const earthRadius = 6371008.8;
  const project = ([x, y]) => [
    (x - longitude) * radians * earthRadius * Math.cos(latitude * radians),
    (y - latitude) * radians * earthRadius,
  ];
  let closest = null;
  for (let index = 0; index < polygon.length; index += 1) {
    const start = project(polygon[index]);
    const end = project(polygon[(index + 1) % polygon.length]);
    const dx = end[0] - start[0];
    const dy = end[1] - start[1];
    const ratio = Math.max(0, Math.min(1, -(start[0] * dx + start[1] * dy) / (dx * dx + dy * dy)));
    const point = [start[0] + ratio * dx, start[1] + ratio * dy];
    const distance = Math.hypot(point[0], point[1]);
    if (!closest || distance < closest.distance) closest = { distance, point };
  }
  const bearing = (Math.atan2(-closest.point[0], -closest.point[1]) * 180 / Math.PI + 360) % 360;
  const direction = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][Math.round(bearing / 45) % 8];
  return { ...closest, direction };
}

function describeGuidance(position, polygon) {
  const inside = pointInsidePolygon([position.longitude, position.latitude], polygon);
  const nearest = boundaryDistance([position.longitude, position.latitude], polygon);
  return {
    inside,
    near: nearest.distance <= Math.max(5, position.accuracy),
    direction: nearest.direction,
    distance: nearest.distance,
    distanceText: `${Math.max(1, Math.round(nearest.distance))} metres`,
    accuracyText: `${Math.max(1, Math.round(position.accuracy))} metres`,
  };
}

function speakGuidance(result) {
  const guidance = state.boundaryGuidance;
  if (!guidance?.audio || !window.speechSynthesis) return;
  const message = result.inside
    ? `You are inside the recorded boundary. The nearest boundary is about ${result.distanceText} away.`
    : `You are approximately ${result.distanceText} outside the recorded ${result.direction} boundary.`;
  const now = Date.now();
  if (guidance.lastSpokenMessage === message && now - (guidance.lastSpokenAt || 0) < 15000) return;
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(new SpeechSynthesisUtterance(message));
  guidance.lastSpokenMessage = message;
  guidance.lastSpokenAt = now;
}

function cookieValue(name) {
  const cookie = document.cookie
    .split("; ")
    .find((entry) => entry.startsWith(`${name}=`));
  return cookie ? decodeURIComponent(cookie.split("=").slice(1).join("=")) : "";
}

function invitationAuthMode() {
  const requestedMode = new URLSearchParams(window.location.search).get("auth");
  return ["signin", "signup", "forgot"].includes(requestedMode) ? requestedMode : "signup";
}

async function getCsrfToken() {
  const response = await fetchWithTimeout(`${accountApi}/csrf/`, { credentials: "include" });
  if (!response.ok) throw new Error("Could not initialize secure account access.");
  const token = cookieValue("csrftoken");
  if (!token) throw new Error("Could not read the security token. Refresh and try again.");
  return token;
}

async function accountRequest(path, {
  method = "GET",
  payload,
  timeoutMs = API_REQUEST_TIMEOUT_MS,
} = {}) {
  const authGenerationAtRequest = authGeneration;
  const headers = { Accept: "application/json" };
  if (payload !== undefined) {
    headers["Content-Type"] = "application/json";
    headers["X-CSRFToken"] = await getCsrfToken();
  }

  const { response, isJson, result } = await fetchJsonWithTimeout(`${accountApi}/${path}/`, {
    method,
    headers,
    credentials: "include",
    body: payload === undefined ? undefined : JSON.stringify(payload),
  }, timeoutMs);
  const endpoint = path.split("?", 1)[0];
  if (!isJson) {
    const sessionEnded = protectedAccountEndpoints.has(endpoint)
      && (response.redirected || response.ok || response.status === 401);
    const error = new Error(sessionEnded
      ? "Your TerraLedger session has ended. Sign in again to continue."
      : "The account service returned an unexpected response. Try again.");
    error.status = sessionEnded ? 401 : response.status;
    if (sessionEnded && state.authStatus === "authenticated") {
      invalidateFrontendSession({ broadcast: true });
    }
    throw error;
  }
  if (authGenerationAtRequest !== authGeneration && !publicAccountEndpoints.has(endpoint)) {
    throw new Error("Your TerraLedger session has ended. Sign in again to continue.");
  }
  if (!response.ok) {
    const sessionEnded = response.status === 401 && protectedAccountEndpoints.has(endpoint);
    const error = new Error(sessionEnded
      ? "Your TerraLedger session has ended. Sign in again to continue."
      : result.detail || "The account request failed.");
    error.status = response.status;
    if (sessionEnded && state.authStatus === "authenticated") {
      invalidateFrontendSession({ broadcast: true });
    }
    throw error;
  }
  return result;
}

function clearSensitiveClientState() {
  Object.assign(data, {
    estates: [], parcels: [], allocations: [], companies: [], auditEvents: [],
    platformSummary: null, companySummary: null, estateOverview: null, estateDetail: null,
    settings: {}, companySettings: null, notificationPreferences: {}, boundaryIssues: [],
  });
  Object.assign(state, {
    authStatus: "unauthenticated",
    user: null, adminRole: null, activeCompanyId: null, propertyAllocations: [],
    residentNotificationPreferences: {}, residentMapScale: 1,
    propertyAllocation: null, propertyDetail: null, selectedAllocationId: null,
    propertyPassport: null, selectedPassportParcelId: null,
    propertySurveyAllocationId: null, propertyBoundaryAllocationId: null, boundaryGuidance: null,
    selectedParcel: null, selectedEstateId: null, editingEstate: null, modal: null,
    estateMapData: null, estateMapSearch: "", estateMapAllocationStatus: "", estateMapBoundaryStatus: "",
    estateMapPropertyType: "", estateMapViewport: { scale: 1, x: 0, y: 0 }, selectedEstateMapParcelId: null,
    surveyComparison: null,
    surveyCoordinatePlanId: null,
    boundaryIssueAllocationId: null, boundaryIssueDetail: null, boundaryIssueBoundary: null,
    boundaryIssueRelated: null, boundaryIssueSearch: "", boundaryIssueEstate: "", boundaryIssueCategory: "", boundaryIssueStatus: "",
    boundaryIssueHistory: [], recipientBoundaryIssues: [],
    adminAuthorized: false, workspaceLoadError: "", latestCompanyAdminInvitation: null,
    invitationActionError: "", invitationActionLoading: false,
    modal: null, signOutInProgress: false, signOutError: "", signOutIntent: "manual", toast: "",
  });
}

function notifyOtherTabsSessionEnded() {
  const message = { type: "signed-out", timestamp: Date.now() };
  try {
    authChannel?.postMessage(message);
  } catch {
    // The local storage event below is the supported fallback.
  }
  try {
    window.localStorage.setItem("terraledger:auth-event", JSON.stringify(message));
  } catch {
    // Private browsing or storage policy can block this; backend sessions still revoke access.
  }
}

function invalidateFrontendSession({
  broadcast = false,
  status = "session-expired",
  message = "Your session has ended. Sign in again to continue.",
} = {}) {
  if (sessionInvalidationStarted) return;
  sessionInvalidationStarted = true;
  authGeneration += 1;
  clearSensitiveClientState();
  state.authStatus = status;
  state.view = currentEndpoint === "public"
    ? "public"
    : state.companyAdminInvitationToken || state.allocationInvitationToken
      ? "invite"
      : "auth";
  state.authMode = "signin";
  state.toast = currentEndpoint === "public" ? "" : message;
  if (broadcast) notifyOtherTabsSessionEnded();
  render();
}

function acceptAuthenticatedUser(user) {
  authGeneration += 1;
  sessionInvalidationStarted = false;
  state.authStatus = "authenticated";
  state.user = user;
}

async function signOut({ invitationMode } = {}) {
  const hasInvitation = Boolean(
    state.allocationInvitationToken || state.companyAdminInvitationToken,
  );
  await accountRequest("logout", { method: "POST", payload: {} });
  authGeneration += 1;
  sessionInvalidationStarted = true;
  clearSensitiveClientState();
  state.authStatus = "unauthenticated";
  state.view = hasInvitation && !invitationMode ? "invite" : "auth";
  state.authMode = invitationMode || "signin";
  state.signOutInProgress = false;
  state.signOutError = "";
  state.signOutIntent = "manual";
  notifyOtherTabsSessionEnded();
  window.history.replaceState(
    {},
    "",
    hasInvitation ? window.location.pathname + window.location.search : window.location.pathname,
  );
  render();
}

function requestSignOut(intent = "manual") {
  if (state.signOutInProgress) return;
  state.signOutIntent = intent;
  state.signOutError = "";
  state.modal = "sign-out-confirmation";
  render();
  app.querySelector("#sign-out-cancel")?.focus({ preventScroll: true });
}

function cancelSignOut() {
  if (state.signOutInProgress) return;
  const intent = state.signOutIntent;
  state.modal = null;
  state.signOutIntent = "manual";
  state.signOutError = "";
  render();
  const selector = intent === "allocation-invitation"
    ? '[data-action="allocation-signout"]'
    : intent === "company-invitation"
      ? '[data-action="company-admin-signout"]'
      : '[data-action="logout"], [data-action="workspace-auth"]';
  app.querySelector(selector)?.focus({ preventScroll: true });
}

async function confirmSignOut() {
  if (state.signOutInProgress) return;
  const invitationMode = state.signOutIntent.endsWith("invitation") ? "signup" : undefined;
  state.signOutInProgress = true;
  state.signOutError = "";
  render();
  try {
    await signOut({ invitationMode });
  } catch (error) {
    try {
      await accountRequest("me");
    } catch (verificationError) {
      if (verificationError.status === 401) return;
    }
    state.signOutInProgress = false;
    state.signOutError = error.message || "Could not sign out. Check your connection and try again.";
    render();
  }
}

async function recordsRequest(path, { method = "GET", payload, formData } = {}) {
  const authGenerationAtRequest = authGeneration;
  const [route, query] = path.split("?", 2);
  const requestUrl = `${recordsApi}/${route.replace(/\/$/, "")}/${query === undefined ? "" : `?${query}`}`;
  const headers = { Accept: "application/json" };
  if (payload !== undefined || formData !== undefined) {
    if (payload !== undefined) headers["Content-Type"] = "application/json";
    headers["X-CSRFToken"] = await getCsrfToken();
  }
  const requestTimeoutMs = formData === undefined ? API_REQUEST_TIMEOUT_MS : API_UPLOAD_TIMEOUT_MS;
  const { response, isJson, result } = await fetchJsonWithTimeout(requestUrl, {
    method,
    headers,
    credentials: "include",
    body: formData === undefined ? (payload === undefined ? undefined : JSON.stringify(payload)) : formData,
  }, requestTimeoutMs);
  if (!isJson) {
    const sessionEnded = state.authStatus === "authenticated"
      && (response.redirected || response.ok || response.status === 401);
    const error = new Error(sessionEnded
      ? "Your TerraLedger session has ended. Sign in again to continue."
      : "The records service returned an unexpected response. Try again.");
    error.status = sessionEnded ? 401 : response.status;
    if (sessionEnded) invalidateFrontendSession({ broadcast: true });
    throw error;
  }
  if (authGenerationAtRequest !== authGeneration) {
    throw new Error("Your TerraLedger session has ended. Sign in again to continue.");
  }
  if (!response.ok) {
    const sessionEnded = response.status === 401 && state.authStatus === "authenticated";
    const error = new Error(sessionEnded
      ? "Your TerraLedger session has ended. Sign in again to continue."
      : result.detail || "Could not load records.");
    error.status = response.status;
    if (sessionEnded) invalidateFrontendSession({ broadcast: true });
    throw error;
  }
  return result;
}

async function loadRecords() {
  state.recordsLoading = true;
  try {
    if (currentEndpoint === "property") {
      const [property, preferences] = await Promise.all([
        recordsRequest("my-property"),
        accountRequest("notification-preferences"),
      ]);
      state.propertyAllocations = property.allocations || (property.allocation ? [property.allocation] : []);
      state.recipientBoundaryIssues = property.boundary_issues || [];
      state.propertyAllocation = property.allocation;
      state.residentNotificationPreferences = preferences.preferences;
      return;
    }

    const requests = [
      recordsRequest("estates"),
      recordsRequest("parcels"),
      recordsRequest("allocations"),
      recordsRequest("my-property"),
    ];
    const [estates, parcels, allocations, property] = await Promise.all(requests);
    data.estates = estates.estates;
    data.parcels = parcels.parcels;
    data.allocations = allocations.allocations;
    state.propertyAllocations = property.allocations || (property.allocation ? [property.allocation] : []);
    state.recipientBoundaryIssues = property.boundary_issues || [];
    state.propertyAllocation = property.allocation;
  } finally {
    state.recordsLoading = false;
  }
}

async function loadCompanyAdminInvitation() {
  if (!state.companyAdminInvitationToken) return;
  state.invitationLoading = true;
  state.invitationError = "";
  try {
    state.companyAdminInvitation = await recordsRequest(
      `company-admin-invitations/status/?token=${encodeURIComponent(state.companyAdminInvitationToken)}`,
    );
  } catch (error) {
    state.invitationError = error.message;
  } finally {
    state.invitationLoading = false;
  }
}

async function loadAllocationInvitation() {
  if (!state.allocationInvitationToken) return;
  state.invitationLoading = true;
  state.invitationError = "";
  try {
    state.allocationInvitation = await recordsRequest(
      `allocation-invitations/status/?token=${encodeURIComponent(state.allocationInvitationToken)}`,
    );
  } catch (error) {
    state.invitationError = error.message;
  } finally {
    state.invitationLoading = false;
  }
}

async function completeCompanyAdminInvitation(payload) {
  const result = await recordsRequest("company-admin-invitations/accept", {
    method: "POST",
    payload: { token: state.companyAdminInvitationToken, ...payload },
  });
  acceptAuthenticatedUser((await accountRequest("me")).user);
  state.companyAdminInvitation = result.company;
  state.companyAdminInvitationToken = null;
  state.invitationAccepted = true;
  state.invitationActionError = "";
  state.invitationActionLoading = false;
  window.history.replaceState({}, "", window.location.pathname);
  state.view = "invite";
  render();
}

function acceptCompanyAdminInvitationForSignedInUser() {
  state.invitationActionError = "";
  state.invitationActionLoading = true;
  render();
  completeCompanyAdminInvitation({}).catch((error) => {
    state.invitationActionError = error.message || "Could not accept this invitation. Please try again.";
    state.invitationActionLoading = false;
    render();
  });
}

async function completeAllocationInvitation(payload = {}) {
  await recordsRequest("allocation-invitations/accept", {
    method: "POST",
    payload: { token: state.allocationInvitationToken, ...payload },
  });
  acceptAuthenticatedUser((await accountRequest("me")).user);
  state.allocationInvitationToken = null;
  state.invitationError = "";
  state.propertyDetail = null;
  state.selectedAllocationId = null;
  window.history.replaceState({}, "", window.location.pathname);
  await loadRecords();
  state.userPage = "properties";
  state.view = "user";
  state.toast = "Allocation linked to your account.";
  render();
}

async function loadPropertyDetail(allocationId) {
  state.recordsLoading = true;
  try {
    const result = await recordsRequest(`my-property/${allocationId}/passport`);
    state.selectedAllocationId = Number(allocationId);
    state.propertyDetail = result.allocation;
    state.propertyPassport = result.passport;
    state.recipientBoundaryIssues = result.allocation.status === "active"
      ? (await recordsRequest(`my-property/${allocationId}/boundary-issues`)).issues : [];
    state.propertyTab = "overview";
    state.userPage = "allocation";
    state.view = "user";
  } catch (error) {
    state.toast = error.message;
  } finally {
    state.recordsLoading = false;
    render();
  }
}

async function loadCompanyPropertyPassport(parcelId) {
  state.recordsLoading = true;
  state.propertyPassport = null;
  state.propertyTab = "overview";
  state.residentMapScale = 1;
  try {
    const result = await recordsRequest(
      `companies/${state.activeCompanyId}/parcels/${parcelId}/passport`,
    );
    state.selectedPassportParcelId = Number(parcelId);
    state.propertyPassport = result.passport;
    state.adminPage = "property-passport";
    state.view = "admin";
  } catch (error) {
    state.toast = error.message;
  } finally {
    state.recordsLoading = false;
    render();
  }
}

async function loadAdminRecords(companyId = state.activeCompanyId) {
  state.recordsLoading = true;
  state.workspaceLoadError = "";
  try {
    if (state.user.is_platform_admin) {
      state.adminRole = "platform";
      const [summary, companies, auditEvents, settings] = await Promise.all([
        recordsRequest("platform/dashboard"),
        recordsRequest("platform/companies"),
        recordsRequest("platform/audit-events"),
        recordsRequest("platform/settings"),
      ]);
      data.platformSummary = summary;
      data.companies = companies.companies;
      data.auditEvents = auditEvents.events;
      data.settings = Object.fromEntries(settings.settings.map((item) => [item.key, item.value]));
      return;
    }

    const companies = state.user.company_admin_companies || [];
    const company = companies.find((item) => item.id === Number(companyId)) || companies[0];
    if (!company) throw new Error("No active Company Admin membership was found.");
    state.adminRole = "company";
    state.activeCompanyId = company.id;
    const prefix = `companies/${company.id}`;
    const [summary, estates, estateOverview, parcels, allocations, settings, boundaryIssues] = await Promise.all([
      recordsRequest(`${prefix}/dashboard`),
      recordsRequest(`${prefix}/estates`),
      recordsRequest(`${prefix}/estates/overview`),
      recordsRequest(`${prefix}/parcels`),
      recordsRequest(`${prefix}/allocations`),
      recordsRequest(`${prefix}/settings`),
      recordsRequest(`${prefix}/boundary-issues`),
    ]);
    data.companySummary = summary;
    data.estates = estates.estates;
    data.estateOverview = estateOverview;
    data.parcels = parcels.parcels;
    data.allocations = allocations.allocations;
    data.settings = settings.settings;
    data.companySettings = settings.company;
    data.notificationPreferences = settings.notification_preferences || {};
    data.boundaryIssues = boundaryIssues.issues || [];
  } catch (error) {
    state.workspaceLoadError = error.message || "Workspace records could not be loaded.";
    throw error;
  } finally {
    state.recordsLoading = false;
  }
}

async function openAdminWorkspace(user) {
  state.user = user;
  state.authStatus = "authenticated";
  sessionInvalidationStarted = false;
  state.adminAuthorized = Boolean(
    user.is_platform_admin || user.company_admin_companies?.length,
  );
  state.view = "admin";
  if (!state.adminAuthorized) {
    render();
    return;
  }

  const loading = loadAdminRecords();
  render();
  try {
    await loading;
  } catch {
    // Keep the authenticated session and show the workspace loading error.
  }
  render();
}

async function loadEstateDetail(estateId) {
  state.recordsLoading = true;
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/estates/${estateId}`);
    state.selectedEstateId = Number(estateId);
    data.estateDetail = result.estate;
    state.estateMapData = null;
    state.selectedEstateMapParcelId = null;
    state.estateMapViewport = { scale: 1, x: 0, y: 0 };
    state.adminPage = "estate-detail";
  } catch (error) {
    state.toast = error.message;
  } finally {
    state.recordsLoading = false;
    render();
  }
}

async function loadEstateMap({ append = false } = {}) {
  if (!state.selectedEstateId) return;
  state.recordsLoading = true;
  try {
    const query = new URLSearchParams({ limit: "150", offset: String(append ? (state.estateMapData?.parcels?.length || 0) : 0) });
    if (state.estateMapSearch) query.set("search", state.estateMapSearch);
    if (state.estateMapAllocationStatus) query.set("allocation_status", state.estateMapAllocationStatus);
    if (state.estateMapBoundaryStatus) query.set("boundary_status", state.estateMapBoundaryStatus);
    if (state.estateMapPropertyType) query.set("property_type", state.estateMapPropertyType);
    const result = await recordsRequest(`companies/${state.activeCompanyId}/estates/${state.selectedEstateId}/map?${query}`);
    state.estateMapData = append && state.estateMapData
      ? { ...result, parcels: [...state.estateMapData.parcels, ...result.parcels], pagination: { ...result.pagination, returned: state.estateMapData.parcels.length + result.parcels.length } }
      : result;
  } catch (error) {
    state.toast = error.message;
  } finally {
    state.recordsLoading = false;
    render();
  }
}

async function submitEstate(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  const formData = new FormData(form);
  const image = formData.get("image");
  const removeImage = formData.get("remove_image") === "true";
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const estateId = state.editingEstate?.id;
    const result = await recordsRequest(
      estateId ? `companies/${state.activeCompanyId}/estates/${estateId}` : `companies/${state.activeCompanyId}/estates`,
      image?.size || removeImage
        ? { method: "POST", formData }
        : {
            method: estateId ? "PATCH" : "POST",
            payload: Object.fromEntries([...formData.entries()].filter(([key]) => key !== "image")),
          },
    );
    state.modal = null;
    state.editingEstate = null;
    state.toast = estateId ? "Estate updated." : "Estate created.";
    await loadAdminRecords();
    if (estateId) {
      data.estateDetail = result.estate;
      state.adminPage = "estate-detail";
    }
    render();
  } catch (error) {
    errorMessage.textContent = error.message || "The estate could not be saved. Try a smaller image or continue without one.";
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function submitAllocation(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/allocations`, {
      method: "POST",
      payload: Object.fromEntries(new FormData(form)),
    });
    state.modal = null;
    await loadAdminRecords();
    state.adminPage = "allocations";
    state.toast = result.allocation.invitation?.status === "failed"
      ? "Allocation completed, but the notification failed. Use Resend invitation to retry."
      : "Allocation completed. The invitation was accepted by the configured email backend.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function submitParcel(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/parcels`, {
      method: "POST",
      payload: Object.fromEntries(new FormData(form)),
    });
    state.modal = null;
    state.adminPage = "parcels";
    state.toast = `${result.parcel.name} is now available for allocation.`;
    await loadAdminRecords();
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

function boundaryPointRow(sequence) {
  return `<div class="form-grid boundary-point-row" data-sequence="${sequence}"><label>Point / beacon<input name="point_id" maxlength="100" value="${sequence}" required /></label><label>Latitude<input name="latitude" type="number" step="any" /></label><label>Longitude<input name="longitude" type="number" step="any" /></label><label>Easting<input name="easting" type="number" step="any" /></label><label>Northing<input name="northing" type="number" step="any" /></label><label>Notes <span class="field-optional">Optional</span><input name="notes" maxlength="2000" /></label><button type="button" class="button secondary small" data-action="remove-boundary-point">Remove</button></div>`;
}

async function submitParcelBoundary(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const fields = new FormData(form);
    const points = [...form.querySelectorAll(".boundary-point-row")].map((row, index) => {
      const value = (name) => row.querySelector(`[name="${name}"]`)?.value ?? "";
      return { point_id: value("point_id"), sequence: index + 1, latitude: value("latitude"), longitude: value("longitude"), easting: value("easting"), northing: value("northing"), notes: value("notes") };
    });
    await recordsRequest(`companies/${state.activeCompanyId}/parcels/${state.selectedPassportParcelId}/boundary/draft`, {
      method: "POST", payload: {
        points, coordinate_reference_system: fields.get("coordinate_reference_system"), datum: fields.get("datum"),
        registration_method: fields.get("registration_method"), reason: fields.get("reason"),
      },
    });
    state.modal = null;
    state.toast = "Boundary draft saved. Submit it for review when the coordinates are ready.";
    await loadCompanyPropertyPassport(state.selectedPassportParcelId);
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function submitBoundaryForReview() {
  try {
    await recordsRequest(`companies/${state.activeCompanyId}/parcels/${state.selectedPassportParcelId}/boundary/submit`, { method: "POST", payload: {} });
    state.toast = "Boundary submitted for review.";
    await loadCompanyPropertyPassport(state.selectedPassportParcelId);
  } catch (error) { state.toast = error.message; render(); }
}

async function reviewBoundary(status) {
  const reviewNotes = window.prompt(status === "verified" ? "Approval notes" : "Review notes (required)");
  if (!reviewNotes?.trim()) return;
  try {
    await recordsRequest(`companies/${state.activeCompanyId}/parcels/${state.selectedPassportParcelId}/boundary/review`, {
      method: "POST", payload: { status, review_notes: reviewNotes.trim() },
    });
    state.toast = status === "verified" ? "Boundary verified." : "Boundary review recorded.";
    await loadCompanyPropertyPassport(state.selectedPassportParcelId);
  } catch (error) { state.toast = error.message; render(); }
}

async function loadBoundaryHistory() {
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/parcels/${state.selectedPassportParcelId}/boundary/history`);
    state.boundaryHistory = result.versions;
    state.modal = "boundary-history";
    render();
  } catch (error) { state.toast = error.message; render(); }
}

async function runSurveyComparison(surveyPlanId) {
  const accuracy = window.prompt("Survey accuracy tolerance in metres (leave blank if unknown)", "");
  if (accuracy === null) return;
  const area = window.prompt("Area tolerance as a percentage (leave blank if unknown)", "");
  if (area === null) return;
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/survey-plans/${surveyPlanId}/comparisons`, {
      method: "POST", payload: { accuracy_tolerance_m: accuracy.trim(), area_tolerance_percent: area.trim() },
    });
    state.surveyComparison = result.comparison;
    state.modal = "survey-comparison";
    render();
  } catch (error) { state.toast = error.message; render(); }
}

async function reviewSurveyComparison(decision) {
  const notes = window.prompt("Review notes (required)");
  if (!notes?.trim()) return;
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/survey-plans/${state.surveyComparison.survey_plan_id}/comparisons/${state.surveyComparison.id}/review`, {
      method: "POST", payload: { decision, notes: notes.trim() },
    });
    state.surveyComparison = result.comparison;
    state.toast = "Comparison decision recorded. Parcel geometry and allocation were not changed.";
    render();
  } catch (error) { state.toast = error.message; render(); }
}

async function saveSurveyCoordinates(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const values = new FormData(form);
    let points;
    try { points = JSON.parse(values.get("points")); } catch { throw new Error("Coordinate points must be valid JSON."); }
    await recordsRequest(`companies/${state.activeCompanyId}/survey-plans/${state.surveyCoordinatePlanId}/coordinates`, {
      method: "POST", payload: {
        points, source: values.get("source"), independence: values.get("independence"),
        coordinate_reference_system: values.get("coordinate_reference_system"), datum: values.get("datum"), notes: values.get("notes"),
      },
    });
    state.modal = null;
    state.toast = "Survey coordinate set saved with its provenance. It does not change the parcel boundary.";
    await loadCompanyPropertyPassport(state.selectedPassportParcelId);
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally { if (submitButton.isConnected) submitButton.disabled = false; }
}

async function recordManualSurveyReview(surveyPlanId) {
  const status = window.prompt("Manual document review status: under_review, insufficient_information, referred_to_surveyor, or rejected", "insufficient_information");
  if (!status) return;
  const notes = window.prompt("Manual review notes (required)");
  if (!notes?.trim()) return;
  try {
    await recordsRequest(`companies/${state.activeCompanyId}/survey-plans/${surveyPlanId}/manual-review`, { method: "POST", payload: { status: status.trim(), notes: notes.trim() } });
    state.toast = "Manual document review recorded. No geometry was inferred.";
    await loadCompanyPropertyPassport(state.selectedPassportParcelId);
  } catch (error) { state.toast = error.message; render(); }
}

function currentPositionOnce() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) { reject(new Error("This browser does not support location sharing.")); return; }
    navigator.geolocation.getCurrentPosition(resolve, (error) => reject(new Error(error.message || "Your location could not be obtained.")), {
      enableHighAccuracy: true, timeout: 15000, maximumAge: 0,
    });
  });
}

async function submitBoundaryIssue(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const formData = new FormData(form);
    if (formData.get("gps_permission") === "true") {
      const position = await currentPositionOnce();
      formData.set("gps_latitude", String(position.coords.latitude));
      formData.set("gps_longitude", String(position.coords.longitude));
      formData.set("gps_accuracy_m", String(position.coords.accuracy));
    }
    await recordsRequest(`my-property/${state.boundaryIssueAllocationId}/boundary-issues`, { method: "POST", formData });
    state.modal = null;
    state.toast = "Boundary issue submitted for company review. Your report did not change the registered boundary.";
    await loadPropertyDetail(state.boundaryIssueAllocationId);
  } catch (error) {
    errorMessage.textContent = error.message || "The boundary issue could not be submitted.";
    errorMessage.hidden = false;
  } finally { if (submitButton.isConnected) submitButton.disabled = false; }
}

async function openBoundaryIssue(issueId) {
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/boundary-issues/${issueId}`);
    state.boundaryIssueDetail = result.issue;
    state.boundaryIssueBoundary = result.boundary;
    state.boundaryIssueRelated = { surveyPlans: result.survey_plans || [], comparisons: result.comparisons || [] };
    state.boundaryIssueHistory = result.boundary_history || [];
    state.modal = "boundary-issue-detail";
    render();
  } catch (error) { state.toast = error.message; render(); }
}

async function reviewBoundaryIssue(nextStatus) {
  const notes = window.prompt(`Review notes for ${nextStatus.replaceAll("_", " ")} (required)`);
  if (!notes?.trim()) return;
  const recipientUpdate = window.prompt("Message visible to the recipient (optional)", "");
  if (recipientUpdate === null) return;
  try {
    const result = await recordsRequest(`companies/${state.activeCompanyId}/boundary-issues/${state.boundaryIssueDetail.id}/review`, {
      method: "POST", payload: { status: nextStatus, notes: notes.trim(), recipient_update: recipientUpdate.trim() },
    });
    state.boundaryIssueDetail = result.issue;
    state.toast = "Boundary issue review recorded. The registered boundary was not changed.";
    await loadAdminRecords();
    state.modal = "boundary-issue-detail";
    render();
  } catch (error) { state.toast = error.message; render(); }
}

async function respondToBoundaryIssue(issueId, allocationId) {
  const response = window.prompt("Provide the additional information requested by the reviewer.");
  if (!response?.trim()) return;
  try {
    await recordsRequest(`my-property/${allocationId}/boundary-issues/${issueId}/respond`, {
      method: "POST", payload: { response: response.trim() },
    });
    state.toast = "Additional information sent to the company reviewer.";
    await loadPropertyDetail(allocationId);
  } catch (error) { state.toast = error.message; render(); }
}

async function uploadPropertySurveyPlan(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  const progress = form.querySelector(".survey-upload-progress");
  const progressLabel = form.querySelector(".survey-upload-progress-label");
  errorMessage.hidden = true;
  submitButton.disabled = true;
  progress.hidden = false;
  progress.value = 0;
  progressLabel.hidden = false;
  progressLabel.textContent = "Preparing upload…";
  try {
    const csrfToken = await getCsrfToken();
    const formData = new FormData(form);
    const allocationId = state.propertySurveyAllocationId;
    const result = await new Promise((resolve, reject) => {
      const request = new XMLHttpRequest();
      request.open("POST", `${recordsApi}/my-property/${allocationId}/survey-plans/`);
      request.withCredentials = true;
      request.setRequestHeader("Accept", "application/json");
      request.setRequestHeader("X-CSRFToken", csrfToken);
      request.upload.addEventListener("progress", (event) => {
        if (!event.lengthComputable) return;
        const percentage = Math.round((event.loaded / event.total) * 100);
        progress.value = percentage;
        progressLabel.textContent = `Uploading survey plan… ${percentage}%`;
      });
      request.addEventListener("load", () => {
        let payload = {};
        try { payload = JSON.parse(request.responseText); } catch { reject(new Error("The server returned an invalid upload response.")); return; }
        if (request.status < 200 || request.status >= 300) { reject(new Error(payload.detail || "The survey plan could not be uploaded.")); return; }
        resolve(payload);
      });
      request.addEventListener("error", () => reject(new Error("The survey plan upload failed. Check your connection and try again.")));
      request.addEventListener("abort", () => reject(new Error("The survey plan upload was cancelled.")));
      request.send(formData);
    });
    await loadRecords();
    state.propertyDetail = state.propertyAllocations.find(
      (allocation) => allocation.id === Number(allocationId),
    ) || null;
    state.modal = null;
    state.propertySurveyAllocationId = null;
    state.toast = result.duplicate
      ? "This survey plan is already saved for this property."
      : "Survey plan saved. Submitted coordinates are not published as property boundaries.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
    progressLabel.textContent = "Upload did not complete.";
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

function beginBoundaryGuidance() {
  const guidance = state.boundaryGuidance;
  const allocation = state.propertyAllocations.find(
    (item) => item.id === Number(guidance?.allocationId),
  );
  if (!allocation || allocation.parcel.boundary_verified !== true
    || allocation.parcel.boundary_coordinate_reference_system !== "EPSG:4326"
    || !Array.isArray(allocation.parcel.boundary_coordinates)
    || allocation.parcel.boundary_coordinates.length < 3) {
    state.boundaryGuidance = { ...guidance, error: "This property needs a verified WGS84 boundary before guidance can start." };
    render();
    return;
  }
  if (!navigator.geolocation) {
    state.boundaryGuidance = { ...guidance, error: "This browser does not support live location." };
    render();
    return;
  }
  state.boundaryGuidance = { ...guidance, active: true, error: "Requesting your location…" };
  render();
  boundaryGuidanceWatchId = navigator.geolocation.watchPosition(
    (position) => {
      const currentPosition = {
        latitude: position.coords.latitude,
        longitude: position.coords.longitude,
        accuracy: position.coords.accuracy,
      };
      if (currentPosition.accuracy > 50) {
        state.boundaryGuidance = {
          ...state.boundaryGuidance,
          position: currentPosition,
          result: null,
          error: `Location accuracy is about ${Math.round(currentPosition.accuracy)} metres. Move to an open area and wait for a more accurate reading.`,
        };
      } else {
        const result = describeGuidance(currentPosition, allocation.parcel.boundary_coordinates);
        state.boundaryGuidance = { ...state.boundaryGuidance, position: currentPosition, result, error: "" };
        speakGuidance(result);
      }
      render();
    },
    (error) => {
      const message = error.code === error.PERMISSION_DENIED
        ? "Location permission was not granted. You can enable it in your browser settings and try again."
        : "Your location could not be read. Check GPS, network, and browser permissions, then try again.";
      state.boundaryGuidance = { ...state.boundaryGuidance, active: false, error: message };
      render();
    },
    { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 },
  );
}

function stopBoundaryGuidance() {
  if (boundaryGuidanceWatchId !== null) navigator.geolocation?.clearWatch(boundaryGuidanceWatchId);
  boundaryGuidanceWatchId = null;
  if (window.speechSynthesis) window.speechSynthesis.cancel();
  state.boundaryGuidance = null;
  state.modal = null;
  render();
}

async function saveCompanyInformation(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await recordsRequest(
      `companies/${state.activeCompanyId}/settings`,
      { method: "POST", payload: Object.fromEntries(new FormData(form)) },
    );
    data.companySettings = result.company;
    await loadAdminRecords();
    state.toast = "Company information saved.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function saveAccountProfile(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await accountRequest("profile", {
      method: "PATCH",
      payload: { full_name: new FormData(form).get("full_name") },
    });
    state.user = result.user;
    state.toast = "Account name saved.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function submitPasswordChange(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  const values = new FormData(form);
  errorMessage.hidden = true;
  if (values.get("new_password") !== values.get("confirm_password")) {
    errorMessage.textContent = "The new passwords do not match.";
    errorMessage.hidden = false;
    return;
  }
  submitButton.disabled = true;
  try {
    const result = await accountRequest("password-change", {
      method: "POST",
      payload: {
        current_password: values.get("current_password"),
        new_password: values.get("new_password"),
      },
    });
    form.reset();
    state.toast = result.detail;
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function saveNotificationPreferences(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  const values = new FormData(form);
  const notificationPreferences = Object.fromEntries(
    ["property_allocation", "boundary_issue"].map((key) => [key, values.get(key) === "on"]),
  );
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await recordsRequest(
      `companies/${state.activeCompanyId}/settings`,
      { method: "POST", payload: { notification_preferences: notificationPreferences } },
    );
    data.notificationPreferences = notificationPreferences;
    data.settings = result.settings;
    state.toast = "Notification preferences saved.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function saveResidentNotificationPreferences(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  const values = new FormData(form);
  const preferences = Object.fromEntries(
    ["email_enabled", "allocation_updates", "document_updates", "property_updates", "estate_announcements"]
      .map((key) => [key, values.get(key) === "on"]),
  );
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await accountRequest("notification-preferences", {
      method: "PATCH",
      payload: preferences,
    });
    state.residentNotificationPreferences = result.preferences;
    state.toast = "Notification preferences saved.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function resendAllocationInvitation(allocationId) {
  try {
    const result = await recordsRequest(
      `companies/${state.activeCompanyId}/allocations/${allocationId}/resend-invitation`,
      { method: "POST", payload: {} },
    );
    await loadAdminRecords();
    state.adminPage = "allocations";
    state.toast = result.allocation.invitation?.status === "failed"
      ? "Allocation remains complete, but the notification retry failed."
      : "A new invitation was accepted by the configured email backend. Previous invitation links are invalid.";
    render();
  } catch (error) {
    state.toast = error.message;
    render();
  }
}

async function revokeAllocation(allocationId) {
  if (!window.confirm("Revoke this allocation? Its historical record will be retained and the parcel will become available for a new allocation.")) return;
  try {
    await recordsRequest(
      `companies/${state.activeCompanyId}/allocations/${allocationId}/revoke`,
      { method: "POST", payload: {} },
    );
    await loadAdminRecords();
    state.adminPage = "allocations";
    state.toast = "Allocation revoked. The parcel is now available to allocate again.";
    render();
  } catch (error) {
    state.toast = error.message;
    render();
  }
}

async function changeEstateStatus(estateId, status) {
  try {
    await recordsRequest(`companies/${state.activeCompanyId}/estates/${estateId}/${status}`, { method: "POST", payload: {} });
    state.toast = `Estate ${status}.`;
    await loadAdminRecords();
    if (data.estateDetail?.id === Number(estateId)) {
      data.estateDetail = data.estates.find((estate) => estate.id === Number(estateId)) || null;
    }
    render();
  } catch (error) {
    state.toast = error.message;
    render();
  }
}

async function submitAuthentication(form) {
  if (authenticationRequestInFlight) return;
  authenticationRequestInFlight = true;
  const errorMessage = form.querySelector("#auth-error");
  const submitButton = form.querySelector('[type="submit"]');
  const values = new FormData(form);
  const isSignUp = state.authMode === "signup";
  const payload = {
    email: values.get("email"),
    password: values.get("password"),
  };
  if (isSignUp) payload.full_name = values.get("full_name");

  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    if (state.allocationInvitationToken && isSignUp) {
      await completeAllocationInvitation({
        full_name: payload.full_name,
        password: payload.password,
      });
      return;
    }
    if (state.companyAdminInvitationToken && isSignUp) {
      await completeCompanyAdminInvitation({
        full_name: payload.full_name,
        password: payload.password,
      });
      return;
    }
    await accountRequest(isSignUp ? "register" : "login", {
      method: "POST",
      payload,
    });
    authGeneration += 1;
    sessionInvalidationStarted = false;
    const { user } = await accountRequest("me");
    acceptAuthenticatedUser(user);
    if (state.allocationInvitationToken) {
      await completeAllocationInvitation({});
      return;
    }
    if (state.companyAdminInvitationToken) {
      await completeCompanyAdminInvitation({});
      return;
    }
    if (currentEndpoint === "admin") {
      await openAdminWorkspace(user);
      return;
    }
    await loadRecords();
    state.view = "user";
    render();
  } catch (error) {
    state.recordsLoading = false;
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    authenticationRequestInFlight = false;
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function submitCompanyRegistration(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  const values = new FormData(form);
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    await recordsRequest("platform/companies/register", {
      method: "POST",
      payload: Object.fromEntries(values),
    });
    state.modal = null;
    await loadAdminRecords();
    state.adminPage = "companies";
    state.toast = "Company created. Invite its administrator when you are ready.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function submitCompanyAdminInvitation(form) {
  const errorMessage = form.querySelector(".form-error");
  const submitButton = form.querySelector('[type="submit"]');
  const email = new FormData(form).get("email");
  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await recordsRequest(`platform/companies/${state.invitationCompanyId}/invite-first-admin`, {
      method: "POST",
      payload: { email },
    });
    state.latestCompanyAdminInvitation = result.invitation_url
      ? {
          ...result.invitation,
          url: result.invitation_url,
          emailDeliveryWarning: result.email_delivery_warning || "",
        }
      : null;
    state.modal = state.latestCompanyAdminInvitation ? "company-admin-invitation-sent" : null;
    state.invitationCompanyId = null;
    await loadAdminRecords();
    state.adminPage = "companies";
    state.toast = state.latestCompanyAdminInvitation
      ? result.email_delivery_warning || "Invitation issued. Use the link shown in the confirmation."
      : "Company Admin invitation sent.";
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

async function submitPasswordReset(form) {
  const errorMessage = form.querySelector("#auth-error");
  const submitButton = form.querySelector('[type="submit"]');
  const values = new FormData(form);

  errorMessage.hidden = true;
  submitButton.disabled = true;
  try {
    const result = await accountRequest("password-reset", {
      method: "POST",
      payload: { email: values.get("email") },
    });
    state.passwordResetNotice = result.detail;
    render();
  } catch (error) {
    errorMessage.textContent = error.message;
    errorMessage.hidden = false;
  } finally {
    if (submitButton.isConnected) submitButton.disabled = false;
  }
}

function endpointUrl(endpoint) {
  if (endpoint === "public") return currentEndpoint === "public" ? "./" : "../";
  if (endpoint === "admin")
    return currentEndpoint === "public"
      ? "workspace/"
      : currentEndpoint === "admin"
        ? "./"
        : "../workspace/";
  return currentEndpoint === "public"
    ? "property/"
    : currentEndpoint === "property"
      ? "./"
      : "../property/";
}

function navigateTo(endpoint) {
  window.location.assign(endpointUrl(endpoint));
}

function sessionInitializingView() {
  return `<main class="auth-session-page"><section class="auth-session-loading" role="status" aria-live="polite"><span class="auth-session-spinner" aria-hidden="true"></span><h1>Checking your TerraLedger session</h1><p>Confirming your account access before opening the dashboard.</p></section></main>`;
}

function render() {
  if (currentEndpoint !== "public" && state.authStatus === "initializing") {
    app.innerHTML = sessionInitializingView();
    return;
  }
  let markup =
    state.view === "public"
      ? publicView()
      : state.view === "admin"
        ? adminView()
        : state.view === "auth"
          ? authView()
          : state.view === "invite"
            ? invitationView()
            : userView();

  if (state.modal === "allocation") markup += allocationModal();
  if (state.modal === "parcel-creation") markup += parcelCreationModal();
  if (state.modal === "parcel") markup += parcelModal();
  if (state.modal === "property-survey-upload") markup += propertySurveyPlanUploadModal();
  if (state.modal === "parcel-boundary") markup += parcelBoundaryModal();
  if (state.modal === "boundary-history") markup += parcelBoundaryHistoryModal();
  if (state.modal === "survey-comparison") markup += surveyComparisonModal();
  if (state.modal === "survey-coordinates") markup += surveyCoordinatesModal();
  if (state.modal === "boundary-issue-report") markup += boundaryIssueReportModal();
  if (state.modal === "boundary-issue-detail") markup += boundaryIssueDetailModal();
  if (state.modal === "boundary-guidance") markup += boundaryGuidanceModal();
  if (state.modal === "sign-out-confirmation") markup += signOutConfirmationModal();
  if (state.toast) markup += `<div class="toast">${state.toast}</div>`;
  app.innerHTML = markup;
  bind();
  const publicNav = app.querySelector(".tl-nav");
  if (publicNav) publicNav.classList.toggle("scrolled", window.scrollY > 8);
}

function bind() {
  app.querySelectorAll("[data-action]").forEach((element) => {
    element.addEventListener("click", (event) => handle(element.dataset.action, event));
  });
  const signOutDialog = app.querySelector("#sign-out-dialog");
  if (signOutDialog) {
    const focusTarget = state.signOutInProgress
      ? signOutDialog
      : signOutDialog.querySelector("#sign-out-cancel");
    focusTarget?.focus({ preventScroll: true });
    signOutDialog.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        if (!state.signOutInProgress) cancelSignOut();
        return;
      }
      if (event.key !== "Tab") return;
      if (state.signOutInProgress) {
        event.preventDefault();
        return;
      }
      const controls = [...signOutDialog.querySelectorAll("button:not([disabled])")];
      if (!controls.length) {
        event.preventDefault();
        signOutDialog.focus();
        return;
      }
      const first = controls[0];
      const last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });
    app.querySelector(".sign-out-backdrop")?.addEventListener("click", (event) => {
      if (event.target === event.currentTarget && !state.signOutInProgress) cancelSignOut();
    });
  }
  app.querySelectorAll(".tl-nav-links a").forEach((link) => {
    link.addEventListener("click", () => {
      state.publicMenuOpen = false;
      app.querySelector(".tl-nav-links")?.classList.remove("is-open");
      app.querySelector(".tl-menu-toggle")?.setAttribute("aria-expanded", "false");
    });
  });
  const authForm = app.querySelector("#auth-form");
  if (authForm) {
    authForm.addEventListener("submit", (event) => {
      event.preventDefault();
      submitAuthentication(authForm);
    });
  }
  const passwordResetForm = app.querySelector("#password-reset-form");
  if (passwordResetForm) {
    passwordResetForm.addEventListener("submit", (event) => {
      event.preventDefault();
      submitPasswordReset(passwordResetForm);
    });
  }
  const companyForm = app.querySelector("#company-registration-form");
  if (companyForm) companyForm.addEventListener("submit", (event) => { event.preventDefault(); submitCompanyRegistration(companyForm); });
  const invitationForm = app.querySelector("#company-admin-invitation-form");
  if (invitationForm) invitationForm.addEventListener("submit", (event) => { event.preventDefault(); submitCompanyAdminInvitation(invitationForm); });
  const estateForm = app.querySelector("#estate-form");
  if (estateForm) estateForm.addEventListener("submit", (event) => { event.preventDefault(); submitEstate(estateForm); });
  const estateImageInput = app.querySelector("#estate-image");
  if (estateImageInput) {
    estateImageInput.addEventListener("change", () => {
      const file = estateImageInput.files?.[0];
      const selection = app.querySelector("#estate-image-selection");
      const fileName = app.querySelector("#estate-image-name");
      if (!selection || !fileName) return;
      fileName.textContent = file?.name || "";
      selection.hidden = !file;
    });
  }
  const allocationForm = app.querySelector("#allocation-form");
  if (allocationForm) allocationForm.addEventListener("submit", (event) => { event.preventDefault(); submitAllocation(allocationForm); });
  const parcelCreationForm = app.querySelector("#parcel-creation-form");
  if (parcelCreationForm) parcelCreationForm.addEventListener("submit", (event) => { event.preventDefault(); submitParcel(parcelCreationForm); });
  const propertySurveyPlanUploadForm = app.querySelector("#property-survey-plan-upload-form");
  if (propertySurveyPlanUploadForm) propertySurveyPlanUploadForm.addEventListener("submit", (event) => {
    event.preventDefault();
    uploadPropertySurveyPlan(propertySurveyPlanUploadForm);
  });
  const parcelBoundaryForm = app.querySelector("#parcel-boundary-form");
  if (parcelBoundaryForm) parcelBoundaryForm.addEventListener("submit", (event) => { event.preventDefault(); submitParcelBoundary(parcelBoundaryForm); });
  const surveyCoordinatesForm = app.querySelector("#survey-coordinates-form");
  if (surveyCoordinatesForm) surveyCoordinatesForm.addEventListener("submit", (event) => { event.preventDefault(); saveSurveyCoordinates(surveyCoordinatesForm); });
  const boundaryIssueForm = app.querySelector("#boundary-issue-form");
  if (boundaryIssueForm) boundaryIssueForm.addEventListener("submit", (event) => { event.preventDefault(); submitBoundaryIssue(boundaryIssueForm); });
  const companyInfoForm = app.querySelector("#company-info-form");
  if (companyInfoForm) companyInfoForm.addEventListener("submit", (event) => {
    event.preventDefault();
    saveCompanyInformation(companyInfoForm);
  });
  const accountProfileForm = app.querySelector("#account-profile-form");
  if (accountProfileForm) accountProfileForm.addEventListener("submit", (event) => {
    event.preventDefault();
    saveAccountProfile(accountProfileForm);
  });
  const passwordChangeForm = app.querySelector("#password-change-form");
  if (passwordChangeForm) passwordChangeForm.addEventListener("submit", (event) => {
    event.preventDefault();
    submitPasswordChange(passwordChangeForm);
  });
  const notificationSettingsForm = app.querySelector("#notification-settings-form");
  if (notificationSettingsForm) notificationSettingsForm.addEventListener("submit", (event) => {
    event.preventDefault();
    saveNotificationPreferences(notificationSettingsForm);
  });
  const residentNotificationSettingsForm = app.querySelector("#resident-notification-settings-form");
  if (residentNotificationSettingsForm) residentNotificationSettingsForm.addEventListener("submit", (event) => {
    event.preventDefault();
    saveResidentNotificationPreferences(residentNotificationSettingsForm);
  });
  const residentPropertySwitch = app.querySelector("#resident-property-switch");
  if (residentPropertySwitch) residentPropertySwitch.addEventListener("change", () => {
    loadPropertyDetail(residentPropertySwitch.value);
  });
  const estateSearch = app.querySelector("#estate-search");
  if (estateSearch) estateSearch.addEventListener("input", () => { state.estateSearch = estateSearch.value; render(); });
  const estateStatus = app.querySelector("#estate-status");
  if (estateStatus) estateStatus.addEventListener("change", () => { state.estateStatusFilter = estateStatus.value; render(); });
  const boundaryIssueSearch = app.querySelector("#boundary-issue-search");
  if (boundaryIssueSearch) boundaryIssueSearch.addEventListener("input", () => { state.boundaryIssueSearch = boundaryIssueSearch.value; render(); });
  const boundaryIssueEstate = app.querySelector("#boundary-issue-estate");
  if (boundaryIssueEstate) boundaryIssueEstate.addEventListener("change", () => { state.boundaryIssueEstate = boundaryIssueEstate.value; render(); });
  const boundaryIssueCategory = app.querySelector("#boundary-issue-category");
  if (boundaryIssueCategory) boundaryIssueCategory.addEventListener("change", () => { state.boundaryIssueCategory = boundaryIssueCategory.value; render(); });
  const boundaryIssueStatus = app.querySelector("#boundary-issue-status");
  if (boundaryIssueStatus) boundaryIssueStatus.addEventListener("change", () => { state.boundaryIssueStatus = boundaryIssueStatus.value; render(); });
  const estateMapFilter = app.querySelector("#estate-map-filter-form");
  if (estateMapFilter) estateMapFilter.addEventListener("submit", (event) => {
    event.preventDefault();
    const values = new FormData(estateMapFilter);
    state.estateMapSearch = String(values.get("search") || "").trim();
    state.estateMapAllocationStatus = String(values.get("allocation_status") || "");
    state.estateMapBoundaryStatus = String(values.get("boundary_status") || "");
    state.estateMapPropertyType = String(values.get("property_type") || "");
    state.selectedEstateMapParcelId = null;
    loadEstateMap();
  });
  const mapCanvas = app.querySelector("#estate-map-canvas");
  if (mapCanvas) {
    let drag = null;
    mapCanvas.addEventListener("pointerdown", (event) => {
      if (event.target.closest(".estate-map-parcel")) return;
      drag = { x: event.clientX, y: event.clientY, originX: state.estateMapViewport.x, originY: state.estateMapViewport.y };
      mapCanvas.setPointerCapture(event.pointerId);
    });
    mapCanvas.addEventListener("pointermove", (event) => {
      if (!drag) return;
      state.estateMapViewport.x = drag.originX + (event.clientX - drag.x) / 2;
      state.estateMapViewport.y = drag.originY + (event.clientY - drag.y) / 2;
      const layer = app.querySelector("#estate-map-layer");
      if (layer) layer.setAttribute("transform", `translate(${state.estateMapViewport.x} ${state.estateMapViewport.y}) scale(${state.estateMapViewport.scale})`);
    });
    mapCanvas.addEventListener("pointerup", () => { drag = null; });
    mapCanvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      state.estateMapViewport.scale = Math.max(0.65, Math.min(3, state.estateMapViewport.scale + (event.deltaY < 0 ? 0.12 : -0.12)));
      const layer = app.querySelector("#estate-map-layer");
      if (layer) layer.setAttribute("transform", `translate(${state.estateMapViewport.x} ${state.estateMapViewport.y}) scale(${state.estateMapViewport.scale})`);
    }, { passive: false });
  }
  const search = document.querySelector("#parcel-search");
  if (search) search.addEventListener("input", filterParcels);
  const filter = document.querySelector("#parcel-status");
  if (filter) filter.addEventListener("change", filterParcels);
  const companySwitch = app.querySelector("#company-switch");
  if (companySwitch) {
    companySwitch.addEventListener("change", async () => {
      try {
        state.propertyPassport = null;
        state.selectedPassportParcelId = null;
        state.propertyTab = "overview";
        state.adminPage = "overview";
        await loadAdminRecords(companySwitch.value);
        render();
      } catch (error) {
        state.toast = error.message;
        render();
      }
    });
  }
}

function handle(action, event) {
  const [kind, value] = action.split(":");
  if (action === "cancel-sign-out") {
    cancelSignOut();
    return;
  } else if (action === "confirm-sign-out") {
    confirmSignOut();
    return;
  } else if (action === "toggle-public-menu") {
    state.publicMenuOpen = !state.publicMenuOpen;
    render();
    return;
  } else if (action === "public") {
    navigateTo("public");
    return;
  } else if (action === "admin") {
    navigateTo("admin");
    return;
  } else if (action === "auth") {
    navigateTo("property");
    return;
  } else if (action === "workspace-auth") {
    if (state.user) {
      requestSignOut("manual");
    } else {
      state.authStatus = "unauthenticated";
      state.view = "auth";
      state.authMode = "signin";
      render();
    }
    return;
  } else if (action === "retry-workspace-load") {
    loadAdminRecords()
      .then(render)
      .catch(render);
    render();
    return;
  } else if (action === "invite-preview") {
    state.view = "invite";
  } else if (action === "user") {
    state.view = "user";
    state.userPage = "properties";
  } else if (action === "create-allocation") {
    state.adminPage = "allocations";
    state.modal = "allocation";
  } else if (action === "create-parcel") {
    state.adminPage = "parcels";
    state.modal = "parcel-creation";
  } else if (action === "enter-parcel-boundary") {
    state.modal = "parcel-boundary";
  } else if (action === "add-boundary-point") {
    const points = app.querySelector("#boundary-points");
    if (points) points.insertAdjacentHTML("beforeend", boundaryPointRow(points.querySelectorAll(".boundary-point-row").length + 1));
    return;
  } else if (action === "remove-boundary-point") {
    const rows = app.querySelectorAll(".boundary-point-row");
    if (rows.length > 3) event?.target?.closest(".boundary-point-row")?.remove();
    return;
  } else if (action === "submit-boundary-review") {
    submitBoundaryForReview();
    return;
  } else if (action === "approve-boundary") {
    reviewBoundary("verified");
    return;
  } else if (action === "reject-boundary") {
    reviewBoundary("rejected");
    return;
  } else if (action === "view-boundary-history") {
    loadBoundaryHistory();
    return;
  } else if (action.startsWith("compare-survey-plan:")) {
    runSurveyComparison(action.split(":")[1]);
    return;
  } else if (action.startsWith("record-survey-coordinates:")) {
    state.surveyCoordinatePlanId = action.split(":")[1];
    state.modal = "survey-coordinates";
  } else if (action.startsWith("manual-survey-review:")) {
    recordManualSurveyReview(action.split(":")[1]);
    return;
  } else if (action === "accept-survey-comparison") {
    reviewSurveyComparison("accepted");
    return;
  } else if (action === "refer-survey-comparison") {
    reviewSurveyComparison("requires_surveyor_review");
    return;
  } else if (action === "reject-survey-comparison") {
    reviewSurveyComparison("rejected");
    return;
  } else if (action.startsWith("upload-property-survey:")) {
    state.propertySurveyAllocationId = Number(action.split(":")[1]);
    state.modal = "property-survey-upload";
  } else if (action.startsWith("report-boundary-issue:")) {
    state.boundaryIssueAllocationId = Number(action.split(":")[1]);
    state.boundaryIssueGpsError = "";
    state.modal = "boundary-issue-report";
  } else if (action.startsWith("view-boundary-issue:")) {
    openBoundaryIssue(action.split(":")[1]);
    return;
  } else if (action.startsWith("review-boundary-issue:")) {
    reviewBoundaryIssue(action.split(":")[1]);
    return;
  } else if (action.startsWith("respond-boundary-issue:")) {
    const [, issueId, allocationId] = action.split(":");
    respondToBoundaryIssue(issueId, allocationId);
    return;
  } else if (action.startsWith("start-boundary-guidance:")) {
    state.boundaryGuidance = {
      allocationId: Number(action.split(":")[1]), active: false, audio: false, error: "", position: null, result: null,
    };
    state.modal = "boundary-guidance";
  } else if (action === "start-boundary-guidance") {
    beginBoundaryGuidance();
    return;
  } else if (action === "stop-boundary-guidance") {
    stopBoundaryGuidance();
    return;
  } else if (action === "toggle-boundary-audio") {
    state.boundaryGuidance = { ...state.boundaryGuidance, audio: !state.boundaryGuidance?.audio };
  } else if (action === "resident-map-zoom-in") {
    state.residentMapScale = Math.min(2.4, (state.residentMapScale || 1) + 0.2);
  } else if (action === "resident-map-zoom-out") {
    state.residentMapScale = Math.max(0.8, (state.residentMapScale || 1) - 0.2);
  } else if (action === "resident-map-zoom-reset") {
    state.residentMapScale = 1;
  } else if (action.startsWith("resend-allocation:")) {
    resendAllocationInvitation(action.split(":")[1]);
    return;
  } else if (action.startsWith("revoke-allocation:")) {
    revokeAllocation(action.split(":")[1]);
    return;
  } else if (action.startsWith("property-detail:")) {
    loadPropertyDetail(action.split(":")[1]);
    return;
  } else if (action.startsWith("view-property-passport:")) {
    state.modal = null;
    loadCompanyPropertyPassport(action.split(":")[1]);
    return;
  } else if (action === "accept-allocation") {
    completeAllocationInvitation().catch((error) => {
      state.toast = error.message;
      render();
    });
    return;
  } else if (action === "accept-company-admin-invitation") {
    acceptCompanyAdminInvitationForSignedInUser();
    return;
  } else if (action === "allocation-signout") {
    requestSignOut("allocation-invitation");
    return;
  } else if (action === "company-admin-signout") {
    requestSignOut("company-invitation");
    return;
  } else if (action === "register-company") {
    state.modal = "register-company";
  } else if (action === "create-estate") {
    state.editingEstate = null;
    state.modal = "estate-form";
  } else if (action === "clear-estate-image") {
    const imageInput = app.querySelector("#estate-image");
    if (imageInput) imageInput.value = "";
  } else if (action.startsWith("view-estate:")) {
    loadEstateDetail(action.split(":")[1]);
    return;
  } else if (action.startsWith("edit-estate:")) {
    const estateId = Number(action.split(":")[1]);
    state.editingEstate = data.estateDetail?.id === estateId
      ? data.estateDetail
      : data.estates.find((estate) => estate.id === estateId);
    state.modal = "estate-form";
  } else if (action.startsWith("estate-status:")) {
    const [, estateId, estateStatus] = action.split(":");
    if (estateStatus === "archived" && !window.confirm("Archive this estate? Its existing parcels, plans, and allocations will be retained.")) return;
    changeEstateStatus(estateId, estateStatus);
    return;
  } else if (action === "back-to-estates") {
    state.adminPage = "estates";
    data.estateDetail = null;
  } else if (action.startsWith("estate-tab:")) {
    state.estateDetailTab = action.split(":")[1];
    if (state.estateDetailTab === "map" && !state.estateMapData) {
      loadEstateMap();
      return;
    }
  } else if (action === "load-estate-map") {
    loadEstateMap();
    return;
  } else if (action === "load-more-estate-map") {
    loadEstateMap({ append: true });
    return;
  } else if (action === "estate-map-zoom-in") {
    state.estateMapViewport.scale = Math.min(3, state.estateMapViewport.scale + 0.2);
  } else if (action === "estate-map-zoom-out") {
    state.estateMapViewport.scale = Math.max(0.65, state.estateMapViewport.scale - 0.2);
  } else if (action === "estate-map-reset") {
    state.estateMapViewport = { scale: 1, x: 0, y: 0 };
  } else if (action.startsWith("select-estate-map-parcel:")) {
    state.selectedEstateMapParcelId = Number(action.split(":")[1]);
  } else if (kind === "invite-company-admin") {
    state.invitationCompanyId = Number(value);
    state.modal = "invite-company-admin";
  } else if (kind === "invitation-auth") {
    state.authMode = value;
    state.view = "auth";
  } else if (action === "open-company-workspace") {
    navigateTo("admin");
    return;
  } else if (action === "copy-company-admin-invitation") {
    const url = state.latestCompanyAdminInvitation?.url;
    if (!url) return;
    navigator.clipboard.writeText(url)
      .then(() => {
        state.toast = "Current invitation link copied.";
        render();
      })
      .catch(() => {
        state.toast = "Copy the invitation link from the confirmation field.";
        render();
      });
    return;
  } else if (action === "logout") {
    requestSignOut("manual");
    return;
  } else if (kind === "auth-mode") {
    state.authMode = value;
    state.passwordResetNotice = "";
  } else if (kind === "admin-page") {
    state.adminPage = value;
    state.view = "admin";
  } else if (kind === "settings-section") {
    state.settingsSection = value;
  } else if (kind === "user-page") {
    state.userPage = value;
    if (value !== "allocation") {
      state.propertyDetail = null;
      state.propertyPassport = null;
    }
    state.view = "user";
  } else if (kind === "property-tab") {
    state.propertyTab = value;
  } else if (kind === "parcel") {
    state.selectedParcel = data.parcels.find((parcel) => parcel.plot === value);
    state.modal = "parcel";
  } else if (kind === "select-parcel") {
    state.selectedParcel = data.parcels.find((parcel) => parcel.plot === value);
  } else if (action === "open-allocation") {
    state.modal = "allocation";
    state.allocationStep = 1;
  } else if (action === "close-modal") {
    state.modal = null;
  } else if (action === "allocation-next") {
    state.allocationStep = Math.min(4, state.allocationStep + 1);
  } else if (action === "allocation-back") {
    state.allocationStep = Math.max(1, state.allocationStep - 1);
  } else if (action === "allocation-confirm") {
    state.modal = null;
    state.toast = "Allocation creation requires backend authorization.";
  } else if (kind === "toast") {
    state.toast = value;
  }
  render();
  if (state.toast) {
    setTimeout(() => {
      state.toast = "";
      render();
    }, 2800);
  }
}

function filterParcels() {
  const query = document.querySelector("#parcel-search").value.toLowerCase();
  const status = document.querySelector("#parcel-status").value;
  document.querySelectorAll("[data-selectable]").forEach((row) => {
    const text = row.textContent.toLowerCase();
    const matches =
      text.includes(query) &&
      (status === "All" || text.includes(status.toLowerCase()));
    row.style.display = matches ? "" : "none";
  });
}

function handleCrossTabSessionEnd(message) {
  if (message?.type !== "signed-out" || state.authStatus !== "authenticated") return;
  invalidateFrontendSession({
    status: "session-expired",
    message: "Your TerraLedger session ended in another tab. Sign in again to continue.",
  });
}

authChannel?.addEventListener("message", (event) => handleCrossTabSessionEnd(event.data));
window.addEventListener("storage", (event) => {
  if (event.key !== "terraledger:auth-event" || !event.newValue) return;
  try {
    handleCrossTabSessionEnd(JSON.parse(event.newValue));
  } catch {
    // Ignore malformed, non-auth storage events.
  }
});

render();

window.addEventListener("scroll", () => {
  app.querySelector(".tl-nav")?.classList.toggle("scrolled", window.scrollY > 8);
}, { passive: true });

if (currentEndpoint === "property") {
  accountRequest("me", { timeoutMs: AUTH_INITIALIZATION_TIMEOUT_MS })
    .then(async ({ user }) => {
      acceptAuthenticatedUser(user);
      if (state.companyAdminInvitationToken) {
        await loadCompanyAdminInvitation();
        state.view = "invite";
        render();
        return;
      }
      if (state.allocationInvitationToken) {
        await loadAllocationInvitation();
        state.view = "invite";
        render();
        return;
      }
      await loadRecords();
      state.view = "user";
      render();
    })
    .catch((error) => {
      state.authStatus = error.status === 401 ? "unauthenticated" : "unavailable";
      if (state.companyAdminInvitationToken) {
        loadCompanyAdminInvitation().then(() => {
          if (!state.invitationError) {
            state.authMode = invitationAuthMode();
            state.view = "auth";
          } else {
            state.view = "invite";
          }
          render();
        });
      } else if (state.allocationInvitationToken) {
        loadAllocationInvitation().then(() => {
          if (!state.invitationError) {
            state.authMode = invitationAuthMode();
            state.view = "auth";
          } else {
            state.view = "invite";
          }
          render();
        });
      } else if (error.status !== 401) {
        state.toast = "Could not connect to the account backend.";
        render();
      }
    });
}

if (currentEndpoint === "admin") {
  const emailChangeToken = new URLSearchParams(window.location.search).get("email_change");
  if (emailChangeToken) {
    accountRequest("email-change/confirm", {
      method: "POST",
      payload: { token: emailChangeToken },
    })
      .then((result) => {
        window.history.replaceState({}, "", window.location.pathname);
        if (result.user) state.user = result.user;
        state.toast = result.detail;
        render();
      })
      .catch((error) => {
        window.history.replaceState({}, "", window.location.pathname);
        state.toast = error.message;
        render();
      });
  }
  accountRequest("me", { timeoutMs: AUTH_INITIALIZATION_TIMEOUT_MS })
    .then(({ user }) => {
      acceptAuthenticatedUser(user);
      return openAdminWorkspace(user);
    })
    .catch((error) => {
      state.authStatus = error.status === 401 ? "unauthenticated" : "unavailable";
      if (error.status !== 401) {
        state.toast = `Could not check your workspace session: ${error.message}`;
      }
      render();
    });
}
