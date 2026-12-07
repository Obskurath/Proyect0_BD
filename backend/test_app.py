import os
import sqlite3
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

from app import SqlServerConnection, SqlServerCursor, SqlServerRow, create_app, register_sqlserver_request


class FakeSqlServerCursor(SqlServerCursor):
    def __init__(self, row: tuple[int]):
        self.row = SqlServerRow(("value",), row)

    def fetchone(self):
        return self.row


class FakeSqlServerConnection(SqlServerConnection):
    def __init__(self):
        self.calls = []

    def execute(self, statement, parameters=()):
        self.calls.append((statement, parameters))
        if "MAX(IdSolicitud)" in statement:
            return FakeSqlServerCursor((3,))
        if "MAX(IdDetalle)" in statement:
            return FakeSqlServerCursor((2,))
        if "SELECT Folio FROM dbo.Solicitudes" in statement:
            return FakeSqlServerCursor((1000,))
        return FakeSqlServerCursor(None)


class TraceabilityApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = os.path.join(self.temp_dir.name, "test.sqlite")
        self.app = create_app({"TESTING": True, "DATABASE": self.database, "APP_MODE": "demo"})
        self.client = self.app.test_client()

    def login(self, username="almacen", organization_id=1):
        role = {
            "admin": "admin",
            "almacen": "warehouse",
            "warehouse": "warehouse",
            "representante": "representative",
            "representative": "representative",
        }[username]
        session_response = self.client.get("/api/auth/me")
        self.assertEqual(session_response.status_code, 200, session_response.get_json())
        csrf_token = session_response.get_json()["csrf_token"]
        payload = {"role": role}
        if role == "representative":
            payload["organization_id"] = organization_id
        response = self.client.post(
            "/api/auth/role",
            headers={"X-CSRF-Token": csrf_token},
            json=payload,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        return {"X-CSRF-Token": csrf_token}

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_sqlserver_request_calls_only_the_six_parameter_procedure_from_2_sql(self):
        connection = FakeSqlServerConnection()
        result = register_sqlserver_request(
            connection,
            1,
            date(2026, 12, 3),
            [(1, 3), (2, 2)],
        )

        self.assertEqual(result, (3, 1000))
        self.assertEqual(
            [
                parameters
                for statement, parameters in connection.calls
                if "EXEC dbo.Sp_RegistrarSolicitud" in statement
            ],
            [
                (3, 1, date(2026, 12, 3), 2, 1, 3),
                (3, 1, date(2026, 12, 3), 3, 2, 2),
            ],
        )

    def test_seeded_acceptance_case_matches_2_sql(self):
        self.login("admin")
        with self.app.app_context():
            from app import get_db

            connection = get_db()
            lots = connection.execute(
                "SELECT IdLote, Existencia FROM Lotes WHERE IdAlimento = 1 ORDER BY IdLote"
            ).fetchall()
            request = connection.execute(
                "SELECT Folio, IdOrganizacion, Estado FROM Solicitudes WHERE IdSolicitud = 1"
            ).fetchone()
            outputs = connection.execute(
                """SELECT sl.IdLote, sl.Cantidad FROM SalidasLote sl
                   JOIN DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
                   WHERE ds.IdSolicitud = 1 ORDER BY sl.IdSalida"""
            ).fetchall()

        self.assertEqual([(row["IdLote"], row["Existencia"]) for row in lots], [(1, 0), (2, 2), (3, 10)])
        self.assertEqual(tuple(request), (1000, 1, "Confirmada"))
        self.assertEqual([(row["IdLote"], row["Cantidad"]) for row in outputs], [(1, 4), (2, 3)])

    def test_fulfillment_uses_nearest_expiration_and_splits_across_lots(self):
        from datetime import date, timedelta

        with self.app.app_context():
            from app import get_db

            connection = get_db()
            today = date.today()
            connection.execute(
                "INSERT INTO Alimentos(IdAlimento, Nombre, Unidad) VALUES (3, 'Avena de prueba', 'kg')"
            )
            connection.executemany(
                """INSERT INTO Lotes(IdLote, IdDonante, IdAlimento, Recepcion, Caducidad, Existencia)
                   VALUES (?, ?, 3, ?, ?, ?)""",
                [
                    (5, 1, today.isoformat(), (today + timedelta(days=10)).isoformat(), 4),
                    (6, 2, today.isoformat(), (today + timedelta(days=20)).isoformat(), 5),
                ],
            )
            connection.commit()

        request_response = self.client.post(
            "/api/requests",
            headers=self.login("admin"),
            json={"organization_id": 1, "items": [{"food_id": 3, "quantity": 7}]},
        )
        self.assertEqual(request_response.status_code, 201, request_response.get_json())
        request_id = request_response.get_json()["id"]
        response = self.client.post(
            f"/api/requests/{request_id}/fulfill",
            headers=self.login(),
            json={},
        )

        self.assertEqual(response.status_code, 200)
        outputs = response.get_json()["outputs"]
        self.assertEqual(
            [(output["lot_id"], output["quantity"]) for output in outputs],
            [(5, 4), (6, 3)],
        )
        with self.app.app_context():
            from app import get_db

            connection = get_db()
            remaining = connection.execute(
                "SELECT IdLote, Existencia FROM Lotes WHERE IdLote IN (5, 6) ORDER BY IdLote"
            ).fetchall()
            state = connection.execute(
                "SELECT Estado FROM Solicitudes WHERE IdSolicitud = ?", (request_id,)
            ).fetchone()["Estado"]
        self.assertEqual([(row["IdLote"], row["Existencia"]) for row in remaining], [(5, 0), (6, 2)])
        self.assertEqual(state, "Confirmada")

    def test_role_without_permission_cannot_fulfill(self):
        headers = self.login("representante")
        response = self.client.post(
            "/api/requests/1/fulfill",
            headers=headers,
            json={},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("permiso", response.get_json()["error"])
        with self.app.app_context():
            from app import get_db

            connection = get_db()
            quantities = connection.execute(
                "SELECT SUM(Existencia) FROM Lotes WHERE IdAlimento = 1"
            ).fetchone()[0]
        self.assertEqual(quantities, 12)

    def test_insufficient_stock_rolls_back_every_output_and_stock_change(self):
        with self.app.app_context():
            from app import get_db

            get_db().execute(
                "INSERT INTO Alimentos(IdAlimento, Nombre, Unidad) VALUES (3, 'Avena de prueba', 'kg')"
            )
            get_db().commit()
        headers = self.login("representante")
        created = self.client.post(
            "/api/requests",
            headers=headers,
            json={"items": [{"food_id": 3, "quantity": 99}]},
        )
        self.assertEqual(created.status_code, 201)
        request_id = created.get_json()["id"]

        response = self.client.post(
            f"/api/requests/{request_id}/fulfill",
            headers=self.login(),
            json={},
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn("No se hicieron cambios", response.get_json()["error"])
        with self.app.app_context():
            from app import get_db

            connection = get_db()
            state = connection.execute(
                "SELECT Estado FROM Solicitudes WHERE IdSolicitud = ?", (request_id,)
            ).fetchone()["Estado"]
            output_count = connection.execute(
                """SELECT COUNT(*) FROM SalidasLote sl
                   JOIN DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
                   WHERE ds.IdSolicitud = ?""",
                (request_id,),
            ).fetchone()[0]
        self.assertEqual(state, "Pendiente")
        self.assertEqual(output_count, 0)

    def test_representative_request_uses_the_organization_assigned_to_the_account(self):
        headers = self.login("representante")
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={
                "organization_id": 2,
                "items": [
                    {"food_id": 1, "quantity": 1},
                    {"food_id": 2, "quantity": 2},
                ],
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["organization_id"], 1)
        with self.app.app_context():
            from app import get_db

            organization = get_db().execute(
                "SELECT IdOrganizacion FROM Solicitudes WHERE IdSolicitud = ?",
                (response.get_json()["id"],),
            ).fetchone()["IdOrganizacion"]
        self.assertEqual(organization, 1)
        catalogs = self.client.get("/api/catalogs").get_json()
        self.assertEqual(sorted(item["id"] for item in catalogs["organizations"]), [1, 2, 3])
        request_list = self.client.get("/api/requests?full=1").get_json()
        request = next(
            request
            for request in request_list["requests"]
            if request["folio"] == response.get_json()["folio"]
        )
        self.assertEqual(
            request["items"],
            [
                {"food_id": 1, "food": "Arroz", "quantity": 1, "unit": "kg"},
                {"food_id": 2, "food": "Frijol", "quantity": 2, "unit": "kg"},
            ],
        )
        dashboard = self.client.get("/api/dashboard").get_json()
        self.assertEqual(dashboard["stats"]["pending_requests"], 1)
        self.assertEqual(dashboard["stock_by_food"], [])
        self.assertTrue(
            any(request["id"] == response.get_json()["id"] for request in dashboard["requests"])
        )
        switched = self.client.post(
            "/api/auth/role",
            headers=headers,
            json={"role": "representative", "organization_id": 2},
        )
        self.assertEqual(switched.status_code, 200, switched.get_json())
        self.assertEqual(switched.get_json()["user"]["organization_id"], 2)
        switched_requests = self.client.get("/api/requests?full=1").get_json()["requests"]
        self.assertFalse(any(request["id"] == response.get_json()["id"] for request in switched_requests))

    def test_administrator_can_register_lot_create_request_and_fulfill_it(self):
        headers = self.login("admin")
        from datetime import date, timedelta

        stock = self.client.get("/api/dashboard").get_json()["stock_by_food"]
        self.assertTrue(any(food["id"] == 1 for food in stock))
        today = date.today()
        lot_response = self.client.post(
            "/api/lots",
            headers=headers,
            json={
                "donor_id": 1,
                "food_id": 1,
                "received": today.isoformat(),
                "expiration": (today + timedelta(days=30)).isoformat(),
                "quantity": 1,
            },
        )
        self.assertEqual(lot_response.status_code, 201, lot_response.get_json())

        request_response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"organization_id": 2, "items": [{"food_id": 1, "quantity": 1}]},
        )
        self.assertEqual(request_response.status_code, 201, request_response.get_json())

        fulfillment_response = self.client.post(
            f"/api/requests/{request_response.get_json()['id']}/fulfill",
            headers=headers,
            json={},
        )
        self.assertEqual(fulfillment_response.status_code, 200, fulfillment_response.get_json())
        self.assertTrue(fulfillment_response.get_json()["outputs"])

        with self.app.app_context():
            from app import get_db

            connection = get_db()
            request = connection.execute(
                "SELECT IdOrganizacion, Estado FROM Solicitudes WHERE IdSolicitud = ?",
                (request_response.get_json()["id"],),
            ).fetchone()
        self.assertEqual(request["IdOrganizacion"], 2)
        self.assertEqual(request["Estado"], "Confirmada")
        movements = self.client.get("/api/movements?full=1").get_json()["movements"]
        self.assertEqual(movements[0]["unit"], "kg")

    def test_requests_show_pending_first_and_descending_folio(self):
        headers = self.login("admin")
        created = []
        for quantity in (1, 2, 3):
            response = self.client.post(
                "/api/requests",
                headers=headers,
                json={"organization_id": 2, "items": [{"food_id": 1, "quantity": quantity}]},
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            created.append(response.get_json())

        fulfilled = self.client.post(
            f"/api/requests/{created[1]['id']}/fulfill",
            headers=headers,
            json={},
        )
        self.assertEqual(fulfilled.status_code, 200, fulfilled.get_json())

        requests = self.client.get("/api/requests?full=1").get_json()["requests"]
        self.assertEqual(
            [request["folio"] for request in requests[:4]],
            [created[2]["folio"], created[0]["folio"], created[1]["folio"], 1000],
        )

    def test_administrator_request_requires_an_existing_organization(self):
        headers = self.login("admin")
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"organization_id": 99999, "items": [{"food_id": 1, "quantity": 1}]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("La organización seleccionada no existe", response.get_json()["error"])

    def test_warehouse_cannot_create_requests(self):
        headers = self.login()
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"organization_id": 1, "items": [{"food_id": 1, "quantity": 1}]},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["code"], "ROLE_FORBIDDEN")

    def test_representative_cannot_trace_another_organizations_output(self):
        headers = self.login("representante", organization_id=2)
        response = self.client.get("/api/trace/1", headers=headers)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["code"], "ROLE_FORBIDDEN")

    def test_role_can_be_changed_without_a_login(self):
        response = self.client.get("/api/auth/me")
        self.assertEqual(response.status_code, 200)
        csrf_token = response.get_json()["csrf_token"]
        self.assertEqual(response.get_json()["user"]["role"], "admin")
        response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            "/api/auth/role",
            headers={"X-CSRF-Token": csrf_token},
            json={"role": "warehouse"},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["user"]["role"], "warehouse")

    def test_real_mode_requires_account_login_and_allows_logout(self):
        created = self.client.post(
            "/api/users",
            headers=self.login("admin"),
            json={
                "username": "admin.real",
                "name": "Admin real",
                "password": "password",
                "role": "admin",
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        app = create_app({
            "TESTING": True,
            "DATABASE": self.database,
            "APP_MODE": "real",
            "SECRET_KEY": "test-session-secret",
        })

        client = app.test_client()
        session_response = client.get("/api/auth/me")
        self.assertEqual(session_response.get_json()["mode"], "real")
        self.assertIsNone(session_response.get_json()["user"])
        csrf_token = session_response.get_json()["csrf_token"]
        self.assertEqual(client.get("/api/dashboard").status_code, 401)

        role_response = client.post(
            "/api/auth/role",
            headers={"X-CSRF-Token": csrf_token},
            json={"role": "admin"},
        )
        self.assertEqual(role_response.status_code, 403)

        invalid_login = client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": csrf_token},
            json={"username": "admin.real", "password": "incorrect"},
        )
        self.assertEqual(invalid_login.status_code, 401)
        self.assertEqual(invalid_login.get_json()["code"], "INVALID_CREDENTIALS")

        login = client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": csrf_token},
            json={"username": "admin.real", "password": "password"},
        )
        self.assertEqual(login.status_code, 200, login.get_json())
        self.assertEqual(login.get_json()["user"]["role"], "admin")
        self.assertEqual(client.get("/api/dashboard").status_code, 200)

        logout = client.post(
            "/api/auth/logout",
            headers={"X-CSRF-Token": login.get_json()["csrf_token"]},
            json={},
        )
        self.assertEqual(logout.status_code, 200, logout.get_json())
        self.assertEqual(client.get("/api/dashboard").status_code, 401)

    def test_real_representative_catalog_only_contains_assigned_organization(self):
        created = self.client.post(
            "/api/users",
            headers=self.login("admin"),
            json={
                "username": "representante.real",
                "name": "Representante real",
                "password": "password",
                "role": "representative",
                "organization_id": 2,
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        app = create_app({
            "TESTING": True,
            "DATABASE": self.database,
            "APP_MODE": "real",
            "SECRET_KEY": "test-session-secret",
        })
        client = app.test_client()
        csrf_token = client.get("/api/auth/me").get_json()["csrf_token"]
        login = client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": csrf_token},
            json={"username": "representante.real", "password": "password"},
        )
        self.assertEqual(login.status_code, 200, login.get_json())
        catalogs = client.get("/api/catalogs").get_json()
        self.assertEqual([item["id"] for item in catalogs["organizations"]], [2])

    def test_csrf_token_is_required_for_role_switch_and_mutations(self):
        self.login()
        response = self.client.post(
            "/api/lots",
            json={
                "donor_id": 1,
                "food_id": 1,
                "received": "2026-12-03",
                "expiration": "2027-01-03",
                "quantity": 1,
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["code"], "CSRF_TOKEN_INVALID")

    def test_quantity_limit_is_validated_with_a_specific_error(self):
        headers = self.login()
        response = self.client.post(
            "/api/lots",
            headers=headers,
            json={
                "donor_id": 1,
                "food_id": 1,
                "received": "2026-12-03",
                "expiration": "2027-01-03",
                "quantity": 10000,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "La cantidad no puede ser mayor que 9,999.")
        self.assertEqual(response.get_json()["code"], "INVALID_INPUT")

    def test_quantity_must_be_a_whole_number(self):
        headers = self.login()
        response = self.client.post(
            "/api/lots",
            headers=headers,
            json={
                "donor_id": 1,
                "food_id": 1,
                "received": "2026-12-03",
                "expiration": "2027-01-03",
                "quantity": 1.5,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "La cantidad debe ser un número entero.")
        self.assertEqual(response.get_json()["code"], "INVALID_INPUT")

    def test_lot_accepts_a_future_received_date_when_expiry_is_later(self):
        from datetime import date, timedelta

        headers = self.login()
        tomorrow = date.today() + timedelta(days=1)
        response = self.client.post(
            "/api/lots",
            headers=headers,
            json={
                "donor_id": 1,
                "food_id": 1,
                "received": tomorrow.isoformat(),
                "expiration": (tomorrow + timedelta(days=1)).isoformat(),
                "quantity": 1,
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())

    def test_request_allows_multiple_details_for_the_same_food(self):
        headers = self.login("representante")
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"items": [{"food_id": 1, "quantity": 1}, {"food_id": 1, "quantity": 2}]},
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        with self.app.app_context():
            from app import get_db

            count = get_db().execute(
                "SELECT COUNT(*) FROM DetalleSolicitudes WHERE IdSolicitud = ?",
                (response.get_json()["id"],),
            ).fetchone()[0]
        self.assertEqual(count, 2)

    def test_lot_rejects_a_donor_that_no_longer_exists(self):
        headers = self.login()
        from datetime import date, timedelta

        today = date.today()
        response = self.client.post(
            "/api/lots",
            headers=headers,
            json={
                "donor_id": 99999,
                "food_id": 1,
                "received": today.isoformat(),
                "expiration": (today + timedelta(days=1)).isoformat(),
                "quantity": 1,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()["error"],
            "El donante seleccionado ya no existe. Actualiza la página y elige uno disponible.",
        )

    def test_maximum_quantity_is_accepted(self):
        headers = self.login()
        from datetime import date, timedelta

        today = date.today()
        response = self.client.post(
            "/api/lots",
            headers=headers,
            json={
                "donor_id": 1,
                "food_id": 1,
                "received": today.isoformat(),
                "expiration": (today + timedelta(days=1)).isoformat(),
                "quantity": 9999,
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())

    def test_request_line_count_is_not_capped_by_the_app(self):
        headers = self.login("representante")
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"items": [{"food_id": 1, "quantity": 1}] * 21},
        )
        self.assertEqual(response.status_code, 201, response.get_json())

    def test_administrator_can_create_a_user_with_a_scoped_role(self):
        headers = self.login("admin")
        response = self.client.post(
            "/api/users",
            headers=headers,
            json={
                "username": "representante.norte",
                "name": "Representante Norte",
                "password": "NuevaCuenta2026!",
                "role": "representative",
                "organization_id": 2,
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        with self.app.app_context():
            from app import get_db

            user = get_db().execute(
                """SELECT Rol, IdOrganizacion, PasswordHash FROM Usuarios
                   WHERE Usuario = 'representante.norte'"""
            ).fetchone()
        self.assertEqual(user["Rol"], "representative")
        self.assertEqual(user["IdOrganizacion"], 2)
        self.assertNotEqual(user["PasswordHash"], "NuevaCuenta2026!")

    def test_password_uses_the_framework_hash_without_extra_policy(self):
        headers = self.login("admin")
        response = self.client.post(
            "/api/users",
            headers=headers,
            json={
                "username": "warehouse.new",
                "name": "Nuevo almacenista",
                "password": "short",
                "role": "warehouse",
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())

    def test_database_error_logs_omit_raw_exception_details(self):
        headers = self.login("admin")
        with patch("app.get_db", side_effect=sqlite3.OperationalError("sensitive test detail")):
            with self.assertLogs("app", level="ERROR") as captured:
                response = self.client.get("/api/catalogs", headers=headers)

        self.assertEqual(response.status_code, 500)
        self.assertNotIn("sensitive test detail", "\n".join(captured.output))

    def test_full_list_endpoints_return_all_rows_without_expanding_dashboard_preview(self):
        from datetime import date, timedelta

        headers = self.login("admin")
        today = date.today()
        with self.app.app_context():
            from app import get_db

            connection = get_db()
            connection.execute(
                "INSERT INTO Alimentos(IdAlimento, Nombre, Unidad) VALUES (3, 'Avena de prueba', 'kg')"
            )
            connection.execute(
                """INSERT INTO Lotes(IdLote, IdDonante, IdAlimento, Recepcion, Caducidad, Existencia)
                   VALUES (5, 1, 3, ?, ?, 9)""",
                (today.isoformat(), (today + timedelta(days=30)).isoformat()),
            )
            connection.execute(
                """INSERT INTO Lotes(IdLote, IdDonante, IdAlimento, Recepcion, Caducidad, Existencia)
                   VALUES (6, 1, 3, ?, ?, 4)""",
                ((today - timedelta(days=30)).isoformat(), (today - timedelta(days=1)).isoformat()),
            )
            connection.commit()

        request_ids = []
        for _ in range(9):
            request_response = self.client.post(
                "/api/requests",
                headers=headers,
                json={"organization_id": 2, "items": [{"food_id": 3, "quantity": 1}]},
            )
            self.assertEqual(request_response.status_code, 201, request_response.get_json())
            request_ids.append(request_response.get_json()["id"])

        for request_id in request_ids:
            response = self.client.post(
                f"/api/requests/{request_id}/fulfill",
                headers=headers,
                json={},
            )
            self.assertEqual(response.status_code, 200, response.get_json())

        for _ in range(9):
            lot_response = self.client.post(
                "/api/lots",
                headers=headers,
                json={
                    "donor_id": 1,
                    "food_id": 2,
                    "received": today.isoformat(),
                    "expiration": (today + timedelta(days=30)).isoformat(),
                    "quantity": 1,
                },
            )
            self.assertEqual(lot_response.status_code, 201, lot_response.get_json())

        lots_preview = self.client.get("/api/lots").get_json()["lots"]
        lots_full = self.client.get("/api/lots?full=1").get_json()["lots"]
        requests_preview = self.client.get("/api/requests").get_json()["requests"]
        requests_full = self.client.get("/api/requests?full=1").get_json()["requests"]
        movements_preview = self.client.get("/api/movements").get_json()["movements"]
        movements_full = self.client.get("/api/movements?full=1").get_json()["movements"]

        self.assertEqual(len(lots_preview), 5)
        self.assertTrue(all(lot["expiration_status"] == "available" for lot in lots_preview))
        self.assertEqual(len(requests_preview), 5)
        self.assertEqual(len(movements_preview), 8)
        self.assertGreater(len(lots_full), len(lots_preview))
        self.assertTrue(any(lot["expiration_status"] == "expired" for lot in lots_full))
        self.assertGreater(len(requests_full), len(requests_preview))
        self.assertGreater(len(movements_full), len(movements_preview))


if __name__ == "__main__":
    unittest.main()
