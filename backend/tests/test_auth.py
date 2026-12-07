"""Unit and integration tests for authentication, password hashing, roles, and session security."""

from __future__ import annotations

import gc
import os
import sqlite3
import sys
import tempfile
import unittest
import asyncio
import json
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Response
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

import auth_api
import main


def make_asgi_request(app, method: str, path: str, headers: dict[str, str] | None = None, body: bytes = b""):
    raw_headers = []
    for k, v in (headers or {}).items():
        raw_headers.append((k.lower().encode("latin1"), v.encode("latin1")))

    response_headers = {}
    response_status = [None]
    response_body = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            response_status[0] = message["status"]
            for k, v in message.get("headers", []):
                response_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif message["type"] == "http.response.body":
            response_body.append(message.get("body", b""))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "path": path,
        "raw_path": path.encode("latin1"),
        "query_string": b"",
        "headers": raw_headers,
        "server": ("127.0.0.1", 8000),
    }

    asyncio.run(app(scope, receive, send))
    return response_status[0], response_headers, b"".join(response_body)


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_auth.db"
        self.original_db = auth_api.DB_PATH
        self.original_main_db = main.DB_PATH
        auth_api.DB_PATH = self.db_path
        main.DB_PATH = self.db_path

        conn = sqlite3.connect(self.db_path)
        try:
            conn.row_factory = sqlite3.Row
            auth_api.initialize_auth_tables(conn)
        finally:
            conn.close()

    def tearDown(self):
        auth_api.DB_PATH = self.original_db
        main.DB_PATH = self.original_main_db
        gc.collect()
        try:
            self.temp_dir.cleanup()
        except PermissionError:
            pass

    def test_password_hashing_and_verification(self):
        password = "SecurePassword123"
        hashed, salt = auth_api.hash_password(password)
        self.assertNotEqual(password, hashed)
        self.assertTrue(auth_api.verify_password(password, hashed, salt))
        self.assertFalse(auth_api.verify_password("WrongPassword123", hashed, salt))

    def test_register_user_creates_account_and_session(self):
        payload = auth_api.UserRegister(
            full_name="Radha Krishna",
            email="radha@tamilnadu.resq.in",
            password="StrongPass99!",
            role="Dispatcher",
            terms_accepted=True,
        )
        response = Response()
        user = auth_api.register_user(payload, response)

        self.assertGreater(user["id"], 0)
        self.assertEqual(user["email"], "radha@tamilnadu.resq.in")
        self.assertEqual(user["role"], "Dispatcher")

        # Verify cookie was set
        cookie_header = response.headers.get("set-cookie", "")
        self.assertIn("resq_session_token", cookie_header)
        self.assertIn("HttpOnly", cookie_header)

    def test_register_rejects_duplicate_email(self):
        payload = auth_api.UserRegister(
            full_name="Karthik S",
            email="karthik@resq.in",
            password="StrongPass99!",
            role="Field Responder",
            terms_accepted=True,
        )
        auth_api.register_user(payload, Response())
        with self.assertRaises(HTTPException) as ctx:
            auth_api.register_user(payload, Response())
        self.assertEqual(ctx.exception.status_code, 409)

    def test_register_rejects_public_admin_role(self):
        with self.assertRaises(ValidationError) as ctx:
            auth_api.UserRegister(
                full_name="Attacker",
                email="admin@resq.in",
                password="StrongPass99!",
                role="Administrator",
                terms_accepted=True,
            )
        self.assertIn("Administrator is not permitted", str(ctx.exception))

    def test_register_requires_strong_password(self):
        # Missing digits
        with self.assertRaises(ValidationError):
            auth_api.UserRegister(
                full_name="User",
                email="user@resq.in",
                password="OnlyLettersHere",
                role="Field Responder",
                terms_accepted=True,
            )
        # Too short
        with self.assertRaises(ValidationError):
            auth_api.UserRegister(
                full_name="User",
                email="user@resq.in",
                password="Sho1",
                role="Field Responder",
                terms_accepted=True,
            )

    def test_login_and_me_lifecycle(self):
        # Register user
        reg_payload = auth_api.UserRegister(
            full_name="Selva Kumar",
            email="selva@resq.in",
            password="Secret99Pass",
            role="Dispatcher",
            terms_accepted=True,
        )
        auth_api.register_user(reg_payload, Response())

        # Successful login
        login_res = Response()
        user = auth_api.login_user(
            auth_api.UserLogin(
                email="selva@resq.in",
                password="Secret99Pass",
                remember_me=True,
            ),
            login_res,
        )
        self.assertEqual(user["email"], "selva@resq.in")

        # Extract cookie value
        cookie_header = login_res.headers.get("set-cookie", "")
        token = cookie_header.split("resq_session_token=")[1].split(";")[0]
        self.assertEqual(user["token"], token)

        # Verify /me endpoint returns user with session cookie
        me = auth_api.get_authenticated_user(resq_session_token=token)
        self.assertEqual(me["id"], user["id"])
        self.assertEqual(me["full_name"], "Selva Kumar")

        # Verify /me endpoint returns user with Authorization header (Bearer token)
        me_header = auth_api.get_authenticated_user(authorization=f"Bearer {token}")
        self.assertEqual(me_header["id"], user["id"])
        self.assertEqual(me_header["email"], "selva@resq.in")

        # Logout deletes session
        logout_res = Response()
        auth_api.logout_user(logout_res, resq_session_token=token)

        # /me after logout fails
        with self.assertRaises(HTTPException) as unauth_ctx:
            auth_api.get_authenticated_user(resq_session_token=token)
        self.assertEqual(unauth_ctx.exception.status_code, 401)

    def test_invalid_email_format_rejected_on_login_and_register(self):
        invalid_emails = [
            "#dhanush456@gmail.com",
            "@gmail.com",
            "dhanush@",
            "dhanush..test@domain.com",
            "plainaddress",
        ]
        for inv_email in invalid_emails:
            with self.subTest(inv_email=inv_email):
                with self.assertRaises(ValidationError) as ctx:
                    auth_api.UserLogin(email=inv_email, password="ValidPassword123")
                self.assertIn("Enter a valid email address", str(ctx.exception))

                with self.assertRaises(ValidationError) as ctx2:
                    auth_api.UserRegister(
                        full_name="Dhanush Kumar",
                        email=inv_email,
                        password="ValidPassword123",
                        role="Field Responder",
                        terms_accepted=True,
                    )
                self.assertIn("Enter a valid email address", str(ctx2.exception))

    def test_registration_cors_preflight_and_post_localhost(self):
        # 1. Preflight OPTIONS request from localhost:5173
        status_code, headers, _ = make_asgi_request(
            main.app,
            method="OPTIONS",
            path="/api/auth/register",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "http://localhost:5173")
        self.assertEqual(headers.get("access-control-allow-credentials"), "true")

        # 2. POST registration request
        payload = json.dumps({
            "full_name": "Test Responder",
            "email": "testresponder@resq.in",
            "password": "Password123!",
            "role": "Field Responder",
            "terms_accepted": True,
        }).encode("utf-8")
        status_code, headers, body = make_asgi_request(
            main.app,
            method="POST",
            path="/api/auth/register",
            headers={
                "Origin": "http://localhost:5173",
                "Content-Type": "application/json",
            },
            body=payload,
        )
        self.assertEqual(status_code, 201)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["email"], "testresponder@resq.in")
        self.assertEqual(data["role"], "Field Responder")
        self.assertIn("resq_session_token", headers.get("set-cookie", ""))

    def test_registration_cors_127_0_0_1_and_duplicate_conflict(self):
        # 1. Register with 127.0.0.1 origin
        payload = json.dumps({
            "full_name": "Test Dispatcher",
            "email": "testdispatcher@resq.in",
            "password": "Password123!",
            "role": "Dispatcher",
            "terms_accepted": True,
        }).encode("utf-8")
        status_code, headers, _ = make_asgi_request(
            main.app,
            method="POST",
            path="/api/auth/register",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Content-Type": "application/json",
            },
            body=payload,
        )
        self.assertEqual(status_code, 201)
        self.assertEqual(headers.get("access-control-allow-origin"), "http://127.0.0.1:5173")

        # 2. Duplicate registration returns 409 Conflict with clear detail
        dup_payload = json.dumps({
            "full_name": "Test Dispatcher Two",
            "email": "testdispatcher@resq.in",
            "password": "Password123!",
            "role": "Dispatcher",
            "terms_accepted": True,
        }).encode("utf-8")
        dup_status, _, dup_body = make_asgi_request(
            main.app,
            method="POST",
            path="/api/auth/register",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Content-Type": "application/json",
            },
            body=dup_payload,
        )
        self.assertEqual(dup_status, 409)
        dup_data = json.loads(dup_body.decode("utf-8"))
        self.assertIn("already exists", dup_data.get("detail", ""))


if __name__ == "__main__":
    unittest.main()
