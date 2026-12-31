export const data = {
  estates: [],
  parcels: [],
  allocations: [],
  companies: [],
  auditEvents: [],
  platformSummary: null,
  companySummary: null,
  estateOverview: null,
  estateDetail: null,
  settings: {},
  companySettings: null,
  notificationPreferences: {},
  boundaryIssues: [],
};

export const currentEndpoint = window.location.pathname.includes("/workspace/")
  ? "admin"
  : window.location.pathname.includes("/property/")
    ? "property"
    : "public";

const requestedAuthMode = new URLSearchParams(window.location.search).get("auth");

export const state = {
  authStatus:
    currentEndpoint === "public" || currentEndpoint === "property"
      ? "unauthenticated"
      : "initializing",
  view:
    currentEndpoint === "admin"
      ? "auth"
      : currentEndpoint === "property"
      ? (new URLSearchParams(window.location.search).has("company_admin_invitation")
        || new URLSearchParams(window.location.search).has("allocation_invitation")) ? "invite" : "auth"
      : "public",
  adminPage: "overview",
  settingsSection: "company-information",
  adminRole: null,
  activeCompanyId: null,
  userPage: "properties",
  user: null,
  propertyAllocations: [],
  propertyDetail: null,
  propertyPassport: null,
  recipientBoundaryIssues: [],
  selectedPassportParcelId: null,
  selectedAllocationId: null,
  residentNotificationPreferences: {},
  residentMapScale: 1,
  propertyTab: "overview",
  authMode: ["signin", "signup", "forgot"].includes(requestedAuthMode)
    ? requestedAuthMode
    : "signin",
  publicMenuOpen: false,
  passwordResetNotice: "",
  modal: null,
  signOutIntent: "manual",
  signOutInProgress: false,
  signOutError: "",
  invitationCompanyId: null,
  latestCompanyAdminInvitation: null,
  companyAdminInvitationToken: new URLSearchParams(window.location.search).get("company_admin_invitation"),
  allocationInvitationToken: new URLSearchParams(window.location.search).get("allocation_invitation"),
  allocationInvitation: null,
  companyAdminInvitation: null,
  invitationLoading: new URLSearchParams(window.location.search).has("company_admin_invitation")
    || new URLSearchParams(window.location.search).has("allocation_invitation"),
  invitationError: "",
  invitationActionError: "",
  invitationActionLoading: false,
  invitationAccepted: false,
  allocationStep: 1,
  selectedParcel: null,
  selectedEstateId: null,
  editingEstate: null,
  estateSearch: "",
  estateStatusFilter: "all",
  estateDetailTab: "overview",
  estateMapData: null,
  estateMapSearch: "",
  estateMapAllocationStatus: "",
  estateMapBoundaryStatus: "",
  estateMapPropertyType: "",
  estateMapViewport: { scale: 1, x: 0, y: 0 },
  selectedEstateMapParcelId: null,
  surveyComparison: null,
  surveyCoordinatePlanId: null,
  propertySurveyAllocationId: null,
  propertyBoundaryAllocationId: null,
  boundaryGuidance: null,
  propertyAllocation: null,
  recordsLoading: false,
  adminAuthorized: false,
  workspaceLoadError: "",
  toast: "",
};
