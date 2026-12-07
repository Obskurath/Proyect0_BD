const API_BASE = import.meta.env.PUBLIC_API_URL || 'http://localhost:5017/api';
const roleDetails = {
	warehouse: { label: 'Almacenista', action: 'Registrar entrada', description: 'Puedes registrar donaciones, revisar el inventario y surtir solicitudes.' },
	representative: { label: 'Representante', action: 'Nueva solicitud', description: 'Puedes crear solicitudes y consultar únicamente el historial de tu organización.' },
	admin: { label: 'Administrador', action: 'Registrar entrada', description: 'Tienes acceso completo: administra cuentas y catálogos, registra lotes, crea solicitudes y surte pedidos.' },
};
let currentUser = null;
let csrfToken = '';
let catalogs = { foods: [], donors: [], organizations: [] };
let foodLineCount = 0;

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const dateFormatter = new Intl.DateTimeFormat('es-MX', { day: '2-digit', month: 'short', year: 'numeric' });
const numberFormatter = new Intl.NumberFormat('es-MX');

function escapeHtml(value) {
	return String(value ?? '').replace(/[&<>"']/g, (character) => ({
		'&': '&amp;',
		'<': '&lt;',
		'>': '&gt;',
		'"': '&quot;',
		"'": '&#39;',
	})[character]);
}

function formatDate(value) {
	if (!value) return '—';
	const parsed = new Date(`${value.slice(0, 10)}T12:00:00`);
	return Number.isNaN(parsed.getTime()) ? '—' : dateFormatter.format(parsed);
}

function formatDateTime(value) {
	if (!value) return '—';
	const parsed = new Date(value);
	return Number.isNaN(parsed.getTime())
		? formatDate(value)
		: `${dateFormatter.format(parsed)} · ${parsed.toLocaleTimeString('es-MX', { hour: '2-digit', minute: '2-digit' })}`;
}

function showToast(message) {
	const toast = document.createElement('div');
	toast.className = 'toast';
	toast.textContent = message;
	$('[data-toast-region]').append(toast);
	window.setTimeout(() => toast.remove(), 4200);
}

class ApiError extends Error {
	constructor(message, code = '', status = 0) {
		super(message);
		this.name = 'ApiError';
		this.code = code;
		this.status = status;
	}
}

function showError(error, title) {
	const message = error instanceof Error ? error.message : String(error);
	const code = error instanceof ApiError ? error.code : '';
	const status = error instanceof ApiError ? error.status : 0;
	const titles = {
		INVALID_INPUT: 'Revisa los datos',
		LOGIN_FIELDS_REQUIRED: 'Faltan datos de acceso',
		INVALID_CREDENTIALS: 'No se pudo iniciar sesión',
		AUTHENTICATION_REQUIRED: 'La sesión terminó',
		CSRF_TOKEN_INVALID: 'La sesión necesita renovarse',
		ROLE_FORBIDDEN: 'No tienes permiso para esta acción',
		USER_ALREADY_EXISTS: 'El usuario ya existe',
		DATABASE_CONSTRAINT: 'No se pudo guardar el registro',
		DATABASE_ERROR: 'Error al guardar los datos',
		INSUFFICIENT_STOCK: 'Inventario insuficiente',
		DUPLICATE_REQUEST_FOOD: 'Hay alimentos repetidos',
		REQUEST_ALREADY_FULFILLED: 'La solicitud ya fue atendida',
		NETWORK_ERROR: 'No se pudo conectar con el servidor',
	};
	const dialog = $('[data-error-dialog]');
	$('[data-error-title]').textContent = title || titles[code] || (
		status >= 500 ? 'Ocurrió un error en el servidor' : 'No se pudo completar la acción'
	);
	$('[data-error-message]').textContent = message;
	if (!dialog.open) dialog.showModal();
	$('[data-error-dismiss]').focus();
}

function fieldErrorMessage(field) {
	const label = field.closest('label')?.firstChild?.textContent?.trim().replace(/\s+/g, ' ');
	const name = label || 'Este campo';
	const validity = field.validity;
	if (validity.valueMissing) {
		if (field.name === 'username') return 'Escribe tu usuario.';
		if (field.name === 'password') return 'Escribe tu contraseña.';
		if (field instanceof HTMLSelectElement) return `Selecciona ${name.toLowerCase()}.`;
		return `${name} es obligatorio.`;
	}
	if (validity.rangeOverflow) {
		const maximum = Number(field.max);
		const formattedMaximum = Number.isFinite(maximum) ? numberFormatter.format(maximum) : field.max;
		return `${name} no puede superar ${formattedMaximum}.`;
	}
	if (validity.rangeUnderflow) return `${name} debe ser al menos ${field.min}.`;
	if (validity.stepMismatch) return `${name} debe ser un número entero.`;
	if (validity.typeMismatch && field.type === 'email') return `Escribe un correo válido para ${name.toLowerCase()}.`;
	if (validity.typeMismatch) return `Revisa el formato de ${name.toLowerCase()}.`;
	if (validity.patternMismatch && field.name === 'username') {
		return 'El usuario debe tener de 3 a 32 caracteres y solo puede incluir letras, números, punto, guion y guion bajo.';
	}
	if (validity.tooShort) return `${name} debe tener al menos ${field.minLength} caracteres.`;
	if (validity.tooLong) return `${name} no puede superar ${field.maxLength} caracteres.`;
	if (validity.badInput) return `Escribe un valor válido para ${name.toLowerCase()}.`;
	return `Revisa el valor de ${name.toLowerCase()}.`;
}

function validateForm(form) {
	const invalidField = [...form.elements].find((field) => field.willValidate && !field.validity.valid);
	if (!invalidField) return true;
	showError(fieldErrorMessage(invalidField), 'Revisa los datos del formulario');
	invalidField.focus();
	return false;
}

async function api(path, options = {}) {
	let response;
	const method = (options.method || 'GET').toUpperCase();
	try {
		response = await fetch(`${API_BASE}${path}`, {
			...options,
			credentials: 'include',
			headers: {
				'Content-Type': 'application/json',
				...(method !== 'GET' && path !== '/auth/login' ? { 'X-CSRF-Token': csrfToken } : {}),
				...options.headers,
			},
		});
	} catch {
		throw new ApiError(`No se pudo conectar con Flask (${API_BASE}). Comprueba que el backend esté iniciado.`, 'NETWORK_ERROR');
	}

	const result = await response.json().catch(() => ({}));
	if (response.status === 401 && path !== '/auth/login') showLogin();
	if (!response.ok) {
		throw new ApiError(
			result.error || `La solicitud no se completó (código ${response.status}). Revisa los datos y vuelve a intentarlo.`,
			result.code || '',
			response.status,
		);
	}
	return result;
}

function setAuthenticatedUser(user) {
	currentUser = user;
	const role = roleDetails[user.role];
	$('#user-name').textContent = user.name;
	$('#role-name').textContent = role.label;
	$('#role-avatar').textContent = user.name.trim().slice(0, 1).toUpperCase();
	$('#greeting-name').textContent = user.name.split(/\s+/)[0];
	$('#primary-action-label').textContent = role.action;
	$('#role-description').textContent = role.description;
	$('[data-open-users]').hidden = user.role !== 'admin';
	$$('[data-admin-only]').forEach((element) => { element.hidden = user.role !== 'admin'; });
	$$('[data-role-groups]').forEach((element) => {
		element.hidden = !element.dataset.roleGroups.split(',').includes(user.role);
	});
	$('[data-app-shell]').hidden = false;
	$('[data-login-screen]').hidden = true;
	if (user.role === 'admin') loadUsers();
	loadDashboard();
}

function showLogin() {
	currentUser = null;
	csrfToken = '';
	$$('dialog[open]').forEach((dialog) => dialog.close());
	$('[data-app-shell]').hidden = true;
	$('[data-login-screen]').hidden = false;
	$('[data-login-form]').reset();
}

function fillOptions(select, items, labelFor, placeholder = 'Selecciona una opción') {
	select.innerHTML = `<option value="">${escapeHtml(placeholder)}</option>${items.map((item) =>
		`<option value="${item.id}">${escapeHtml(labelFor(item))}</option>`,
	).join('')}`;
}

function updateCatalogOptions() {
	fillOptions($('[data-food-options]'), catalogs.foods, (item) => `${item.name} (${item.unit})`);
	fillOptions($('[data-donor-options]'), catalogs.donors, (item) => item.name);
	const organizationSelect = $('[data-organization-options]');
	fillOptions(organizationSelect, catalogs.organizations, (item) => `${item.name} · ${item.zone}`);
	if (currentUser?.role === 'representative') {
		organizationSelect.value = String(currentUser.organization_id);
		organizationSelect.disabled = true;
	} else {
		organizationSelect.disabled = false;
	}
	const userOrganizationSelect = $('[data-user-organization]');
	fillOptions(userOrganizationSelect, catalogs.organizations, (item) => `${item.name} · ${item.zone}`);
	$$('[data-food-select]').forEach((select) => {
		const previous = select.value;
		fillOptions(select, catalogs.foods, (item) => `${item.name} (${item.unit})`);
		if (catalogs.foods.some((item) => String(item.id) === previous)) select.value = previous;
	});
}

function updateCatalogFields() {
	const resource = $('[data-catalog-resource]').value;
	$$('[data-catalog-extra]').forEach((field) => {
		field.hidden = field.dataset.catalogExtra !== ({ foods: 'unit', donors: 'email', organizations: 'zone' }[resource]);
	});
	$('[data-catalog-form] [name="name"]').maxLength = resource === 'organizations' ? 120 : 100;
}

function updateUserOrganizationField() {
	const isRepresentative = $('[data-user-role]').value === 'representative';
	$('[data-user-organization-field]').hidden = !isRepresentative;
	$('[data-user-organization]').required = isRepresentative;
}

function stockStatus(lot) {
	if (lot.expiration_status === 'expired') return ['Vencido', 'status-expired'];
	if (lot.expiration_status === 'soon') return ['Por vencer', 'status-warning'];
	return ['Vigente', 'status-ready'];
}

function renderLots(lots) {
	const tbody = $('[data-lots-body]') || $('#lots-body');
	if (!lots.length) {
		tbody.innerHTML = '<tr><td colspan="5"><div class="empty-inline">No hay lotes registrados todavía.</div></td></tr>';
		return;
	}
	const accents = ['mint', '', 'orange', 'lilac'];
	const produceIcons = { Arroz: '🌾', Frijol: '🫘', Pasta: '🍝', Avena: '🌿', Lentejas: '🫘', default: '🥫' };
	tbody.innerHTML = lots.map((lot, index) => {
		const [status, statusClass] = stockStatus(lot);
		const icon = produceIcons[lot.food] || produceIcons.default;
		return `<tr>
			<td><div class="food-cell"><span class="food-thumb ${accents[index % accents.length]}">${icon}</span><span class="food-copy"><strong>${escapeHtml(lot.food)}</strong><small>Lote #${escapeHtml(lot.id)} · Recibido ${formatDate(lot.received)}</small></span></div></td>
			<td class="donor-cell">${escapeHtml(lot.donor)}</td>
			<td class="quantity-cell">${numberFormatter.format(lot.quantity)}<small>${escapeHtml(lot.unit)}</small></td>
			<td class="date-cell">${formatDate(lot.expiration)}</td>
			<td><span class="status-badge ${statusClass}">${status}</span></td>
		</tr>`;
	}).join('');
}

function renderRequests(requests) {
	const tbody = $('#requests-body');
	if (!requests.length) {
		tbody.innerHTML = '<tr><td colspan="6"><div class="empty-inline">No hay solicitudes para mostrar.</div></td></tr>';
		return;
	}
	tbody.innerHTML = requests.map((request) => {
		const pending = request.status === 'Pendiente';
		const action = ['warehouse', 'admin'].includes(currentUser?.role) && pending
			? `<button class="row-action" type="button" data-fulfill="${request.id}">Surtir</button>`
			: '';
		return `<tr>
			<td class="request-folio">#${escapeHtml(request.folio)}</td>
			<td><span class="org-cell"><span class="org-avatar">${escapeHtml(request.organization.slice(0, 1).toUpperCase())}</span>${escapeHtml(request.organization)}</span></td>
			<td class="date-cell">${formatDate(request.date)}</td>
			<td class="item-count">${numberFormatter.format(request.item_count)} ${request.item_count === 1 ? 'artículo' : 'artículos'}</td>
			<td><span class="status-badge ${pending ? 'status-pending' : 'status-confirmed'}">${escapeHtml(request.status)}</span></td>
			<td>${action}</td>
		</tr>`;
	}).join('');
}

function renderStock(items) {
	const container = $('#food-stock');
	if (!items.length) {
		container.innerHTML = '<div class="empty-inline">Todavía no hay alimentos en inventario.</div>';
		$('#food-stock-total').textContent = '0 en total';
		return;
	}
	const maximum = Math.max(...items.map((item) => item.quantity), 1);
	container.innerHTML = items.slice(0, 5).map((item, index) =>
		`<div class="food-stock-row">
			<div class="food-stock-head"><span>${escapeHtml(item.name)}</span><span>${numberFormatter.format(item.quantity)} ${escapeHtml(item.unit)}</span></div>
			<div class="stock-track"><div class="stock-fill fill-${index % 4}" style="width:${Math.max(3, (item.quantity / maximum) * 100)}%"></div></div>
		</div>`,
	).join('');
	$('#food-stock-total').textContent = `${numberFormatter.format(items.reduce((total, item) => total + item.quantity, 0))} en total`;
}

function renderActivity(movements) {
	const container = $('#activity-list');
	if (!movements.length) {
		container.innerHTML = '<div class="empty-inline">Aún no hay salidas registradas.</div>';
		return;
	}
	container.innerHTML = movements.slice(0, 4).map((movement) =>
		`<div class="activity-item">
			<span class="activity-icon">↗</span>
			<div class="activity-copy"><strong>${escapeHtml(movement.food)} → ${escapeHtml(movement.organization)}</strong><span>${formatDateTime(movement.date)} · Lote #${escapeHtml(movement.lot_id)}</span></div>
			<span class="activity-qty">−${numberFormatter.format(movement.quantity)}</span>
			<button class="trace-action" type="button" data-trace="${movement.id}">Ver</button>
		</div>`,
	).join('');
}

function renderDashboard(data) {
	$('#stat-units').textContent = numberFormatter.format(data.stats.available_units);
	$('#stat-lots').textContent = numberFormatter.format(data.stats.available_lots);
	$('#stat-pending').textContent = numberFormatter.format(data.stats.pending_requests);
	$('#stat-expiring').textContent = numberFormatter.format(data.stats.expiring_soon);
	$('#nav-lot-count').textContent = numberFormatter.format(data.stats.available_lots);
	renderLots(data.lots);
	renderRequests(data.requests);
	renderStock(data.stock_by_food);
	renderActivity(data.movements);
}

async function loadDashboard() {
	try {
		const data = await api('/dashboard');
		renderDashboard(data);
	} catch (error) {
		showError(error);
	}
}

async function loadUsers() {
	try {
		const { users } = await api('/users');
		const body = $('[data-users-body]');
		if (!users.length) {
			body.innerHTML = '<tr><td colspan="4">No hay cuentas registradas.</td></tr>';
			return;
		}
		body.innerHTML = users.map((user) => `<tr>
			<td>${escapeHtml(user.username)}</td>
			<td>${escapeHtml(user.name)}</td>
			<td>${escapeHtml(roleDetails[user.role].label)}</td>
			<td>${escapeHtml(user.organization || '—')}</td>
		</tr>`).join('');
	} catch (error) {
		showError(error);
	}
}

async function openAuthenticatedSession() {
	try {
		const result = await api('/auth/me');
		csrfToken = result.csrf_token;
		setAuthenticatedUser(result.user);
		await loadCatalogs();
	} catch (error) {
		if (!(error instanceof ApiError) || error.code !== 'AUTHENTICATION_REQUIRED') showError(error);
	}
}

function openDialog(dialog) {
	if (!dialog.open) dialog.showModal();
}

function addRequestLine() {
	if ($$('[data-request-line]').length >= 20) {
		showError('Una solicitud admite como máximo 20 alimentos distintos. Quita un alimento antes de agregar otro.', 'Límite de renglones alcanzado');
		return;
	}
	const id = ++foodLineCount;
	const line = document.createElement('div');
	line.className = 'request-line';
	line.dataset.requestLine = '';
	line.innerHTML = `<label class="form-field">Alimento<select name="food-${id}" required data-food-select></select></label>
		<label class="form-field">Cantidad<input name="quantity-${id}" type="number" min="1" max="9999" step="1" placeholder="1–9,999" required /></label>
		<button class="remove-line" type="button" aria-label="Quitar alimento" data-remove-line>−</button>`;
	$('[data-request-lines]').append(line);
	fillOptions($('[data-food-select]', line), catalogs.foods, (item) => `${item.name} (${item.unit})`);
}

function openRequestDialog() {
	$('[data-request-lines]').replaceChildren();
	foodLineCount = 0;
	addRequestLine();
	openDialog($('[data-request-dialog]'));
}

async function loadCatalogs() {
	try {
		catalogs = await api('/catalogs');
		updateCatalogOptions();
	} catch (error) {
		showError(error);
	}
}

function renderTrace(trace) {
	$('[data-trace-content]').innerHTML = `<div class="trace-flow">
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 21s-7.5-4.4-7.5-11a4.2 4.2 0 0 1 7.5-2.6A4.2 4.2 0 0 1 19.5 10c0 6.6-7.5 11-7.5 11Z" stroke="currentColor" stroke-width="1.8"></path></svg></span><div class="trace-step-copy"><span>Donante</span><strong>${escapeHtml(trace.donor.name)}</strong><small>${escapeHtml(trace.donor.email)} · Lote #${escapeHtml(trace.lot.id)}</small></div></div>
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m4 7 8-4 8 4-8 4-8-4Zm0 5 8 4 8-4m-16 5 8 4 8-4" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"></path></svg></span><div class="trace-step-copy"><span>Lote y alimento</span><strong>${escapeHtml(trace.food.name)} · ${numberFormatter.format(trace.output.quantity)} ${escapeHtml(trace.food.unit)}</strong><small>Recibido ${formatDate(trace.lot.received)} · Caduca ${formatDate(trace.lot.expiration)}</small></div></div>
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 20V8l7-4 7 4v12M3 20h18M9 20v-6h6v6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"></path></svg></span><div class="trace-step-copy"><span>Organización beneficiaria</span><strong>${escapeHtml(trace.organization.name)}</strong><small>${escapeHtml(trace.organization.zone)} · Solicitud #${escapeHtml(trace.request.folio)}</small></div></div>
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 12.5 9.5 17 19 7" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path></svg></span><div class="trace-step-copy"><span>Salida registrada</span><strong>${formatDateTime(trace.output.date)}</strong><small>Movimiento #${escapeHtml(trace.output.id)} · Folio #${escapeHtml(trace.request.folio)}</small></div></div>
	</div>`;
	openDialog($('[data-trace-dialog]'));
}

function setToday() {
	const now = new Date();
	$('[data-today]').textContent = new Intl.DateTimeFormat('es-MX', { day: 'numeric', month: 'short', year: 'numeric' }).format(now).toUpperCase();
	const inputDate = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
	$$('[data-today-value]').forEach((input) => {
		input.value = inputDate;
		input.max = inputDate;
	});
}

document.addEventListener('click', async (event) => {
	const target = event.target instanceof Element ? event.target : null;
	if (!target) return;

	if (target.closest('[data-primary-action]')) {
		if (currentUser.role === 'warehouse') openDialog($('[data-lot-dialog]'));
		if (currentUser.role === 'representative') openRequestDialog();
		if (currentUser.role === 'admin') openDialog($('[data-lot-dialog]'));
	}
	if (target.closest('[data-admin-request]')) openRequestDialog();
	if (target.closest('[data-admin-catalog]')) {
		$('[data-catalog-form]').reset();
		updateCatalogFields();
		openDialog($('[data-catalog-dialog]'));
	}
	if (target.closest('[data-open-users]')) {
		$('[data-user-form]').reset();
		updateUserOrganizationField();
		updateCatalogOptions();
		await loadUsers();
		openDialog($('[data-users-dialog]'));
	}
	if (target.closest('[data-logout]')) {
		try {
			await api('/auth/logout', { method: 'POST', body: '{}' });
		} catch (error) {
			showError(error);
		}
		showLogin();
	}
	if (target.closest('[data-refresh]')) {
		await loadDashboard();
		showToast('La información está actualizada.');
	}
	if (target.closest('[data-dismiss-notice]')) target.closest('.demo-notice').remove();
	if (target.closest('[data-close-dialog]')) target.closest('dialog').close();
	if (target.closest('[data-add-line]')) addRequestLine();
	if (target.closest('[data-remove-line]')) target.closest('[data-request-line]').remove();
	if (target.closest('[data-scroll]')) document.getElementById(target.closest('[data-scroll]').dataset.scroll)?.scrollIntoView({ behavior: 'smooth' });

	const fulfillButton = target.closest('[data-fulfill]');
	if (fulfillButton) {
		fulfillButton.disabled = true;
		try {
			const result = await api(`/requests/${fulfillButton.dataset.fulfill}/fulfill`, { method: 'POST', body: '{}' });
			showToast(`Solicitud surtida. ${result.outputs.length} lote(s) asignado(s) por caducidad.`);
			await loadDashboard();
		} catch (error) {
			showError(error);
			fulfillButton.disabled = false;
		}
	}

	const traceButton = target.closest('[data-trace]');
	if (traceButton) {
		try {
			const trace = await api(`/trace/${traceButton.dataset.trace}`);
			renderTrace(trace);
		} catch (error) {
			showError(error);
		}
	}
});

$('[data-login-form]').addEventListener('submit', async (event) => {
	event.preventDefault();
	const form = event.currentTarget;
	if (!validateForm(form)) return;
	const values = Object.fromEntries(new FormData(form));
	const submit = $('button[type="submit"]', form);
	submit.disabled = true;
	try {
		const result = await api('/auth/login', {
			method: 'POST',
			body: JSON.stringify({ username: values.username.trim(), password: values.password }),
		});
		csrfToken = result.csrf_token;
		setAuthenticatedUser(result.user);
		await loadCatalogs();
		form.reset();
	} catch (error) {
		showError(error);
	} finally {
		submit.disabled = false;
	}
});

$$('[data-lot-form]').forEach((form) => form.addEventListener('submit', async (event) => {
	event.preventDefault();
	if (!validateForm(form)) return;
	const values = Object.fromEntries(new FormData(form));
	const submit = $('button[type="submit"]', form);
	submit.disabled = true;
	try {
		await api('/lots', {
			method: 'POST',
			body: JSON.stringify({
				donor_id: Number(values.donor_id),
				food_id: Number(values.food_id),
				received: values.received,
				expiration: values.expiration,
				quantity: Number(values.quantity),
			}),
		});
		form.reset();
		setToday();
		$('[data-lot-dialog]').close();
		showToast('El lote se registró correctamente.');
		await loadDashboard();
	} catch (error) {
		showError(error);
	} finally {
		submit.disabled = false;
	}
}));

$('[data-request-form]').addEventListener('submit', async (event) => {
	event.preventDefault();
	const form = event.currentTarget;
	if (!validateForm(form)) return;
	const items = $$('[data-request-line]', form).map((line) => ({
		food_id: Number($('select', line).value),
		quantity: Number($('input', line).value),
	}));
	const submit = $('button[type="submit"]', form);
	submit.disabled = true;
	try {
		const body = { items };
		if (currentUser.role === 'admin') {
			body.organization_id = Number($('[data-organization-options]').value);
		}
		await api('/requests', {
			method: 'POST',
			body: JSON.stringify(body),
		});
		form.reset();
		$('[data-request-dialog]').close();
		showToast('La solicitud quedó registrada con su folio.');
		await loadDashboard();
	} catch (error) {
		showError(error);
	} finally {
		submit.disabled = false;
	}
});

$('[data-catalog-resource]').addEventListener('change', updateCatalogFields);
$('[data-catalog-form]').addEventListener('submit', async (event) => {
	event.preventDefault();
	const form = event.currentTarget;
	if (!validateForm(form)) return;
	const values = new FormData(form);
	const resource = String(values.get('resource'));
	const body = { name: String(values.get('name')).trim() };
	if (resource === 'foods') body.unit = String(values.get('unit')).trim();
	if (resource === 'donors') body.email = String(values.get('email')).trim();
	if (resource === 'organizations') body.zone = String(values.get('zone')).trim();
	const submit = $('button[type="submit"]', form);
	submit.disabled = true;
	try {
		await api(`/catalogs/${resource}`, { method: 'POST', body: JSON.stringify(body) });
		form.reset();
		updateCatalogFields();
		$('[data-catalog-dialog]').close();
		showToast('El catálogo se actualizó correctamente.');
		await loadCatalogs();
		await loadDashboard();
	} catch (error) {
		showError(error);
	} finally {
		submit.disabled = false;
	}
});

$('[data-user-role]').addEventListener('change', updateUserOrganizationField);
$('[data-user-form]').addEventListener('submit', async (event) => {
	event.preventDefault();
	const form = event.currentTarget;
	if (!validateForm(form)) return;
	const values = Object.fromEntries(new FormData(form));
	const submit = $('button[type="submit"]', form);
	submit.disabled = true;
	try {
		await api('/users', {
			method: 'POST',
			body: JSON.stringify({
				username: values.username.trim(),
				name: values.name.trim(),
				password: values.password,
				role: values.role,
				organization_id: values.role === 'representative' ? Number(values.organization_id) : null,
			}),
		});
		form.reset();
		updateUserOrganizationField();
		showToast('La cuenta se creó con el rol asignado.');
		await loadUsers();
	} catch (error) {
		showError(error);
	} finally {
		submit.disabled = false;
	}
});

$$('[data-nav]').forEach((link) => link.addEventListener('click', () => {
	$$('[data-nav]').forEach((item) => item.classList.toggle('is-active', item === link));
}));

document.addEventListener('click', (event) => {
	const target = event.target instanceof Element ? event.target : null;
	if (target?.closest('[data-error-dismiss]')) $('[data-error-dialog]').close();
});

window.addEventListener('error', () => {
	showError('Ocurrió un error inesperado en la página. Recarga e inténtalo de nuevo.', 'Error inesperado');
});

window.addEventListener('unhandledrejection', (event) => {
	const message = event.reason instanceof Error
		? event.reason.message
		: 'Ocurrió un error inesperado al procesar la solicitud.';
	showError(message, 'Error inesperado');
});

setToday();
updateCatalogFields();
updateUserOrganizationField();
openAuthenticatedSession();
