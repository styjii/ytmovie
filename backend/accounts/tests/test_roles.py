"""Access matrix of the three roles, and user management."""

import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import URLPattern, get_resolver

from accounts.roles import ADMIN, COOKIE_MANAGER, USER, roles_of, set_roles

UUID = "00000000-0000-0000-0000-000000000000"


def account(name, *roles):
    user = get_user_model().objects.create_user(name, f"{name}@example.org", "pw")
    set_roles(user, roles)
    return user


def api_routes():
    """Every API route of the project, so that a new one is covered automatically."""

    def walk(patterns, prefix=""):
        for pattern in patterns:
            route = prefix + str(pattern.pattern)
            if isinstance(pattern, URLPattern):
                yield pattern, "/" + route
            else:
                yield from walk(pattern.url_patterns, route)

    for pattern, path in walk(get_resolver().url_patterns):
        if path.startswith("/api/") and not path.startswith("/api/auth/") and "agent-import" not in path:
            path = path.replace("<int:user_id>", "999999").replace("<int:index>", "0")
            for name in ("job_id", "item_id", "token_id"):
                path = path.replace(f"<uuid:{name}>", UUID)
            view = pattern.callback.view_class
            yield path, [m for m in view.http_method_names if hasattr(view, m)]


class RoleAccessTests(TestCase):
    def test_every_route_follows_the_permission_matrix(self):
        allowed = {None: None, USER: "download", COOKIE_MANAGER: "cookies", ADMIN: "users"}
        for index, (role, granted) in enumerate(allowed.items()):
            self.client.force_login(account(f"u{index}", *([role] if role else [])))
            for path, methods in api_routes():
                area = "users" if "/users/" in path else "cookies" if "/cookies/" in path else "download"
                for method in methods:
                    with self.subTest(role=role, method=method, path=path):
                        status = getattr(self.client, method)(path, content_type="application/json").status_code
                        if area == granted:
                            self.assertNotIn(status, (401, 403))
                        else:
                            self.assertEqual(status, 403)

    def test_anonymous_is_refused_everywhere(self):
        for path, methods in api_routes():
            self.assertEqual(getattr(self.client, methods[0])(path).status_code, 401, path)

    def test_session_exposes_roles_and_rights(self):
        self.client.force_login(account("c", COOKIE_MANAGER))
        user = self.client.get("/api/auth/session/").json()["user"]
        self.assertEqual(user["roles"], [COOKIE_MANAGER])
        self.assertEqual(user["can"], {"download": False, "cookies": True, "users": False})

    def test_new_account_gets_the_user_role_only(self):
        user = get_user_model().objects.create_user("new", password="pw")
        self.assertEqual(roles_of(user), [USER])
        self.assertFalse(user.is_staff)


class UserManagementTests(TestCase):
    def setUp(self):
        self.admin = account("boss", ADMIN, USER)
        self.other = account("bob", USER)
        self.client.force_login(self.admin)

    def patch(self, user, **data):
        return self.client.patch(f"/api/users/{user.pk}/", json.dumps(data), content_type="application/json")

    def test_admin_lists_and_changes_roles_with_immediate_effect(self):
        self.assertEqual(len(self.client.get("/api/users/").json()["users"]), 2)
        response = self.patch(self.other, roles=[COOKIE_MANAGER], email="b@example.org")
        self.assertEqual(response.json()["roles"], [COOKIE_MANAGER])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/status/").status_code, 403)
        self.assertEqual(self.client.get("/api/cookies/").status_code, 200)

    def test_safeguards(self):
        root = get_user_model().objects.create_superuser("root", "r@example.org", "pw")
        self.assertEqual(self.patch(root, is_active=False).status_code, 403)
        self.assertEqual(self.patch(self.admin, roles=[USER]).status_code, 400)
        self.assertEqual(self.patch(self.admin, is_active=False).status_code, 400)
        self.assertEqual(self.patch(self.other, roles=["Root"]).status_code, 400)
        self.assertEqual(self.patch(self.other, email=self.admin.email).status_code, 400)
        self.patch(self.other, is_superuser=True, is_staff=True)
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_superuser or self.other.is_staff)

    def test_csrf_is_enforced(self):
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.admin)
        response = client.patch(f"/api/users/{self.other.pk}/", "{}", content_type="application/json")
        self.assertEqual(response.status_code, 403)
