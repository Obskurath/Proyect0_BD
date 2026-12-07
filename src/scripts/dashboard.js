const API_BASE = import.meta.env.PUBLIC_API_URL || 'http://localhost:5017/api';
const roleDetails = {
	warehouse: { label: 'Almacenista', action: 'Registrar entrada', description: 'Puedes registrar donaciones, revisar el inventario y surtir solicitudes.' },
	representative: { label: 'Representante', action: 'Nueva solicitud', description: 'Puedes crear solicitudes y consultar únicamente el historial de tu organización.' },
	admin: { label: 'Administrador', action: 'Registrar entrada', description: 'Tienes acceso completo: administra cuentas y catálogos, registra lotes, crea solicitudes y surte pedidos.' },
};
let currentUser = null;
let csrfToken = '';
let appMode = 'real';
let catalogs = { foods: [], donors: [], organizations: [] };
let foodLineCount = 0;
let fullLots = [];
let fullLotFilter = 'all';
let availableStockByFood = new Map();

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const dateFormatter = new Intl.DateTimeFormat('es-MX', { day: '2-digit', month: 'short', year: 'numeric' });
const numberFormatter = new Intl.NumberFormat('es-MX');
const requestStockLabels = {
	insufficient: 'Inventario insuficiente',
	low: 'Inventario poco disponible',
	sufficient: 'Inventario suficiente',
	unknown: 'Disponibilidad no disponible',
	neutral: 'Solicitud confirmada',
};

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

function formatUnit(unit, quantity = 1) {
	const normalized = String(unit ?? '').trim().toLocaleLowerCase('es-MX');
	const singular = Number(quantity) === 1;
	if (['pieza', 'piezas', 'pieza(s)'].includes(normalized)) return singular ? 'pieza' : 'piezas';
	if (['caja', 'cajas', 'caja(s)'].includes(normalized)) return singular ? 'caja' : 'cajas';
	return String(unit ?? '');
}

function requestStockStatus(foodId, requestedQuantity) {
	if (!['warehouse', 'admin'].includes(currentUser?.role)) return 'unknown';
	const available = availableStockByFood.get(Number(foodId));
	if (available === undefined) return 'unknown';
	if (available < requestedQuantity) return 'insufficient';
	return available < requestedQuantity * 1.5 ? 'low' : 'sufficient';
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
	if (status === 401 && appMode === 'real') {
		showLoginScreen('Tu sesión terminó. Inicia sesión nuevamente.');
		return;
	}
	const titles = {
		INVALID_INPUT: 'Revisa los datos',
		CSRF_TOKEN_INVALID: 'La sesión necesita renovarse',
		ROLE_FORBIDDEN: 'No tienes permiso para esta acción',
		USER_ALREADY_EXISTS: 'El usuario ya existe',
		DATABASE_CONSTRAINT: 'No se pudo guardar el registro',
		DATABASE_ERROR: 'Error al guardar los datos',
		INSUFFICIENT_STOCK: 'Inventario insuficiente',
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

function showLoginScreen(message = '') {
	currentUser = null;
	$('[data-app-shell]').hidden = true;
	$('[data-login-screen]').hidden = false;
	$('[data-login-error]').textContent = message;
	$('[data-login-error]').hidden = !message;
	$('[data-login-form] [name="password"]').value = '';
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
				...(method !== 'GET' ? { 'X-CSRF-Token': csrfToken } : {}),
				...options.headers,
			},
		});
	} catch {
		throw new ApiError(`No se pudo conectar con Flask (${API_BASE}). Comprueba que el backend esté iniciado.`, 'NETWORK_ERROR');
	}

	const result = await response.json().catch(() => ({}));
	if (!response.ok) {
		throw new ApiError(
			result.error || `La solicitud no se completó (código ${response.status}). Revisa los datos y vuelve a intentarlo.`,
			result.code || '',
			response.status,
		);
	}
	return result;
}

function setCurrentUser(user) {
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
	$('[data-role-select]').value = user.role;
	$('[data-role-organization]').value = String(user.organization_id || '');
	$('[data-logout]').hidden = appMode === 'demo';
	updateRoleOrganizationField();
	if (user.role === 'admin') loadUsers();
}

function fillOptions(select, items, labelFor, placeholder = 'Selecciona una opción') {
	select.innerHTML = `<option value="">${escapeHtml(placeholder)}</option>${items.map((item) =>
		`<option value="${item.id}">${escapeHtml(labelFor(item))}</option>`,
	).join('')}`;
}

function updateCatalogOptions() {
	fillOptions($('[data-food-options]'), catalogs.foods, (item) => `${item.name} (${formatUnit(item.unit)})`);
	fillOptions($('[data-donor-options]'), catalogs.donors, (item) => item.name);
	const organizationSelect = $('[data-organization-options]');
	fillOptions(organizationSelect, catalogs.organizations, (item) => `${item.name} · ${item.zone}`);
	const organizationHint = $('[data-organization-hint]');
	if (currentUser?.role === 'representative') {
		organizationSelect.value = String(currentUser.organization_id);
		organizationSelect.disabled = true;
		const organization = catalogs.organizations.find(
			(item) => Number(item.id) === Number(currentUser.organization_id),
		);
		organizationHint.textContent = organization
			? `Se usará la organización asignada a tu perfil: ${organization.name}.`
			: 'Tu perfil no tiene una organización disponible.';
		organizationHint.hidden = false;
	} else {
		organizationSelect.disabled = false;
		organizationHint.hidden = true;
	}
	const userOrganizationSelect = $('[data-user-organization]');
	fillOptions(userOrganizationSelect, catalogs.organizations, (item) => `${item.name} · ${item.zone}`);
	const roleOrganizationSelect = $('[data-role-organization]');
	fillOptions(roleOrganizationSelect, catalogs.organizations, (item) => `${item.name} · ${item.zone}`);
	if (currentUser?.role === 'representative') {
		roleOrganizationSelect.value = String(currentUser.organization_id);
	}
	$$('[data-food-select]').forEach((select) => {
		const previous = select.value;
		fillOptions(select, catalogs.foods, (item) => `${item.name} (${formatUnit(item.unit)})`);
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

function updateRoleOrganizationField() {
	const isRepresentative = $('[data-role-select]').value === 'representative';
	$('[data-role-organization-field]').hidden = !isRepresentative;
	$('[data-role-organization]').required = isRepresentative;
}

function stockStatus(lot) {
	if (lot.expiration_status === 'expired') return ['Vencido · No surtible', 'status-expired'];
	return ['Vigente', 'status-ready'];
}

function renderLots(lots, tbody = $('#lots-body'), emptyMessage = 'No hay lotes vigentes disponibles.') {
	if (!lots.length) {
		tbody.innerHTML = `<tr><td colspan="5"><div class="empty-inline">${emptyMessage}</div></td></tr>`;
		return;
	}
	const lotIcon = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m4 7 8-4 8 4-8 4-8-4Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"></path><path d="M4 7v10l8 4 8-4V7m-8 4v10" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"></path></svg>';
	tbody.innerHTML = lots.map((lot) => {
		const [status, statusClass] = stockStatus(lot);
		const expiredClass = lot.expiration_status === 'expired' ? ' class="lot-expired"' : '';
		return `<tr${expiredClass}>
			<td data-label="Alimento / lote"><div class="food-cell"><span class="food-thumb" aria-hidden="true">${lotIcon}</span><span class="food-copy"><strong>${escapeHtml(lot.food)}</strong><small>Lote #${escapeHtml(lot.id)} · Recibido ${formatDate(lot.received)}</small></span></div></td>
			<td class="donor-cell" data-label="Donante">${escapeHtml(lot.donor)}</td>
			<td class="quantity-cell" data-label="Existencia">${numberFormatter.format(lot.quantity)}<small>${escapeHtml(formatUnit(lot.unit, lot.quantity))}</small></td>
			<td class="date-cell" data-label="Caducidad">${formatDate(lot.expiration)}</td>
			<td data-label="Estado"><span class="status-badge ${statusClass}">${status}</span></td>
		</tr>`;
	}).join('');
}

function updateLotFilterControls() {
	const counts = {
		all: fullLots.length,
		expired: fullLots.filter((lot) => lot.expiration_status === 'expired').length,
		available: fullLots.filter((lot) => lot.expiration_status !== 'expired').length,
	};
	$$('[data-lot-filter]').forEach((button) => {
		const selected = button.dataset.lotFilter === fullLotFilter;
		button.classList.toggle('is-active', selected);
		button.setAttribute('aria-pressed', String(selected));
		$('[data-lot-filter-count]', button).textContent = numberFormatter.format(counts[button.dataset.lotFilter]);
	});
}

function renderFilteredLots() {
	const visibleLots = fullLotFilter === 'all'
		? fullLots
		: fullLots.filter((lot) => lot.expiration_status === fullLotFilter);
	const emptyMessages = {
		all: 'No hay lotes registrados.',
		expired: 'No hay lotes vencidos para mostrar.',
		available: 'No hay lotes vigentes disponibles.',
	};
	renderLots(visibleLots, $('[data-full-lots-body]'), emptyMessages[fullLotFilter]);
}

function renderRequests(requests, tbody = $('#requests-body')) {
	if (!requests.length) {
		tbody.innerHTML = '<tr><td colspan="6"><div class="empty-inline">No hay solicitudes para mostrar.</div></td></tr>';
		return;
	}
	tbody.innerHTML = requests.map((request) => {
		const pending = request.status === 'Pendiente';
		const items = Array.isArray(request.items) ? request.items : [];
		const requestedByFood = new Map();
		items.forEach((item) => {
			const foodId = Number(item.food_id);
			requestedByFood.set(foodId, (requestedByFood.get(foodId) || 0) + Number(item.quantity));
		});
		const requestedItems = items.length
			? `<ul class="request-item-list">${items.map((item) => {
				const requestedQuantity = requestedByFood.get(Number(item.food_id)) || Number(item.quantity);
				const stockState = pending ? requestStockStatus(item.food_id, requestedQuantity) : 'neutral';
				const stateLabel = requestStockLabels[stockState];
				const className = `stock-${stockState}`;
				const quantityLabel = `${numberFormatter.format(item.quantity)} ${formatUnit(item.unit, item.quantity)}`;
				return `<li class="${className}" title="${stateLabel}"><span>${escapeHtml(item.food)}</span><strong aria-label="${escapeHtml(`${quantityLabel}: ${stateLabel}`)}">${numberFormatter.format(item.quantity)} ${escapeHtml(formatUnit(item.unit, item.quantity))}</strong></li>`;
			}).join('')}</ul>`
			: '<span class="request-items-empty">Sin alimentos registrados</span>';
		const action = ['warehouse', 'admin'].includes(currentUser?.role) && pending
			? `<button class="row-action" type="button" data-fulfill="${request.id}">Surtir</button>`
			: '';
		return `<tr>
			<td class="request-folio" data-label="Folio">#${escapeHtml(request.folio)}</td>
			<td data-label="Organización"><span class="org-cell"><span class="org-avatar">${escapeHtml(request.organization.slice(0, 1).toUpperCase())}</span>${escapeHtml(request.organization)}</span></td>
			<td class="date-cell" data-label="Fecha">${formatDate(request.date)}</td>
			<td class="request-items-cell" data-label="Alimentos y cantidades">${requestedItems}</td>
			<td data-label="Estado"><span class="status-badge ${pending ? 'status-pending' : 'status-confirmed'}">${escapeHtml(request.status)}</span></td>
			<td data-label="Acción">${action}</td>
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
			<div class="food-stock-head"><span>${escapeHtml(item.name)}</span><span>${numberFormatter.format(item.quantity)} ${escapeHtml(formatUnit(item.unit, item.quantity))}</span></div>
			<div class="stock-track"><div class="stock-fill fill-${index % 4}" style="width:${Math.max(3, (item.quantity / maximum) * 100)}%"></div></div>
		</div>`,
	).join('');
	$('#food-stock-total').textContent = `${numberFormatter.format(items.reduce((total, item) => total + item.quantity, 0))} en total`;
}

function renderActivity(movements, container = $('#activity-list'), limit = 4) {
	if (!movements.length) {
		container.innerHTML = '<div class="empty-inline">Aún no hay salidas registradas.</div>';
		return;
	}
	container.innerHTML = movements.slice(0, limit).map((movement) =>
		`<div class="activity-item">
			<span class="activity-icon">↗</span>
			<div class="activity-copy"><strong>${escapeHtml(movement.food)} → ${escapeHtml(movement.organization)}</strong><span>${formatDateTime(movement.date)} · Lote #${escapeHtml(movement.lot_id)}</span></div>
			<span class="activity-qty">−${numberFormatter.format(movement.quantity)} ${escapeHtml(formatUnit(movement.unit, movement.quantity))}</span>
			<button class="trace-action" type="button" data-trace="${movement.id}">Ver</button>
		</div>`,
	).join('');
}

function renderDashboard(data) {
	availableStockByFood = new Map(
		data.stock_by_food.map((item) => [Number(item.id), Number(item.quantity)]),
	);
	$('#stat-units').textContent = numberFormatter.format(data.stats.available_units);
	$('#stat-lots').textContent = numberFormatter.format(data.stats.available_lots);
	$('#stat-pending').textContent = numberFormatter.format(data.stats.pending_requests);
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

async function loadFullLots() {
	try {
		const { lots } = await api('/lots?full=1');
		fullLots = lots;
		updateLotFilterControls();
		renderFilteredLots();
	} catch (error) {
		showError(error);
	}
}

async function openFullLots() {
	const tbody = $('[data-full-lots-body]');
	tbody.innerHTML = '<tr><td colspan="5"><div class="table-loading"><span class="spinner"></span> Cargando inventario…</div></td></tr>';
	fullLots = [];
	fullLotFilter = 'all';
	updateLotFilterControls();
	openDialog($('[data-lots-list-dialog]'));
	await loadFullLots();
}

async function loadFullRequests() {
	try {
		const { requests } = await api('/requests?full=1');
		renderRequests(requests, $('[data-full-requests-body]'));
	} catch (error) {
		showError(error);
	}
}

async function openFullRequests() {
	const tbody = $('[data-full-requests-body]');
	tbody.innerHTML = '<tr><td colspan="6"><div class="table-loading"><span class="spinner"></span> Cargando solicitudes…</div></td></tr>';
	openDialog($('[data-requests-list-dialog]'));
	await loadFullRequests();
}

async function loadFullMovements() {
	try {
		const { movements } = await api('/movements?full=1');
		renderActivity(movements, $('[data-full-movements-body]'), movements.length);
	} catch (error) {
		showError(error);
	}
}

async function openFullMovements() {
	$('[data-full-movements-body]').innerHTML = '<div class="empty-inline">Cargando movimientos…</div>';
	openDialog($('[data-movements-list-dialog]'));
	await loadFullMovements();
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

async function initializeSession() {
	let result;
	try {
		result = await api('/auth/me');
	} catch (error) {
		showLoginScreen(error.message);
		return;
	}
	csrfToken = result.csrf_token;
	appMode = result.mode;
	$$('[data-demo-only]').forEach((element) => { element.hidden = appMode !== 'demo'; });
	if (!result.user) {
		showLoginScreen();
		return;
	}
	$('[data-login-screen]').hidden = true;
	$('[data-app-shell]').hidden = false;
	setCurrentUser(result.user);
	try {
		await loadCatalogs();
		await loadDashboard();
	} catch (error) {
		showError(error);
	}
}

function openDialog(dialog) {
	if (!dialog.open) dialog.showModal();
}

function addRequestLine() {
	const id = ++foodLineCount;
	const line = document.createElement('div');
	line.className = 'request-line';
	line.dataset.requestLine = '';
	line.innerHTML = `<label class="form-field">Alimento<select name="food-${id}" required data-food-select></select></label>
		<label class="form-field">Cantidad<input name="quantity-${id}" type="number" min="1" max="9999" step="1" placeholder="1–9,999" required /></label>
		<button class="remove-line" type="button" aria-label="Quitar alimento" data-remove-line>−</button>`;
	$('[data-request-lines]').append(line);
	fillOptions($('[data-food-select]', line), catalogs.foods, (item) => `${item.name} (${formatUnit(item.unit)})`);
}

async function openRequestDialog() {
	try {
		await loadCatalogs();
		if (!catalogs.foods.length) {
			throw new ApiError('No hay alimentos en el catálogo. Agrégalos antes de capturar una solicitud.', 'CATALOG_EMPTY');
		}
		if (!catalogs.organizations.length) {
			throw new ApiError('No hay organizaciones disponibles para la solicitud.', 'CATALOG_EMPTY');
		}
		if (
			currentUser.role === 'representative'
			&& !catalogs.organizations.some(
				(item) => Number(item.id) === Number(currentUser.organization_id),
			)
		) {
			throw new ApiError('El perfil de representante no tiene una organización asignada disponible.', 'ORGANIZATION_NOT_ASSIGNED');
		}
		$('[data-request-lines]').replaceChildren();
		foodLineCount = 0;
		addRequestLine();
		updateCatalogOptions();
		openDialog($('[data-request-dialog]'));
	} catch (error) {
		showError(error);
	}
}

async function loadCatalogs() {
	catalogs = await api('/catalogs');
	updateCatalogOptions();
}

function renderTrace(trace) {
	$('[data-trace-content]').innerHTML = `<div class="trace-flow">
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 21s-7.5-4.4-7.5-11a4.2 4.2 0 0 1 7.5-2.6A4.2 4.2 0 0 1 19.5 10c0 6.6-7.5 11-7.5 11Z" stroke="currentColor" stroke-width="1.8"></path></svg></span><div class="trace-step-copy"><span>Donante</span><strong>${escapeHtml(trace.donor.name)}</strong><small>${escapeHtml(trace.donor.email)} · Lote #${escapeHtml(trace.lot.id)}</small></div></div>
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m4 7 8-4 8 4-8 4-8-4Zm0 5 8 4 8-4m-16 5 8 4 8-4" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"></path></svg></span><div class="trace-step-copy"><span>Lote y alimento</span><strong>${escapeHtml(trace.food.name)} · ${numberFormatter.format(trace.output.quantity)} ${escapeHtml(formatUnit(trace.food.unit, trace.output.quantity))}</strong><small>Recibido ${formatDate(trace.lot.received)} · Caduca ${formatDate(trace.lot.expiration)}</small></div></div>
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 20V8l7-4 7 4v12M3 20h18M9 20v-6h6v6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"></path></svg></span><div class="trace-step-copy"><span>Organización beneficiaria</span><strong>${escapeHtml(trace.organization.name)}</strong><small>${escapeHtml(trace.organization.zone)} · Solicitud #${escapeHtml(trace.request.folio)}</small></div></div>
		<div class="trace-step"><span class="trace-step-mark"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M5 12.5 9.5 17 19 7" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path></svg></span><div class="trace-step-copy"><span>Salida registrada</span><strong>${formatDateTime(trace.output.date)}</strong><small>Movimiento #${escapeHtml(trace.output.id)} · Folio #${escapeHtml(trace.request.folio)}</small></div></div>
	</div>`;
	openDialog($('[data-trace-dialog]'));
}

function setToday() {
	const now = new Date();
	$('[data-weekday]').textContent = `${new Intl.DateTimeFormat('es-MX', { weekday: 'long' }).format(now).toUpperCase()},`;
	$('[data-today]').textContent = new Intl.DateTimeFormat('es-MX', { day: 'numeric', month: 'short', year: 'numeric' }).format(now).toUpperCase();
	const inputDate = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
	$$('[data-today-value]').forEach((input) => {
		input.value = inputDate;
	});
}

document.addEventListener('click', async (event) => {
	const target = event.target instanceof Element ? event.target : null;
	if (!target) return;

	if (target.closest('[data-logout]')) {
		const button = target.closest('[data-logout]');
		button.disabled = true;
		try {
			const result = await api('/auth/logout', { method: 'POST', body: '{}' });
			csrfToken = result.csrf_token;
			$('[data-login-form]').reset();
			showLoginScreen();
			$('[data-login-form] [name="username"]').focus();
		} catch (error) {
			showError(error);
		} finally {
			button.disabled = false;
		}
	}

	if (target.closest('[data-primary-action]')) {
		if (currentUser.role === 'warehouse') openDialog($('[data-lot-dialog]'));
		if (currentUser.role === 'representative') await openRequestDialog();
		if (currentUser.role === 'admin') openDialog($('[data-lot-dialog]'));
	}
	if (target.closest('[data-open-lots]')) await openFullLots();
	if (target.closest('[data-open-requests]')) await openFullRequests();
	if (target.closest('[data-open-movements]')) await openFullMovements();
	const lotFilterButton = target.closest('[data-lot-filter]');
	if (lotFilterButton) {
		fullLotFilter = lotFilterButton.dataset.lotFilter;
		updateLotFilterControls();
		renderFilteredLots();
	}
	if (target.closest('[data-admin-request]')) await openRequestDialog();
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
	if (target.closest('[data-change-role]')) {
		$('[data-role-select]').value = currentUser.role;
		$('[data-role-organization]').value = String(currentUser.organization_id || '');
		updateRoleOrganizationField();
		openDialog($('[data-role-dialog]'));
	}
	if (target.closest('[data-refresh]')) {
		await loadDashboard();
		showToast('La información está actualizada.');
	}
	if (target.closest('[data-dismiss-notice]')) target.closest('.demo-notice').remove();
	if (target.closest('[data-close-dialog]')) target.closest('dialog').close();
	if (target.closest('[data-add-line]')) addRequestLine();
	if (target.closest('[data-remove-line]')) target.closest('[data-request-line]').remove();
	const fulfillButton = target.closest('[data-fulfill]');
	if (fulfillButton) {
		fulfillButton.disabled = true;
		try {
			const result = await api(`/requests/${fulfillButton.dataset.fulfill}/fulfill`, { method: 'POST', body: '{}' });
			showToast(`Solicitud surtida. ${result.outputs.length} lote(s) asignado(s) por caducidad.`);
			await loadDashboard();
			if ($('[data-requests-list-dialog]').open) await loadFullRequests();
			if ($('[data-movements-list-dialog]').open) await loadFullMovements();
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

$('[data-role-select]').addEventListener('change', updateRoleOrganizationField);
$('[data-login-form]').addEventListener('submit', async (event) => {
	event.preventDefault();
	const form = event.currentTarget;
	if (!validateForm(form)) return;
	const values = Object.fromEntries(new FormData(form));
	const submit = $('button[type="submit"]', form);
	submit.disabled = true;
	$('[data-login-error]').hidden = true;
	try {
		const result = await api('/auth/login', {
			method: 'POST',
			body: JSON.stringify({ username: values.username.trim(), password: values.password }),
		});
		appMode = 'real';
		csrfToken = result.csrf_token;
		form.reset();
		$('[data-login-screen]').hidden = true;
		$('[data-app-shell]').hidden = false;
		setCurrentUser(result.user);
		await loadCatalogs();
		await loadDashboard();
	} catch (error) {
		$('[data-login-error]').textContent = error.message;
		$('[data-login-error]').hidden = false;
		$('[data-login-form] [name="password"]').value = '';
	} finally {
		submit.disabled = false;
	}
});

$('[data-role-form]').addEventListener('submit', async (event) => {
	event.preventDefault();
	const form = event.currentTarget;
	if (!validateForm(form)) return;
	const role = $('[data-role-select]').value;
	const body = { role };
	if (role === 'representative') {
		body.organization_id = Number($('[data-role-organization]').value);
	}
	const submit = $('button[type="submit"]', form);
	submit.disabled = true;
	try {
		const result = await api('/auth/role', {
			method: 'POST',
			body: JSON.stringify(body),
		});
		setCurrentUser(result.user);
		$('[data-role-dialog]').close();
		await loadCatalogs();
		await loadDashboard();
		showToast('El rol de prueba cambió correctamente.');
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
		if (
			currentUser.role === 'representative'
			&& Number($('[data-organization-options]').value) !== Number(currentUser.organization_id)
		) {
			throw new ApiError('No se pudo determinar la organización asignada a tu perfil. Cambia o revisa el rol antes de continuar.', 'ORGANIZATION_NOT_ASSIGNED');
		}
		const body = { items };
		if (currentUser.role === 'admin') {
			body.organization_id = Number($('[data-organization-options]').value);
		}
		const created = await api('/requests', {
			method: 'POST',
			body: JSON.stringify(body),
		});
		if (!created.id || !created.folio) {
			throw new ApiError('El servidor no confirmó el folio de la solicitud.', 'REQUEST_CONFIRMATION_MISSING');
		}
		if (
			currentUser.role === 'representative'
			&& Number(created.organization_id) !== Number(currentUser.organization_id)
		) {
			throw new ApiError(
				`El servidor guardó la solicitud ${created.folio} para una organización distinta a la asignada en esta sesión. No la vuelvas a capturar; revisa el rol y actualiza la página.`,
				'REQUEST_ORGANIZATION_MISMATCH',
			);
		}
		form.reset();
		updateCatalogOptions();
		$('[data-request-dialog]').close();
		let requests;
		try {
			({ requests } = await api('/requests?full=1'));
		} catch (error) {
			throw new ApiError(
				`La solicitud ${created.folio} se registró, pero no se pudo verificar en el historial: ${error.message}`,
				'REQUEST_VERIFICATION_FAILED',
			);
		}
		if (!requests.some((request) => String(request.folio) === String(created.folio))) {
			throw new ApiError(
				`El servidor creó la solicitud ${created.folio}, pero el historial consultado no la devuelve. No la vuelvas a capturar para evitar duplicados. Actualiza la página; si persiste, hay una diferencia entre la base u organización usada al guardar y la usada al consultar.`,
				'REQUEST_NOT_VISIBLE',
			);
		}
		try {
			renderDashboard(await api('/dashboard'));
		} catch (error) {
			throw new ApiError(
				`La solicitud ${created.folio} está en el historial, pero no se pudo actualizar el panel: ${error.message}`,
				'REQUEST_DASHBOARD_REFRESH_FAILED',
			);
		}
		showToast(`La solicitud ${created.folio} quedó registrada.`);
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
updateRoleOrganizationField();
initializeSession();
