import json
import hashlib
import secrets
import smtplib
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import (
    authenticate,
    get_user_model,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .models import AuthRateLimit, EmailChangeRequest, VerifiedEmail
from .models import ResidentNotificationPreference

User = get_user_model()


def _rate_limit_key(action, scope, value):
	"""Avoid putting email addresses or IP addresses directly in storage keys."""
	digest = hashlib.sha256(f'{scope}:{value}'.encode('utf-8')).hexdigest()
	return f'{action}:{scope}:{digest}'


def _client_address(request):
	# Do not trust X-Forwarded-For here: it is client-controlled unless every
	# upstream proxy is explicitly trusted and configured by the host.
	return request.META.get('REMOTE_ADDR', '')


def _increment_rate_limit(key, window_seconds):
	"""Increment a shared counter and return its current count.

	The counter lives in PostgreSQL rather than Django's per-worker local cache,
	so the limit is enforced consistently by both Render web workers.
	"""
	now = timezone.now()
	with transaction.atomic():
		record, _created = AuthRateLimit.objects.select_for_update().get_or_create(
			key=key,
			defaults={"attempts": 0, "expires_at": now + timedelta(seconds=window_seconds)},
		)
		if record.expires_at <= now:
			record.attempts = 0
			record.expires_at = now + timedelta(seconds=window_seconds)
			record.locked_until = None
		record.attempts += 1
		record.save(update_fields=("attempts", "expires_at", "locked_until", "updated_at"))
		return record.attempts


def _request_rate_limited(request, action, subject, *, subject_limit, ip_limit, window_seconds):
	"""Limit an action by its subject and source address for a fixed window."""
	keys = (
		(_rate_limit_key(action, 'subject', subject), subject_limit),
		(_rate_limit_key(action, 'ip', _client_address(request)), ip_limit),
	)
	attempts = [_increment_rate_limit(key, window_seconds) for key, _limit in keys]
	return any(attempts[index] > limit for index, (_key, limit) in enumerate(keys))


def _rate_limit_response(detail, retry_after):
	response = JsonResponse({'detail': detail}, status=429)
	response['Retry-After'] = str(retry_after)
	return response


def _login_limit_keys(request, email):
	remote_address = _client_address(request)
	return (
		(_rate_limit_key('login', 'email', email), settings.LOGIN_ATTEMPT_LIMIT),
		(_rate_limit_key('login', 'ip', remote_address), settings.LOGIN_IP_ATTEMPT_LIMIT),
	)


def _is_login_rate_limited(keys):
	return AuthRateLimit.objects.filter(
		key__in=[key for key, _limit in keys], locked_until__gt=timezone.now()
	).exists()


def _record_failed_login(keys):
	"""Record a failure and lock only after the configured threshold is reached."""
	locked = False
	for key, limit in keys:
		attempts = _increment_rate_limit(key, settings.LOGIN_ATTEMPT_WINDOW_SECONDS)
		if attempts >= limit:
			AuthRateLimit.objects.filter(key=key).update(
				locked_until=timezone.now() + timedelta(seconds=settings.LOGIN_LOCKOUT_SECONDS)
			)
			locked = True
	return locked


def _clear_email_login_failures(email):
	AuthRateLimit.objects.filter(key=_rate_limit_key('login', 'email', email)).delete()


def _read_payload(request):
	try:
		payload = json.loads(request.body)
	except (UnicodeDecodeError, json.JSONDecodeError):
		return None
	return payload if isinstance(payload, dict) else None


def _user_data(user):
	# Import here to keep the account app independent during Django startup.
	from apps.companies.models import CompanyMembership
	from apps.platform_admin.permissions import is_platform_admin

	company_memberships = CompanyMembership.objects.filter(
		user=user,
		role=CompanyMembership.Role.COMPANY_ADMIN,
		is_active=True,
		company__status="active",
	).select_related("company") if user.is_authenticated else []
	return {
		'id': user.pk,
		'email': user.email,
		'full_name': user.get_full_name() or user.username,
		'is_staff': user.is_staff,
		'is_platform_admin': is_platform_admin(user),
		'company_admin_companies': [
			{'id': membership.company_id, 'name': membership.company.name}
			for membership in company_memberships
		],
	}


@require_GET
@ensure_csrf_cookie
def csrf_token(request):
	return JsonResponse({'detail': 'CSRF cookie set.'})


@require_POST
def register(request):
	payload = _read_payload(request)
	if payload is None:
		return JsonResponse({'detail': 'Send a valid JSON request.'}, status=400)

	full_name = str(payload.get('full_name', '')).strip()
	email = str(payload.get('email', '')).strip().lower()
	password = payload.get('password', '')
	if _request_rate_limited(
		request, 'register', email or 'invalid',
		subject_limit=settings.REGISTRATION_ATTEMPT_LIMIT,
		ip_limit=settings.REGISTRATION_IP_ATTEMPT_LIMIT,
		window_seconds=settings.REGISTRATION_ATTEMPT_WINDOW_SECONDS,
	):
		return _rate_limit_response(
			'Too many account-creation attempts. Please try again later.',
			settings.REGISTRATION_ATTEMPT_WINDOW_SECONDS,
		)
	if not full_name or not email or not isinstance(password, str):
		return JsonResponse(
			{'detail': 'Full name, email address, and password are required.'},
			status=400,
		)
	if len(email) > 150:
		return JsonResponse({'detail': 'Enter a valid email address.'}, status=400)
	try:
		validate_email(email)
	except ValidationError:
		return JsonResponse({'detail': 'Enter a valid email address.'}, status=400)
	if len(full_name) > 200:
		return JsonResponse({'detail': 'Enter a name between 1 and 200 characters.'}, status=400)
	name_parts = full_name.split(maxsplit=1)
	if any(len(part) > 150 for part in name_parts):
		return JsonResponse({'detail': 'Each part of your name must be 150 characters or fewer.'}, status=400)

	candidate = User(username=email, email=email)
	try:
		validate_password(password, user=candidate)
	except ValidationError as error:
		return JsonResponse({'detail': ' '.join(error.messages)}, status=400)

	try:
		with transaction.atomic():
			if User.objects.filter(email__iexact=email).exists():
				return JsonResponse(
					{'detail': 'An account with this email address already exists.'},
					status=400,
				)
			user = User.objects.create_user(
				username=email,
				email=email,
				password=password,
				first_name=name_parts[0],
				last_name=name_parts[1] if len(name_parts) > 1 else '',
			)
	except IntegrityError:
		return JsonResponse(
			{'detail': 'An account with this email address already exists.'},
			status=400,
		)
	login(request, user)
	return JsonResponse({'user': _user_data(user)}, status=201)


@require_POST
def sign_in(request):
	payload = _read_payload(request)
	if payload is None:
		return JsonResponse({'detail': 'Send a valid JSON request.'}, status=400)

	email = str(payload.get('email', '')).strip().lower()
	password = payload.get('password', '')
	if not email or not isinstance(password, str):
		return JsonResponse(
			{'detail': 'Email address and password are required.'}, status=400
		)

	limit_keys = _login_limit_keys(request, email)
	if _is_login_rate_limited(limit_keys):
		response = JsonResponse(
			{'detail': 'Too many sign-in attempts. Please try again later.'},
			status=429,
		)
		response['Retry-After'] = str(settings.LOGIN_LOCKOUT_SECONDS)
		return response

	user_record = User.objects.filter(email__iexact=email).first()
	user = authenticate(
		request,
		username=user_record.username if user_record else email,
		password=password,
	)
	if user is None:
		if _record_failed_login(limit_keys):
			response = JsonResponse(
				{'detail': 'Too many sign-in attempts. Please try again later.'},
				status=429,
			)
			response['Retry-After'] = str(settings.LOGIN_LOCKOUT_SECONDS)
			return response
		return JsonResponse({'detail': 'Email or password is incorrect.'}, status=401)

	_clear_email_login_failures(email)
	login(request, user)
	return JsonResponse({'user': _user_data(user)})


@require_GET
def current_user(request):
	if not request.user.is_authenticated:
		return JsonResponse({'detail': 'Sign in is required.'}, status=401)
	return JsonResponse({'user': _user_data(request.user)})


@require_POST
def sign_out(request):
	# Django flushes the server-side session store here, invalidating the
	# session id for every tab. Explicit cookie deletion keeps the browser's
	# cookie attributes aligned with the settings used when it was created.
	logout(request)
	response = JsonResponse({'detail': 'Signed out.'})
	response.set_cookie(
		settings.SESSION_COOKIE_NAME,
		'',
		max_age=0,
		expires='Thu, 01 Jan 1970 00:00:00 GMT',
		path=settings.SESSION_COOKIE_PATH,
		domain=settings.SESSION_COOKIE_DOMAIN,
		secure=settings.SESSION_COOKIE_SECURE,
		httponly=settings.SESSION_COOKIE_HTTPONLY,
		samesite=settings.SESSION_COOKIE_SAMESITE,
	)
	response.set_cookie(
		settings.CSRF_COOKIE_NAME,
		'',
		max_age=0,
		expires='Thu, 01 Jan 1970 00:00:00 GMT',
		path=settings.CSRF_COOKIE_PATH,
		domain=settings.CSRF_COOKIE_DOMAIN,
		secure=settings.CSRF_COOKIE_SECURE,
		httponly=settings.CSRF_COOKIE_HTTPONLY,
		samesite=settings.CSRF_COOKIE_SAMESITE,
	)
	response['Clear-Site-Data'] = '"cache"'
	return response


@require_POST
def password_reset(request):
	payload = _read_payload(request)
	if payload is None:
		return JsonResponse({'detail': 'Send a valid JSON request.'}, status=400)

	email = str(payload.get('email', '')).strip().lower()
	if not email:
		return JsonResponse({'detail': 'Enter a valid email address.'}, status=400)
	try:
		validate_email(email)
	except ValidationError:
		return JsonResponse({'detail': 'Enter a valid email address.'}, status=400)
	if _request_rate_limited(
		request, 'password-reset', email,
		subject_limit=settings.PASSWORD_RESET_ATTEMPT_LIMIT,
		ip_limit=settings.PASSWORD_RESET_IP_ATTEMPT_LIMIT,
		window_seconds=settings.PASSWORD_RESET_ATTEMPT_WINDOW_SECONDS,
	):
		return _rate_limit_response(
			'Too many password-reset requests. Please try again later.',
			settings.PASSWORD_RESET_ATTEMPT_WINDOW_SECONDS,
		)

	form = PasswordResetForm({'email': email})
	if form.is_valid():
		try:
			form.save(
				request=request,
				use_https=request.is_secure(),
				email_template_name='accounts/password_reset_email.txt',
				subject_template_name='accounts/password_reset_subject.txt',
			)
		except (OSError, smtplib.SMTPException, RuntimeError):
			# Return the same response for a delivery failure as for a nonexistent
			# account so this endpoint cannot be used for account enumeration.
			pass
	return JsonResponse(
		{
			'detail': (
				'If an account exists for that email address, a password reset link has been sent.'
			)
		}
	)


@require_http_methods(['PATCH'])
@login_required
def update_profile(request):
	payload = _read_payload(request)
	if payload is None:
		return JsonResponse({'detail': 'Send a valid JSON request.'}, status=400)
	if set(payload) != {'full_name'}:
		return JsonResponse({'detail': 'Only the account name can be changed here.'}, status=400)
	if not isinstance(payload.get('full_name'), str):
		return JsonResponse({'detail': 'Full name must be text.'}, status=400)
	full_name = payload['full_name'].strip()
	if not full_name or len(full_name) > 200:
		return JsonResponse({'detail': 'Enter a name between 1 and 200 characters.'}, status=400)
	name_parts = full_name.split(maxsplit=1)
	request.user.first_name = name_parts[0]
	request.user.last_name = name_parts[1] if len(name_parts) > 1 else ''
	request.user.save(update_fields=('first_name', 'last_name'))
	return JsonResponse({'user': _user_data(request.user)})


@require_http_methods(['GET', 'PATCH'])
@login_required
def resident_notification_preferences(request):
	preference, _created = ResidentNotificationPreference.objects.get_or_create(user=request.user)
	fields = (
		'email_enabled',
		'allocation_updates',
		'document_updates',
		'property_updates',
		'estate_announcements',
	)
	if request.method == 'PATCH':
		payload = _read_payload(request)
		if payload is None:
			return JsonResponse({'detail': 'Send a valid JSON request.'}, status=400)
		if not payload or set(payload) - set(fields):
			return JsonResponse({'detail': 'Provide one or more supported notification preferences.'}, status=400)
		if any(not isinstance(value, bool) for value in payload.values()):
			return JsonResponse({'detail': 'Notification preferences must be true or false.'}, status=400)
		for field, value in payload.items():
			setattr(preference, field, value)
		preference.save(update_fields=(*payload.keys(), 'updated_at'))
	return JsonResponse({
		'preferences': {field: getattr(preference, field) for field in fields},
	})


@require_POST
@login_required
def request_email_change(request):
	payload = _read_payload(request)
	if payload is None:
		return JsonResponse({'detail': 'Send a valid JSON request.'}, status=400)
	if set(payload) != {'email'} or not isinstance(payload.get('email'), str):
		return JsonResponse({'detail': 'Provide only the new email address.'}, status=400)
	email = payload['email'].strip().lower()
	try:
		validate_email(email)
	except ValidationError:
		return JsonResponse({'detail': 'Enter a valid email address.'}, status=400)
	if len(email) > 254:
		return JsonResponse({'detail': 'Email address must be 254 characters or fewer.'}, status=400)
	if email.casefold() == request.user.email.casefold():
		return JsonResponse({'detail': 'This is already your account email address.'}, status=400)
	if User.objects.filter(email__iexact=email).exists():
		return JsonResponse({'detail': 'An account with this email address already exists.'}, status=400)
	if VerifiedEmail.objects.filter(email__iexact=email).exclude(user=request.user).exists():
		return JsonResponse({'detail': 'This email address is verified on another account.'}, status=400)
	if _request_rate_limited(
		request, 'email-change', str(request.user.pk),
		subject_limit=settings.EMAIL_CHANGE_ATTEMPT_LIMIT,
		ip_limit=settings.EMAIL_CHANGE_IP_ATTEMPT_LIMIT,
		window_seconds=settings.EMAIL_CHANGE_ATTEMPT_WINDOW_SECONDS,
	):
		return _rate_limit_response(
			'Too many email-change requests. Please try again later.',
			settings.EMAIL_CHANGE_ATTEMPT_WINDOW_SECONDS,
		)

	raw_token = secrets.token_urlsafe(32)
	with transaction.atomic():
		EmailChangeRequest.objects.filter(user=request.user, used_at__isnull=True).update(
			used_at=timezone.now()
		)
		change = EmailChangeRequest.objects.create(
			user=request.user,
			email=email,
			token_hash=hashlib.sha256(raw_token.encode('utf-8')).hexdigest(),
			expires_at=timezone.now() + timedelta(hours=24),
		)
	verification_url = (
		f'{settings.FRONTEND_URL}/workspace/?email_change={raw_token}'
	)
	try:
		sent = send_mail(
			'Verify your TerraLedger account email',
			(
				'Confirm your new TerraLedger account email within 24 hours by opening '
				f'this link: {verification_url}\n\n'
				'If you did not request this change, you can ignore this message.'
			),
			settings.DEFAULT_FROM_EMAIL,
			[email],
			fail_silently=False,
		)
	except (OSError, smtplib.SMTPException, RuntimeError):
		change.delete()
		return JsonResponse(
			{'detail': 'The verification email could not be sent. Your account email was not changed.'},
			status=503,
		)
	if sent != 1:
		change.delete()
		return JsonResponse(
			{'detail': 'The email provider did not accept the verification message.'},
			status=503,
		)
	return JsonResponse(
		{'detail': f'A verification link was sent to {email}. It expires in 24 hours.'},
		status=202,
	)


@require_POST
def confirm_email_change(request):
	payload = _read_payload(request)
	token = str((payload or {}).get('token', ''))
	if not token or len(token) > 200:
		return JsonResponse({'detail': 'A valid email verification token is required.'}, status=400)
	token_hash = hashlib.sha256(token.encode('utf-8')).hexdigest()
	with transaction.atomic():
		change = (
			EmailChangeRequest.objects.select_for_update()
			.select_related('user')
			.filter(token_hash=token_hash, used_at__isnull=True)
			.first()
		)
		if not change:
			return JsonResponse({'detail': 'This email verification link is invalid or already used.'}, status=400)
		if change.expires_at <= timezone.now():
			change.used_at = timezone.now()
			change.save(update_fields=('used_at',))
			return JsonResponse({'detail': 'This email verification link has expired.'}, status=400)
		if User.objects.filter(email__iexact=change.email).exclude(pk=change.user_id).exists():
			return JsonResponse({'detail': 'This email address is now associated with another account.'}, status=409)
		if VerifiedEmail.objects.filter(email__iexact=change.email).exclude(user_id=change.user_id).exists():
			return JsonResponse({'detail': 'This email address is verified on another account.'}, status=409)
		change.user.email = change.email
		change.user.save(update_fields=('email',))
		if not VerifiedEmail.objects.filter(email__iexact=change.email).exists():
			VerifiedEmail.objects.create(user=change.user, email=change.email)
		change.used_at = timezone.now()
		change.save(update_fields=('used_at',))
		EmailChangeRequest.objects.filter(
			user=change.user, used_at__isnull=True
		).exclude(pk=change.pk).update(used_at=timezone.now())
	return JsonResponse({
		'detail': 'Your TerraLedger account email has been verified and updated.',
		'user': _user_data(change.user),
	})


@require_POST
@login_required
def change_password(request):
	payload = _read_payload(request)
	if payload is None:
		return JsonResponse({'detail': 'Send a valid JSON request.'}, status=400)
	current_password = payload.get('current_password')
	new_password = payload.get('new_password')
	if not isinstance(current_password, str) or not isinstance(new_password, str):
		return JsonResponse({'detail': 'Current and new passwords are required.'}, status=400)
	if not request.user.check_password(current_password):
		return JsonResponse({'detail': 'Current password is incorrect.'}, status=400)
	try:
		validate_password(new_password, user=request.user)
	except ValidationError as error:
		return JsonResponse({'detail': ' '.join(error.messages)}, status=400)
	request.user.set_password(new_password)
	request.user.save(update_fields=('password',))
	update_session_auth_hash(request, request.user)
	return JsonResponse({'detail': 'Your password has been updated.'})
