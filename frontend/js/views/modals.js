import { data, state } from "../data.js?v=20261214-auth-flow-diagnostics";
import { button, uiIcon } from "../components.js?v=20261026";

const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[character]);

export function allocationModal() {
  const parcels = data.parcels.filter((parcel) =>
    parcel.status === "available" && parcel.extraction_status === "approved",
  );
  const options = parcels.map((parcel) => `<option value="${parcel.id}">${escapeHtml(parcel.estate.name)} · ${escapeHtml(parcel.name || `Plot ${parcel.plot_number}`)}${parcel.property_type ? ` · ${escapeHtml(parcel.property_type)}` : ""}${parcel.area_sqm ? ` · ${escapeHtml(parcel.area_sqm)} m²` : ""}</option>`).join("");
  const emptyState = !parcels.length
    ? `<div class="invitation-note">${uiIcon("parcel")} No available parcel yet.</div>`
    : `<div class="field"><label for="allocation-parcel">Available parcel</label><select id="allocation-parcel" name="parcel_id" required><option value="">Select a parcel</option>${options}</select></div><div class="field"><label for="allocation-name">Recipient full name</label><input id="allocation-name" name="full_name" autocomplete="name" required maxlength="200" /></div><div class="field"><label for="allocation-email">Recipient email</label><input id="allocation-email" name="email" type="email" autocomplete="email" required maxlength="150" /></div><div class="field"><label for="allocation-reference">Allocation reference <span class="muted">(optional)</span></label><input id="allocation-reference" name="reference" maxlength="50" placeholder="Generated if left blank" /></div><p class="muted">The recipient must sign up or sign in with this email address. A failed email does not undo the allocation; you can resend the invitation from the allocation list.</p><p class="form-error" hidden></p><div class="form-actions"><button class="button secondary" type="button" data-action="close-modal">Cancel</button><button class="button primary" type="submit">Create allocation</button></div>`;
  return `<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="allocation-title"><header class="modal-header"><div><p class="eyebrow">Allocation workflow</p><h2 id="allocation-title">Allocate an approved parcel</h2></div><button class="close" aria-label="Close" data-action="close-modal">×</button></header><form id="allocation-form" class="modal-form">${emptyState}</form></section></div>`;
}

export function parcelCreationModal() {
  const estates = data.estates.filter((estate) => estate.status === "active");
  const estateOptions = estates.map((estate) => `<option value="${estate.id}">${escapeHtml(estate.name)}</option>`).join("");
  const form = estates.length
    ? `<form id="parcel-creation-form" class="workflow-form"><label>Estate<select name="estate_id" required><option value="">Select an estate</option>${estateOptions}</select></label><div class="form-grid"><label>Parcel name<input name="name" required maxlength="200" placeholder="Sunrise Corner Plot" /></label><label>Plot reference<input name="plot_number" required maxlength="60" placeholder="A-12" /></label><label>Plot type<select name="property_type" required><option value="">Select type</option><option>Residential</option><option>Commercial</option><option>Corner Piece</option><option>Mixed Use</option><option>Other</option></select></label><label>Block <span class="field-optional">Optional</span><input name="block" maxlength="60" placeholder="Block A" /></label><label>Plot size (m²) <span class="field-optional">Optional</span><input name="area_sqm" type="number" min="0" step="0.01" placeholder="450" /></label></div><label>Plot details<textarea name="plot_details" required rows="4" maxlength="4000" placeholder="Describe the plot, access road, dimensions, or any useful property details."></textarea></label><label>Special requests <span class="field-optional">Optional</span><textarea name="special_requests" rows="3" maxlength="2000" placeholder="Add any special condition or request for this parcel."></textarea></label><div class="invitation-note">${uiIcon("shield")} Residents cannot edit official boundaries. Company administrators must manually record and verify coordinates before map or GPS guidance is available.</div><p class="form-error" hidden role="alert"></p><div class="form-actions">${button("Cancel", "close-modal", "secondary")}<button class="button primary" type="submit">Create available parcel</button></div></form>`
    : `<div class="workflow-form"><div class="invitation-note">${uiIcon("estate")} Create an active estate before adding a parcel.</div><div class="form-actions">${button("Close", "close-modal", "secondary")}</div></div>`;
  return `<div class="modal-backdrop"><section class="modal workflow-modal" role="dialog" aria-modal="true" aria-labelledby="parcel-creation-title"><header class="modal-header"><div><p class="eyebrow">Manual parcel setup</p><h2 id="parcel-creation-title">Create parcel</h2><p>Create an available plot for later allocation. No master layout or boundary coordinates are required here.</p></div><button class="close" aria-label="Close" data-action="close-modal">×</button></header>${form}</section></div>`;
}

export function propertySurveyPlanUploadModal() {
  const allocation = state.propertyAllocations.find(
    (item) => item.id === Number(state.propertySurveyAllocationId),
  );
  if (!allocation) return "";
  const parcel = allocation.parcel;
  return `<div class="modal-backdrop"><section class="modal workflow-modal" role="dialog" aria-modal="true" aria-labelledby="property-survey-upload-title"><header class="modal-header"><div><p class="eyebrow">Your property document</p><h2 id="property-survey-upload-title">Upload survey plan</h2><p>Your PDF is stored privately for this allocation. It does not update the official plot boundary.</p></div><button class="close" aria-label="Close" data-action="close-modal">×</button></header><form id="property-survey-plan-upload-form" class="workflow-form"><div class="invitation-note">${uiIcon("estate")} ${escapeHtml(parcel.estate.name)} · Plot ${escapeHtml(parcel.plot_number)}${parcel.block ? ` · Block ${escapeHtml(parcel.block)}` : ""}</div><div class="form-grid"><label>Survey plan number<input name="survey_plan_number" required maxlength="100" /></label><label>Surveyor's full name<input name="surveyor_full_name" required maxlength="200" /></label><label>Surveyor registration number <span class="field-optional">Optional</span><input name="surveyor_registration_number" maxlength="100" /></label><label>Survey date<input name="survey_date" type="date" required /></label><label>Stated land area<input name="stated_area" type="number" min="0.0001" step="0.0001" required /></label><label>Measurement unit<select name="area_unit" required><option value="sqm">Square metres (m²)</option><option value="ha">Hectares (ha)</option><option value="acres">Acres</option><option value="sqft">Square feet (ft²)</option></select></label><label>State <span class="field-optional">Optional</span><input name="state" maxlength="100" /></label><label>LGA <span class="field-optional">Optional</span><input name="local_government_area" maxlength="100" /></label></div><label>Location description <span class="field-optional">Optional</span><textarea name="location_description" rows="2" maxlength="2000"></textarea></label><div class="form-grid"><label>Coordinate reference system <span class="field-optional">Optional</span><input name="coordinate_reference_system" maxlength="150" /></label><label>Datum <span class="field-optional">Optional</span><input name="datum" maxlength="100" placeholder="WGS 84" /></label></div><label>Additional notes <span class="field-optional">Optional</span><textarea name="notes" rows="2" maxlength="4000"></textarea></label><p class="muted">Boundary coordinates are not extracted automatically from this PDF. Company staff must manually record and verify a parcel boundary before maps or GPS guidance are enabled.</p><label>Survey plan document (PDF)<input name="document" type="file" accept=".pdf,application/pdf" required /></label><progress class="survey-upload-progress" max="100" value="0" hidden></progress><p class="survey-upload-progress-label muted" hidden></p><p class="form-error" hidden role="alert"></p><div class="form-actions">${button("Cancel", "close-modal", "secondary")}<button class="button primary" type="submit">Save survey plan</button></div></form></section></div>`;
}

export function boundaryGuidanceModal() {
  const guidance = state.boundaryGuidance || {};
  const allocation = state.propertyAllocations.find((item) => item.id === Number(guidance.allocationId));
  if (!allocation) return "";
  const position = guidance.position;
  const result = guidance.result;
  const status = guidance.error
    ? escapeHtml(guidance.error)
    : result
      ? `${result.inside ? (result.near ? "You are within and near the recorded boundary." : "You are within the recorded boundary.") : (result.near ? `You are just outside and near the recorded boundary (${result.direction}).` : `You are approximately ${result.distanceText} outside the recorded ${result.direction} boundary.`)} Distance to nearest boundary: about ${result.distanceText}.`
      : "Location is not active yet.";
  const resultHeading = result?.inside
    ? result.near ? "Inside, near the boundary" : "Inside recorded boundary"
    : result ? result.near ? "Just outside, near the boundary" : "Outside recorded boundary"
      : "Guidance not started";
  const positionInfo = position
    ? `<p>Current position: ${Number(position.latitude).toFixed(6)}, ${Number(position.longitude).toFixed(6)} · GPS accuracy: about ${Math.max(1, Math.round(position.accuracy))} m</p>`
    : "";
  return `<div class="modal-backdrop"><section class="modal workflow-modal" role="dialog" aria-modal="true" aria-labelledby="boundary-guidance-title"><header class="modal-header"><div><p class="eyebrow">Optional live location</p><h2 id="boundary-guidance-title">Boundary guidance</h2><p>Your location stays in this browser session and is not saved to the property record.</p></div><button class="close" aria-label="Close" data-action="stop-boundary-guidance">×</button></header><div class="workflow-form"><div class="invitation-note">${uiIcon("shield")} ${escapeHtml(allocation.parcel.estate.name)} · Plot ${escapeHtml(allocation.parcel.plot_number)}</div><div class="guidance-status" aria-live="polite"><strong>${resultHeading}</strong><p>${status}</p>${positionInfo}</div><p class="muted">Phone GPS is approximate and is not a substitute for a surveyor or RTK GNSS equipment.</p><div class="form-actions">${guidance.active ? button("Stop guidance", "stop-boundary-guidance", "secondary") : button("Start live guidance", "start-boundary-guidance", "primary")}${button(guidance.audio ? "Voice on" : "Voice off", "toggle-boundary-audio", "secondary")}</div></div></section></div>`;
}

export function parcelModal() {
  return `<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true"><header class="modal-header"><div><p class="eyebrow">Parcel detail</p><h2>Parcel record</h2></div><button class="close" aria-label="Close" data-action="close-modal">×</button></header><p>Parcel details are available from verified backend records.</p><div class="form-actions">${button("Close", "close-modal", "secondary")}</div></section></div>`;
}
