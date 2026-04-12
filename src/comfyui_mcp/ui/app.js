/**
 * ComfyUI MCP — Admin UI Application
 *
 * Single-page app for managing dynamic MCP tools backed by ComfyUI workflows.
 */

// ── State ───────────────────────────────────────────────────────────────

const state = {
    tools: [],
    currentWorkflow: null,   // parsed workflow JSON
    exposedParams: [],       // list of ParameterMapping objects
    randomizedFields: [],    // list of {node_id, input_name} for random values
    editingToolId: null,     // null = creating new, string = editing existing
    currentStep: 1,
};

// ── API helpers ─────────────────────────────────────────────────────────

const API_KEY = ''; // Set via prompt if needed

function headers() {
    const h = { 'Content-Type': 'application/json' };
    if (API_KEY) h['X-API-Key'] = API_KEY;
    return h;
}

async function api(method, path, body = null) {
    const opts = { method, headers: headers() };
    if (body) opts.body = JSON.stringify(body);
    const resp = await fetch(path, opts);
    if (resp.status === 204) return null;
    if (!resp.ok) {
        const text = await resp.text();
        throw new Error(`${resp.status}: ${text}`);
    }
    return resp.json();
}

// ── DOM refs ────────────────────────────────────────────────────────────

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const els = {
    toolGrid: $('#tool-grid'),
    toolCount: $('#tool-count'),
    emptyState: $('#empty-state'),
    viewTools: $('#view-tools'),
    viewEditor: $('#view-editor'),
    editorTitle: $('#editor-title'),
    comfyuiStatus: $('#comfyui-status'),

    // Step 1
    uploadZone: $('#upload-zone'),
    fileInput: $('#file-input'),
    workflowJson: $('#workflow-json'),
    workflowPreview: $('#workflow-preview'),
    nodeList: $('#node-list'),
    btnStep1Next: $('#btn-step-1-next'),

    // Step 2
    toolName: $('#tool-name'),
    toolDescription: $('#tool-description'),
    outputType: $('#output-type'),
    outputDelivery: $('#output-delivery'),
    outputNode: $('#output-node'),
    btnStep2Next: $('#btn-step-2-next'),

    // Step 3
    paramNodeList: $('#param-node-list'),
    exposedSummary: $('#exposed-summary'),
    exposedParamsList: $('#exposed-params-list'),

    // Step 4
    reviewName: $('#review-name'),
    reviewDescription: $('#review-description'),
    reviewOutput: $('#review-output'),
    reviewDelivery: $('#review-delivery'),
    reviewNodes: $('#review-nodes'),
    reviewParams: $('#review-params'),
    toolEnabled: $('#tool-enabled'),

    // Modal
    modalOverlay: $('#modal-overlay'),
    modalText: $('#modal-text'),
    modalCancel: $('#modal-cancel'),
    modalConfirm: $('#modal-confirm'),
};

// ── Toast notifications ─────────────────────────────────────────────────

function toast(msg, type = 'info') {
    const container = $('#toast-container');
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = msg;
    container.appendChild(el);
    setTimeout(() => {
        el.style.animation = 'slideOut 0.3s ease forwards';
        setTimeout(() => el.remove(), 300);
    }, 3500);
}

// ── View navigation ─────────────────────────────────────────────────────

function showView(name) {
    $$('.view').forEach(v => v.classList.remove('active'));
    $(`#view-${name}`).classList.add('active');
}

function showStep(num) {
    state.currentStep = num;
    $$('.step-content').forEach(s => s.classList.remove('active'));
    $(`#step-${num}`).classList.add('active');
    $$('.steps-bar .step').forEach(s => {
        const sn = parseInt(s.dataset.step);
        s.classList.remove('active', 'completed');
        if (sn === num) s.classList.add('active');
        else if (sn < num) s.classList.add('completed');
    });
}

// ── ComfyUI health check ────────────────────────────────────────────────

async function checkComfyUIHealth() {
    try {
        const data = await api('GET', '/api/comfyui/health');
        const dot = els.comfyuiStatus.querySelector('.status-dot');
        const text = els.comfyuiStatus.querySelector('.status-text');
        if (data.status === 'ok') {
            dot.className = 'status-dot connected';
            text.textContent = 'ComfyUI Connected';
        } else {
            dot.className = 'status-dot disconnected';
            text.textContent = 'ComfyUI Offline';
        }
    } catch {
        const dot = els.comfyuiStatus.querySelector('.status-dot');
        const text = els.comfyuiStatus.querySelector('.status-text');
        dot.className = 'status-dot disconnected';
        text.textContent = 'Status Unknown';
    }
}

// ── Tool list rendering ─────────────────────────────────────────────────

async function loadTools() {
    try {
        state.tools = await api('GET', '/api/tools');
    } catch (e) {
        toast('Failed to load tools: ' + e.message, 'error');
        state.tools = [];
    }
    renderToolList();
}

function renderToolList() {
    const tools = state.tools;
    els.toolCount.textContent = `${tools.length} tool${tools.length !== 1 ? 's' : ''} configured`;
    els.emptyState.style.display = tools.length === 0 ? 'block' : 'none';
    els.toolGrid.style.display = tools.length > 0 ? 'grid' : 'none';

    els.toolGrid.innerHTML = tools.map(t => {
        const outputBadge = {
            image: '<span class="badge badge-image">🖼️ Image</span>',
            audio: '<span class="badge badge-audio">🎵 Audio</span>',
            video: '<span class="badge badge-video">🎬 Video</span>',
            file:  '<span class="badge badge-file">📄 File</span>',
        }[t.output?.type || 'image'];

        let deliveryBadge;
        if (t.output?.delivery === 'url') {
            deliveryBadge = '<span class="badge badge-url">URL</span>';
        } else if (t.output?.delivery === 'path') {
            deliveryBadge = '<span class="badge badge-path">Path</span>';
        } else {
            deliveryBadge = '<span class="badge badge-binary">Binary</span>';
        }

        const paramCount = t.parameters?.length || 0;

        return `
            <div class="tool-card ${t.enabled ? '' : 'disabled'}" data-id="${t.id}">
                <div class="tool-card-header">
                    <span class="tool-card-name">${esc(t.name)}</span>
                    <label class="toggle" title="Enable/Disable">
                        <input type="checkbox" ${t.enabled ? 'checked' : ''} data-toggle-id="${t.id}">
                        <span class="toggle-slider"></span>
                    </label>
                </div>
                <div class="tool-card-desc">${esc(t.description)}</div>
                <div class="tool-card-meta">
                    ${outputBadge}
                    ${deliveryBadge}
                    <span class="badge badge-hidden">${paramCount} param${paramCount !== 1 ? 's' : ''}</span>
                </div>
                <div class="tool-card-actions">
                    <button class="btn btn-ghost btn-sm" data-edit-id="${t.id}">Edit</button>
                    <button class="btn btn-ghost btn-sm" style="color:var(--danger)" data-delete-id="${t.id}">Delete</button>
                </div>
            </div>
        `;
    }).join('');
}

function esc(str) {
    const d = document.createElement('div');
    d.textContent = str || '';
    return d.innerHTML;
}

// ── Event delegation for tool cards ─────────────────────────────────────

els.toolGrid.addEventListener('click', async (e) => {
    const toggleInput = e.target.closest('[data-toggle-id]');
    if (toggleInput) {
        e.stopPropagation();
        const id = toggleInput.dataset.toggleId;
        try {
            await api('POST', '/api/tools/toggle', { id });
            await loadTools();
            toast('Tool toggled', 'success');
        } catch (err) {
            toast('Toggle failed: ' + err.message, 'error');
            await loadTools();
        }
        return;
    }

    const editBtn = e.target.closest('[data-edit-id]');
    if (editBtn) {
        startEditTool(editBtn.dataset.editId);
        return;
    }

    const deleteBtn = e.target.closest('[data-delete-id]');
    if (deleteBtn) {
        confirmDeleteTool(deleteBtn.dataset.deleteId);
        return;
    }
});

// ── Delete confirmation ─────────────────────────────────────────────────

let pendingDeleteId = null;

function confirmDeleteTool(id) {
    const tool = state.tools.find(t => t.id === id);
    if (!tool) return;
    pendingDeleteId = id;
    els.modalText.textContent = `Are you sure you want to delete "${tool.name}"? This cannot be undone.`;
    els.modalOverlay.style.display = 'flex';
}

els.modalCancel.addEventListener('click', () => {
    els.modalOverlay.style.display = 'none';
    pendingDeleteId = null;
});

els.modalConfirm.addEventListener('click', async () => {
    if (!pendingDeleteId) return;
    try {
        await api('POST', '/api/tools/delete', { id: pendingDeleteId });
        toast('Tool deleted', 'success');
    } catch (err) {
        toast('Delete failed: ' + err.message, 'error');
    }
    els.modalOverlay.style.display = 'none';
    pendingDeleteId = null;
    await loadTools();
});

// ── New tool / Edit tool ────────────────────────────────────────────────

$('#btn-add-tool').addEventListener('click', () => startNewTool());

$('#btn-back').addEventListener('click', () => {
    showView('tools');
    resetEditor();
});

function startNewTool() {
    resetEditor();
    state.editingToolId = null;
    els.editorTitle.textContent = 'New Tool';
    showView('editor');
    showStep(1);
}

function startEditTool(id) {
    const tool = state.tools.find(t => t.id === id);
    if (!tool) return;
    resetEditor();
    state.editingToolId = id;
    els.editorTitle.textContent = 'Edit Tool';

    // Populate with existing data
    state.currentWorkflow = tool.workflow;
    els.workflowJson.value = JSON.stringify(tool.workflow, null, 2);
    renderWorkflowPreview(tool.workflow);
    els.btnStep1Next.disabled = false;

    els.toolName.value = tool.name;
    els.toolDescription.value = tool.description;
    els.outputType.value = tool.output?.type || 'image';
    els.outputDelivery.value = tool.output?.delivery || 'binary';
    els.outputNode.value = tool.output?.node_id || '';
    validateStep2();

    state.exposedParams = (tool.parameters || []).map(p => ({ ...p }));
    state.randomizedFields = (tool.randomized_fields || []).map(r => ({ ...r }));

    showView('editor');
    showStep(1);
}

function resetEditor() {
    state.currentWorkflow = null;
    state.exposedParams = [];
    state.randomizedFields = [];
    state.editingToolId = null;
    els.workflowJson.value = '';
    els.workflowPreview.style.display = 'none';
    els.nodeList.innerHTML = '';
    els.btnStep1Next.disabled = true;
    els.toolName.value = '';
    els.toolDescription.value = '';
    els.outputType.value = 'image';
    els.outputDelivery.value = 'binary';
    els.outputNode.value = '';
    els.btnStep2Next.disabled = true;
    els.paramNodeList.innerHTML = '';
    els.toolEnabled.checked = true;
}

// ── Step 1: Workflow loading ────────────────────────────────────────────

els.uploadZone.addEventListener('click', () => els.fileInput.click());
els.uploadZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    els.uploadZone.classList.add('dragover');
});
els.uploadZone.addEventListener('dragleave', () => {
    els.uploadZone.classList.remove('dragover');
});
els.uploadZone.addEventListener('drop', (e) => {
    e.preventDefault();
    els.uploadZone.classList.remove('dragover');
    const file = e.dataTransfer.files[0];
    if (file) readWorkflowFile(file);
});

els.fileInput.addEventListener('change', (e) => {
    const file = e.target.files[0];
    if (file) readWorkflowFile(file);
});

function readWorkflowFile(file) {
    const reader = new FileReader();
    reader.onload = (e) => {
        els.workflowJson.value = e.target.result;
        tryParseWorkflow();
    };
    reader.readAsText(file);
}

els.workflowJson.addEventListener('input', debounce(tryParseWorkflow, 500));

function tryParseWorkflow() {
    const raw = els.workflowJson.value.trim();
    if (!raw) {
        state.currentWorkflow = null;
        els.workflowPreview.style.display = 'none';
        els.btnStep1Next.disabled = true;
        return;
    }
    try {
        const wf = JSON.parse(raw);
        // Validate it looks like a ComfyUI API workflow
        if (typeof wf !== 'object' || Array.isArray(wf)) throw new Error('Not an object');
        const keys = Object.keys(wf);
        if (keys.length === 0) throw new Error('Empty workflow');
        // Check at least one node has class_type
        const hasClassType = keys.some(k => wf[k]?.class_type);
        if (!hasClassType) throw new Error('No nodes with class_type found');

        state.currentWorkflow = wf;
        renderWorkflowPreview(wf);
        els.btnStep1Next.disabled = false;
        toast('Workflow parsed successfully', 'success');
    } catch (err) {
        state.currentWorkflow = null;
        els.workflowPreview.style.display = 'none';
        els.btnStep1Next.disabled = true;
        toast('Invalid workflow JSON: ' + err.message, 'error');
    }
}

function renderWorkflowPreview(wf) {
    const nodes = Object.entries(wf).map(([id, node]) => ({
        id,
        classType: node.class_type || 'Unknown',
        title: node._meta?.title || '',
    }));

    els.nodeList.innerHTML = nodes.map(n => `
        <div class="node-item">
            <span class="node-id">${esc(n.id)}</span>
            <span class="node-type">${esc(n.classType)}</span>
            <span class="node-title">${esc(n.title)}</span>
        </div>
    `).join('');

    els.workflowPreview.style.display = 'block';
}

// ── Step 2: Metadata ────────────────────────────────────────────────────

els.toolName.addEventListener('input', validateStep2);
els.toolDescription.addEventListener('input', validateStep2);

function validateStep2() {
    const nameValid = /^[a-z0-9_]+$/.test(els.toolName.value.trim());
    const descValid = els.toolDescription.value.trim().length > 0;
    els.btnStep2Next.disabled = !(nameValid && descValid);
}

// ── Step 3: Parameter mapping ───────────────────────────────────────────

function renderParameterMapping() {
    const wf = state.currentWorkflow;
    if (!wf) return;

    const nodes = Object.entries(wf);
    els.paramNodeList.innerHTML = nodes.map(([nodeId, node]) => {
        const inputs = node.inputs || {};
        const classType = node.class_type || 'Unknown';
        const title = node._meta?.title || '';

        // Filter out link references (arrays like ["6", 0])
        const editableInputs = Object.entries(inputs)
            .filter(([key, val]) => !Array.isArray(val));

        if (editableInputs.length === 0) return '';

        const inputRows = editableInputs.map(([inputName, inputValue]) => {
            // Check if already exposed or randomized
            const existing = state.exposedParams.find(
                p => p.node_id === nodeId && p.input_name === inputName
            );
            const isExposed = !!existing;
            const isRandomized = state.randomizedFields.some(
                r => r.node_id === nodeId && r.input_name === inputName
            );
            const displayValue = typeof inputValue === 'string'
                ? (inputValue.length > 60 ? inputValue.substring(0, 60) + '…' : inputValue)
                : JSON.stringify(inputValue);

            let stateClass = '';
            if (isExposed) stateClass = 'exposed';
            else if (isRandomized) stateClass = 'randomized';

            return `
                <div class="param-input-row ${stateClass}"
                     data-node-id="${esc(nodeId)}"
                     data-input-name="${esc(inputName)}">
                    <span class="param-input-name">${esc(inputName)}</span>
                    <span class="param-input-value" title="${esc(String(inputValue))}">${isRandomized ? '🎲 Random each run' : esc(displayValue)}</span>
                    <button class="param-input-randomize-btn${isRandomized ? ' active' : ''}" title="Randomize value each run">
                        🎲
                    </button>
                    <button class="param-input-expose-btn">
                        ${isExposed ? 'Exposed ✓' : 'Expose'}
                    </button>
                </div>
                ${isExposed ? renderParamConfig(nodeId, inputName, existing, inputValue) : ''}
            `;
        }).join('');

        return `
            <div class="param-node expanded" data-node-id="${esc(nodeId)}">
                <div class="param-node-header">
                    <span class="node-id">${esc(nodeId)}</span>
                    <span class="node-type">${esc(classType)}${title ? ` — ${esc(title)}` : ''}</span>
                    <svg class="param-node-collapse" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <polyline points="6 9 12 15 18 9"/>
                    </svg>
                </div>
                <div class="param-node-inputs">
                    ${inputRows}
                </div>
            </div>
        `;
    }).filter(Boolean).join('');

    updateExposedSummary();
}

function renderParamConfig(nodeId, inputName, existing, originalValue) {
    const guessedType = guessParamType(originalValue);
    const paramName = existing?.name || inputName.replace(/[^a-z0-9_]/gi, '_').toLowerCase();
    const paramDesc = existing?.description || '';
    const paramType = existing?.type || guessedType;
    const paramRequired = existing?.required !== undefined ? existing.required : true;
    const paramDefault = existing?.default !== undefined ? existing.default : '';

    return `
        <div class="param-config" data-config-node="${esc(nodeId)}" data-config-input="${esc(inputName)}">
            <div class="form-group">
                <label>Parameter Name</label>
                <input type="text" class="form-input param-cfg-name" value="${esc(paramName)}" placeholder="parameter_name">
            </div>
            <div class="form-group">
                <label>Type</label>
                <select class="form-input param-cfg-type">
                    <option value="string" ${paramType === 'string' ? 'selected' : ''}>String</option>
                    <option value="integer" ${paramType === 'integer' ? 'selected' : ''}>Integer</option>
                    <option value="float" ${paramType === 'float' ? 'selected' : ''}>Float</option>
                    <option value="boolean" ${paramType === 'boolean' ? 'selected' : ''}>Boolean</option>
                    <option value="image" ${paramType === 'image' ? 'selected' : ''}>Image (base64)</option>
                </select>
            </div>
            <div class="form-group full-width">
                <label>Description</label>
                <input type="text" class="form-input param-cfg-desc" value="${esc(paramDesc)}" placeholder="Describe this parameter for the LLM...">
            </div>
            <div class="form-group">
                <label>Required</label>
                <select class="form-input param-cfg-required">
                    <option value="true" ${paramRequired ? 'selected' : ''}>Yes</option>
                    <option value="false" ${!paramRequired ? 'selected' : ''}>No</option>
                </select>
            </div>
            <div class="form-group">
                <label>Default Value</label>
                <input type="text" class="form-input param-cfg-default" value="${esc(String(paramDefault || ''))}" placeholder="Default value">
            </div>
        </div>
    `;
}

function guessParamType(value) {
    if (typeof value === 'number') {
        return Number.isInteger(value) ? 'integer' : 'float';
    }
    if (typeof value === 'boolean') return 'boolean';
    return 'string';
}

// Handle expose/unexpose clicks
els.paramNodeList.addEventListener('click', (e) => {
    // Toggle node collapse
    const header = e.target.closest('.param-node-header');
    if (header) {
        const node = header.closest('.param-node');
        node.classList.toggle('expanded');
        return;
    }

    // Expose/unexpose parameter
    const exposeBtn = e.target.closest('.param-input-expose-btn');
    if (exposeBtn) {
        const row = exposeBtn.closest('.param-input-row');
        const nodeId = row.dataset.nodeId;
        const inputName = row.dataset.inputName;
        toggleExpose(nodeId, inputName);
        return;
    }

    // Randomize toggle
    const randBtn = e.target.closest('.param-input-randomize-btn');
    if (randBtn) {
        const row = randBtn.closest('.param-input-row');
        const nodeId = row.dataset.nodeId;
        const inputName = row.dataset.inputName;
        toggleRandomize(nodeId, inputName);
        return;
    }
});

// Listen for config changes
els.paramNodeList.addEventListener('input', (e) => {
    const config = e.target.closest('.param-config');
    if (!config) return;

    const nodeId = config.dataset.configNode;
    const inputName = config.dataset.configInput;
    syncParamConfig(nodeId, inputName, config);
});

els.paramNodeList.addEventListener('change', (e) => {
    const config = e.target.closest('.param-config');
    if (!config) return;

    const nodeId = config.dataset.configNode;
    const inputName = config.dataset.configInput;
    syncParamConfig(nodeId, inputName, config);
});

function toggleExpose(nodeId, inputName) {
    const idx = state.exposedParams.findIndex(
        p => p.node_id === nodeId && p.input_name === inputName
    );

    if (idx >= 0) {
        // Remove
        state.exposedParams.splice(idx, 1);
    } else {
        // Remove from randomized if it was there (mutually exclusive)
        state.randomizedFields = state.randomizedFields.filter(
            r => !(r.node_id === nodeId && r.input_name === inputName)
        );
        // Add with defaults
        const wf = state.currentWorkflow;
        const originalValue = wf?.[nodeId]?.inputs?.[inputName];
        state.exposedParams.push({
            name: inputName.replace(/[^a-z0-9_]/gi, '_').toLowerCase(),
            description: '',
            node_id: nodeId,
            input_name: inputName,
            type: guessParamType(originalValue),
            required: true,
            default: null,
        });
    }

    renderParameterMapping();
}

function toggleRandomize(nodeId, inputName) {
    const idx = state.randomizedFields.findIndex(
        r => r.node_id === nodeId && r.input_name === inputName
    );

    if (idx >= 0) {
        // Remove
        state.randomizedFields.splice(idx, 1);
    } else {
        // Remove from exposed if it was there (mutually exclusive)
        state.exposedParams = state.exposedParams.filter(
            p => !(p.node_id === nodeId && p.input_name === inputName)
        );
        // Add
        state.randomizedFields.push({ node_id: nodeId, input_name: inputName });
    }

    renderParameterMapping();
}

function syncParamConfig(nodeId, inputName, configEl) {
    const param = state.exposedParams.find(
        p => p.node_id === nodeId && p.input_name === inputName
    );
    if (!param) return;

    param.name = configEl.querySelector('.param-cfg-name').value.trim().replace(/[^a-z0-9_]/gi, '_').toLowerCase();
    param.description = configEl.querySelector('.param-cfg-desc').value.trim();
    param.type = configEl.querySelector('.param-cfg-type').value;
    param.required = configEl.querySelector('.param-cfg-required').value === 'true';
    const defVal = configEl.querySelector('.param-cfg-default').value;
    param.default = defVal || null;

    updateExposedSummary();
}

function updateExposedSummary() {
    const count = state.exposedParams.length;
    if (count === 0) {
        els.exposedSummary.style.display = 'none';
        return;
    }
    els.exposedSummary.style.display = 'block';
    els.exposedParamsList.innerHTML = state.exposedParams
        .map(p => `
            <div class="review-param">
                <span class="review-param-name">${esc(p.name)}</span>
                <span class="review-param-desc">${esc(p.description || '(no description)')}</span>
                <div class="review-param-meta">
                    <span class="badge badge-exposed">${p.type}</span>
                    <span class="badge ${p.required ? 'badge-image' : 'badge-hidden'}">${p.required ? 'required' : 'optional'}</span>
                </div>
            </div>
        `).join('');
}

// ── Step 4: Review ──────────────────────────────────────────────────────

function populateReview() {
    els.reviewName.textContent = els.toolName.value;
    els.reviewDescription.textContent = els.toolDescription.value;
    const typeLabels = { image: '🖼️ Image', audio: '🎵 Audio', video: '🎬 Video', file: '📄 File' };
    els.reviewOutput.textContent = typeLabels[els.outputType.value] || els.outputType.value;
    const deliveryLabels = { binary: '📦 Binary (base64 inline)', url: '🔗 URL', path: '📂 Local Path' };
    els.reviewDelivery.textContent = deliveryLabels[els.outputDelivery.value] || els.outputDelivery.value;
    els.reviewNodes.textContent = state.currentWorkflow
        ? Object.keys(state.currentWorkflow).length + ' nodes'
        : '0 nodes';

    if (state.exposedParams.length === 0) {
        els.reviewParams.innerHTML = '<p style="color:var(--text-muted);font-size:0.85rem">No parameters exposed. The workflow will run with its defaults.</p>';
    } else {
        els.reviewParams.innerHTML = state.exposedParams.map(p => `
            <div class="review-param">
                <span class="review-param-name">${esc(p.name)}</span>
                <span class="review-param-desc">${esc(p.description || '—')} → node ${esc(p.node_id)}.${esc(p.input_name)}</span>
                <div class="review-param-meta">
                    <span class="badge badge-exposed">${p.type}</span>
                    <span class="badge ${p.required ? 'badge-image' : 'badge-hidden'}">${p.required ? 'required' : 'optional'}</span>
                </div>
            </div>
        `).join('');
    }
}

// ── Step navigation wiring ──────────────────────────────────────────────

els.btnStep1Next.addEventListener('click', () => {
    showStep(2);
    validateStep2();
});

$('#btn-step-2-prev').addEventListener('click', () => showStep(1));
els.btnStep2Next.addEventListener('click', () => {
    renderParameterMapping();
    showStep(3);
});

$('#btn-step-3-prev').addEventListener('click', () => showStep(2));
$('#btn-step-3-next').addEventListener('click', () => {
    populateReview();
    showStep(4);
});

$('#btn-step-4-prev').addEventListener('click', () => showStep(3));

// ── Save Tool ───────────────────────────────────────────────────────────

$('#btn-save-tool').addEventListener('click', async () => {
    const toolData = {
        name: els.toolName.value.trim(),
        description: els.toolDescription.value.trim(),
        workflow: state.currentWorkflow,
        parameters: state.exposedParams.map(p => ({
            name: p.name,
            description: p.description,
            node_id: p.node_id,
            input_name: p.input_name,
            type: p.type,
            required: p.required,
            default: p.default,
        })),
        output: {
            type: els.outputType.value,
            delivery: els.outputDelivery.value,
            node_id: els.outputNode.value.trim() || null,
        },
        randomized_fields: state.randomizedFields.map(r => ({
            node_id: r.node_id,
            input_name: r.input_name,
        })),
        enabled: els.toolEnabled.checked,
    };

    try {
        if (state.editingToolId) {
            toolData.id = state.editingToolId;
            await api('POST', '/api/tools/update', toolData);
            toast('Tool updated successfully!', 'success');
        } else {
            await api('POST', '/api/tools/create', toolData);
            toast('Tool created successfully!', 'success');
        }
        showView('tools');
        resetEditor();
        await loadTools();
    } catch (err) {
        toast('Save failed: ' + err.message, 'error');
    }
});

// ── Utility ─────────────────────────────────────────────────────────────

function debounce(fn, ms) {
    let timer;
    return (...args) => {
        clearTimeout(timer);
        timer = setTimeout(() => fn(...args), ms);
    };
}

// ── Init ────────────────────────────────────────────────────────────────

(async function init() {
    checkComfyUIHealth();
    setInterval(checkComfyUIHealth, 30000);
    
    // Check if path delivery is available
    try {
        const config = await api('GET', '/api/config');
        const hasPathConfig = !!(config.comfyui_output_dir || config.comfyui_temp_dir);
        if (!hasPathConfig) {
            const pathOpt = document.getElementById('opt-delivery-path');
            if (pathOpt) {
                pathOpt.disabled = true;
                pathOpt.textContent += ' (Not configured in server)';
            }
        }
    } catch (e) {
        console.error('Failed to fetch config for PATH check', e);
    }

    await loadTools();
})();
