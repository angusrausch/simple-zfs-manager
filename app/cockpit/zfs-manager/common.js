const APP_NAME = "zfs-manager";
let cliPath = "/usr/bin/zfs-cli";
let refreshPage = async () => {};

const dialog = document.getElementById("zfs-dialog");
const form = document.getElementById("zfs-form");
const formFields = document.getElementById("zfs-form-fields");
const formError = document.getElementById("zfs-form-error");
const submitButton = document.getElementById("zfs-submit");

export function configureBridge() {
    const config = cockpit.manifests?.[APP_NAME]?.config;
    if (config?.cli_path) {
        cliPath = config.cli_path;
    }
}

export function setRefresh(callback) {
    refreshPage = callback;
}

export function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
        node.className = className;
    }
    if (text !== undefined) {
        node.textContent = String(text);
    }
    return node;
}

export function formatBytes(bytes) {
    if (bytes === null || bytes === undefined || !Number.isFinite(Number(bytes))) {
        return "—";
    }

    const units = ["B", "KB", "MB", "GB", "TB", "PB"];
    let value = Number(bytes);
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
        value /= 1024;
        unit += 1;
    }
    return `${value.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}

export function setStatus(message, isError = false, target = "zfs-status") {
    const status = document.getElementById(target);
    if (!status) {
        return;
    }
    status.textContent = message;
    status.classList.toggle("zfs-status-error", isError);
}

function parseResponse(output, action) {
    let response;
    try {
        response = JSON.parse(output);
    } catch {
        throw new Error("The ZFS Manager bridge returned invalid JSON.");
    }
    if (!response.ok) {
        const error = new Error(response.message || `Action failed: ${action}`);
        error.problem = response.problem || "operation-failed";
        throw error;
    }
    return response.result;
}

function bridgeFailure(text) {
    for (const line of String(text || "").split(/\r?\n/).reverse()) {
        try {
            const response = JSON.parse(line);
            if (response && response.ok === false) {
                const error = new Error(response.message || "ZFS operation failed.");
                error.problem = response.problem || "operation-failed";
                return error;
            }
        } catch {
            continue;
        }
    }
    return null;
}

export function call(action, params = {}) {
    const process = cockpit.spawn(
        [cliPath, action, "-"],
        { superuser: "require", err: "message" }
    );
    process.input(JSON.stringify(params));
    return process.then(
        (output) => parseResponse(output, action),
        (error, output) => {
            const detail = bridgeFailure(output) || bridgeFailure(error?.message);
            if (detail) {
                throw detail;
            }
            throw error;
        }
    );
}

function addButton(container, label, onClick, danger = false) {
    const button = element("button", danger ? "zfs-danger" : "", label);
    button.type = "button";
    button.addEventListener("click", onClick);
    container.appendChild(button);
    return button;
}

export function addActionButtons(card, actions) {
    const container = element("div", "zfs-card-actions");
    actions.forEach(([label, callback, danger]) => addButton(container, label, callback, danger));
    card.appendChild(container);
}

function createField(field) {
    const wrapper = element("div", field.type === "checkbox" ? "zfs-field zfs-field-checkbox" : "zfs-field");
    const control = document.createElement(
        field.type === "select" || field.type === "multiselect" ? "select" : "input"
    );
    control.id = `zfs-field-${field.name}`;
    control.name = field.name;

    if (field.type === "checkbox") {
        control.type = "checkbox";
        control.checked = field.value === true;
        const label = element("label", "", field.label);
        label.htmlFor = control.id;
        wrapper.append(control, label);
    } else {
        if (field.type === "select" || field.type === "multiselect") {
            control.multiple = field.type === "multiselect";
            if (field.type === "select" && field.required) {
                const placeholder = new Option("Select an option", "");
                placeholder.disabled = true;
                placeholder.selected = !field.value;
                control.appendChild(placeholder);
            }
            (field.options || []).forEach((option) => {
                const item = new Option(option.label, option.value);
                item.selected = option.value === field.value;
                control.appendChild(item);
            });
        } else {
            control.type = field.type === "number" ? "number" : field.type || "text";
            if (field.value !== undefined) {
                control.value = field.value;
            }
        }
        control.required = field.required === true;
        if (field.placeholder) {
            control.placeholder = field.placeholder;
        }
        if (field.min !== undefined) {
            control.min = field.min;
        }
        if (field.max !== undefined) {
            control.max = field.max;
        }
        if (field.step !== undefined) {
            control.step = field.step;
        }
        const label = element("label", "", field.label);
        label.htmlFor = control.id;
        wrapper.append(label, control);
    }

    if (field.hint) {
        wrapper.appendChild(element("small", "zfs-field-hint", field.hint));
    }
    return wrapper;
}

function readFormValues(fields) {
    const values = {};
    fields.forEach((field) => {
        const control = document.getElementById(`zfs-field-${field.name}`);
        if (field.type === "checkbox") {
            values[field.name] = control.checked;
        } else if (field.type === "multiselect") {
            values[field.name] = Array.from(control.selectedOptions, (option) => option.value);
        } else if (field.type === "number") {
            values[field.name] = control.value === "" ? "" : Number(control.value);
        } else {
            values[field.name] = control.value;
        }
    });
    return values;
}

export function showForm(title, fields, onSubmit) {
    document.getElementById("zfs-dialog-title").textContent = title;
    formFields.replaceChildren(...fields.map(createField));
    formError.textContent = "";
    submitButton.disabled = false;
    form.onsubmit = async (event) => {
        event.preventDefault();
        formError.textContent = "";
        submitButton.disabled = true;
        try {
            const completed = await onSubmit(readFormValues(fields));
            if (completed !== false) {
                dialog.close();
                await refreshPage();
            }
        } catch (error) {
            formError.textContent = error.message || String(error);
        } finally {
            submitButton.disabled = false;
        }
    };
    dialog.showModal();
}

export async function submitAction(action, params, successMessage, confirmation) {
    if (confirmation && !window.confirm(confirmation)) {
        return false;
    }
    await call(action, params);
    setStatus(successMessage);
    return true;
}

export async function runAction(action, params, successMessage, confirmation) {
    try {
        if (await submitAction(action, params, successMessage, confirmation)) {
            await refreshPage();
        }
    } catch (error) {
        setStatus(error.message || String(error), true);
    }
}

export function createOptions(values, valueFor, labelFor) {
    return values.map((value) => ({ value: valueFor(value), label: labelFor(value) }));
}

export function closeDialog() {
    dialog.close();
}
