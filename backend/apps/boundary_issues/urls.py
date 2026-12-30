from django.urls import path

from . import views


urlpatterns = [
    path("my-property/<int:allocation_id>/boundary-issues/", views.recipient_boundary_issues, name="recipient-boundary-issues"),
    path("my-property/<int:allocation_id>/boundary-issues/<int:issue_id>/respond/", views.recipient_boundary_issue_respond, name="recipient-boundary-issue-respond"),
    path("my-property/<int:allocation_id>/boundary-issues/<int:issue_id>/<str:evidence_type>/", views.recipient_boundary_issue_evidence, name="recipient-boundary-issue-evidence"),
    path("companies/<int:company_id>/boundary-issues/", views.company_boundary_issues, name="company-boundary-issues"),
    path("companies/<int:company_id>/boundary-issues/<int:issue_id>/", views.company_boundary_issue_detail, name="company-boundary-issue-detail"),
    path("companies/<int:company_id>/boundary-issues/<int:issue_id>/review/", views.company_boundary_issue_review, name="company-boundary-issue-review"),
    path("companies/<int:company_id>/boundary-issues/<int:issue_id>/<str:evidence_type>/", views.company_boundary_issue_evidence, name="company-boundary-issue-evidence"),
]
