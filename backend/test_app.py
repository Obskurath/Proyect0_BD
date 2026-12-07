import os
import tempfile
import unittest

from app import create_app


class TraceabilityApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = os.path.join(self.temp_dir.name, "test.sqlite")
        self.app = create_app({"TESTING": True, "DATABASE": self.database})
        self.client = self.app.test_client()

    def login(self, username="almacen", password="AlmacenDemo2026!"):
        response = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        return {"X-CSRF-Token": response.get_json()["csrf_token"]}

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_fulfillment_uses_nearest_expiration_and_splits_across_lots(self):
        headers = self.login()
        response = self.client.post(
            "/api/requests/2/fulfill",
            headers=headers,
            json={},
        )

        self.assertEqual(response.status_code, 200)
        outputs = response.get_json()["outputs"]
        self.assertEqual(
            [(output["lot_id"], output["quantity"]) for output in outputs],
            [(302, 4), (303, 3)],
        )
        with self.app.app_context():
            from app import get_db

            connection = get_db()
            remaining = connection.execute(
                "SELECT IdLote, Existencia FROM Lotes WHERE IdLote IN (302, 303) ORDER BY IdLote"
            ).fetchall()
            state = connection.execute(
                "SELECT Estado FROM Solicitudes WHERE IdSolicitud = 2"
            ).fetchone()["Estado"]
        self.assertEqual([(row["IdLote"], row["Existencia"]) for row in remaining], [(302, 0), (303, 2)])
        self.assertEqual(state, "Confirmada")

    def test_role_without_permission_cannot_fulfill(self):
        headers = self.login("representante", "RepresentaDemo2026!")
        response = self.client.post(
            "/api/requests/2/fulfill",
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
        self.assertEqual(quantities, 9)

    def test_insufficient_stock_rolls_back_every_output_and_stock_change(self):
        headers = self.login("representante", "RepresentaDemo2026!")
        created = self.client.post(
            "/api/requests",
            headers=headers,
            json={"items": [{"food_id": 1, "quantity": 99}]},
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
            quantities = connection.execute(
                "SELECT IdLote, Existencia FROM Lotes WHERE IdLote IN (302, 303) ORDER BY IdLote"
            ).fetchall()
            state = connection.execute(
                "SELECT Estado FROM Solicitudes WHERE IdSolicitud = ?", (request_id,)
            ).fetchone()["Estado"]
            output_count = connection.execute(
                """SELECT COUNT(*) FROM SalidasLote sl
                   JOIN DetalleSolicitudes ds ON ds.IdDetalle = sl.IdDetalle
                   WHERE ds.IdSolicitud = ?""",
                (request_id,),
            ).fetchone()[0]
        self.assertEqual([(row["IdLote"], row["Existencia"]) for row in quantities], [(302, 4), (303, 5)])
        self.assertEqual(state, "Pendiente")
        self.assertEqual(output_count, 0)

    def test_representative_request_uses_the_organization_assigned_to_the_account(self):
        headers = self.login("representante", "RepresentaDemo2026!")
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"organization_id": 2, "items": [{"food_id": 1, "quantity": 1}]},
        )
        self.assertEqual(response.status_code, 201)
        with self.app.app_context():
            from app import get_db

            organization = get_db().execute(
                "SELECT IdOrganizacion FROM Solicitudes WHERE IdSolicitud = ?",
                (response.get_json()["id"],),
            ).fetchone()["IdOrganizacion"]
        self.assertEqual(organization, 1)

    def test_administrator_can_register_lot_create_request_and_fulfill_it(self):
        headers = self.login("admin", "AdminDemo2026!")
        from datetime import date, timedelta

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

    def test_administrator_request_requires_an_existing_organization(self):
        headers = self.login("admin", "AdminDemo2026!")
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
        headers = self.login("representante", "RepresentaDemo2026!")
        response = self.client.get("/api/trace/1", headers=headers)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["code"], "ROLE_FORBIDDEN")

    def test_api_requires_a_real_authenticated_session(self):
        response = self.client.get("/api/dashboard", headers={"X-Demo-Role": "admin"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["code"], "AUTHENTICATION_REQUIRED")

    def test_login_rejects_invalid_credentials_without_disclosing_username(self):
        response = self.client.post(
            "/api/auth/login",
            json={"username": "does-not-exist", "password": "WrongPassword2026!"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error"], "Usuario o contraseña incorrectos.")

    def test_csrf_token_is_required_for_authenticated_mutations(self):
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

    def test_lot_rejects_a_future_received_date_with_a_specific_error(self):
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
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "La fecha de recepción no puede ser futura.")

    def test_request_rejects_duplicate_food_lines_with_a_specific_error(self):
        headers = self.login("representante", "RepresentaDemo2026!")
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"items": [{"food_id": 1, "quantity": 1}, {"food_id": 1, "quantity": 2}]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()["error"],
            "No repitas un alimento. Combina las cantidades en un solo renglón antes de enviar la solicitud.",
        )
        self.assertEqual(response.get_json()["code"], "DUPLICATE_REQUEST_FOOD")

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

    def test_request_cannot_contain_more_than_twenty_food_lines(self):
        headers = self.login("representante", "RepresentaDemo2026!")
        response = self.client.post(
            "/api/requests",
            headers=headers,
            json={"items": [{"food_id": 1, "quantity": 1}] * 21},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "Una solicitud admite como máximo 20 renglones.")

    def test_administrator_can_create_a_user_with_a_scoped_role(self):
        headers = self.login("admin", "AdminDemo2026!")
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

    def test_password_policy_error_is_specific(self):
        headers = self.login("admin", "AdminDemo2026!")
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
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()["error"],
            "La contraseña debe tener al menos 12 caracteres.",
        )


if __name__ == "__main__":
    unittest.main()
