"use strict";

const APP_NAME = "zfs-manager";
const RAID_TYPES = [
    { value: "stripe", label: "Stripe" },
    { value: "mirror", label: "Mirror" },
    { value: "raidz1", label: "RAIDZ1" },
    { value: "raidz2", label: "RAIDZ2" },
    { value: "raidz3", label: "RAIDZ3" },
];
const SNAPSHOT_CADENCES = [
    { value: "hourly", label: "Hourly" },
    { value: "daily", label: "Daily" },
    { value: "weekly", label: "Weekly" },
    { value: "monthly", label: "Monthly" },
];
const WEEKDAYS = [
    { value: "Mon", label: "Monday" },
    { value: "Tue", label: "Tuesday" },
    { value: "Wed", label: "Wednesday" },
    { value: "Thu", label: "Thursday" },
    { value: "Fri", label: "Friday" },
    { value: "Sat", label: "Saturday" },
    { value: "Sun", label: "Sunday" },
];

let cliPath = "/usr/bin/zfs-cli";
let pools = [];
let datasets = [];
let snapshots = [];
let snapshotSchedules = [];
let disks = [];
let unusedDisks = [];
let usedDisks = [];

const dialog = document.getElementById("zfs-dialog");
const form = document.getElementById("zfs-form");
const formFields = document.getElementById("zfs-form-fields");
const formError = document.getElementById("zfs-form-error");
const submitButton = document.getElementById("zfs-submit");

function configureFromManifest() {
    const config = cockpit.manifests?.[APP_NAME]?.config;
    if (config?.cli_path) {
        cliPath = config.cli_path;
    }
}

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
        node.className = className;
    }
    if (text !== undefined) {
        node.textContent = String(text);
    }
    return node;
}

function formatBytes(bytes) {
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

function setStatus(message, isError = false) {
    const status = document.getElementById("zfs-status");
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

function call(action, params = {}) {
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

function addActionButtons(card, actions) {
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

function showForm(title, fields, onSubmit) {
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
                await loadAll();
            }
        } catch (error) {
            formError.textContent = error.message || String(error);
        } finally {
            submitButton.disabled = false;
        }
    };
    dialog.showModal();
}

async function submitAction(action, params, successMessage, confirmation) {
    if (confirmation && !window.confirm(confirmation)) {
        return false;
    }
    await call(action, params);
    setStatus(successMessage);
    return true;
}

async function runAction(action, params, successMessage, confirmation) {
    try {
        if (await submitAction(action, params, successMessage, confirmation)) {
            await loadAll();
        }
    } catch (error) {
        setStatus(error.message || String(error), true);
    }
}

function createOptions(values, valueFor, labelFor) {
    return values.map((value) => ({ value: valueFor(value), label: labelFor(value) }));
}

async function poolCreateForm() {
    if (!Array.isArray(unusedDisks) || unusedDisks.length === 0) {
        try {
            unusedDisks = await call("disk.list_unused");
        } catch (error) {
            setStatus(error.message || String(error), true);
            return;
        }
    }
    if (unusedDisks.length === 0) {
        setStatus("No unused disks are available for a new pool.", true);
        return;
    }
    showForm("Create ZFS pool", [
        { name: "name", label: "Pool name", required: true },
        { name: "raid_type", label: "Layout", type: "select", required: true, value: "stripe", options: RAID_TYPES },
        {
            name: "disks",
            label: "Unused disks",
            type: "multiselect",
            required: true,
            options: createOptions(
                unusedDisks,
                (disk) => `/dev/${disk.name}`,
                (disk) => `${disk.name} (${formatBytes(disk.size)})`
            ),
            hint: "Select one or more disks. Pool creation may erase selected disks.",
        },
        { name: "force", label: "Force creation even if ZFS reports existing data", type: "checkbox" },
    ], async (values) => {
        const confirmation = values.force
            ? "Force creation can overwrite existing disk data. Continue?"
            : "Create this pool on the selected disks? This changes the disks' ZFS layout.";
        const params = { ...values, raid_type: values.raid_type };
        return submitAction("pool.create", params, "Pool created.", confirmation);
    });
}

async function poolImportForm() {
    try {
        const candidates = await call("pool.importable");
        if (!Array.isArray(candidates) || candidates.length === 0) {
            setStatus("No importable pools found.");
            return;
        }
        showForm("Import ZFS pool", [
            {
                name: "id",
                label: "Pool to import",
                type: "select",
                required: true,
                options: createOptions(candidates, (pool) => String(pool.id), (pool) => `${pool.name} (${pool.healthy ? "healthy" : "unhealthy"})`),
            },
            { name: "custom_name", label: "Optional new name", required: false },
        ], (values) => submitAction("pool.import", values, "Pool imported."));
    } catch (error) {
        setStatus(error.message || String(error), true);
    }
}

function datasetCreateForm(parent = "") {
    showForm("Create dataset", [
        { name: "parent", label: "Pool or parent dataset", required: true, value: parent },
        { name: "dataset_name", label: "Dataset name", required: true },
        { name: "create_parents", label: "Create missing parent datasets", type: "checkbox" },
        { name: "encryption_key", label: "Encryption passphrase (optional)", type: "password" },
    ], (values) => submitAction("dataset.create", values, "Dataset created."));
}

function snapshotScheduleForm(existing) {
    const datasetOptions = createOptions(
        datasets.filter((dataset) => dataset.type !== "SNAPSHOT"),
        (dataset) => dataset.name,
        (dataset) => dataset.name
    );
    if (datasetOptions.length === 0) {
        setStatus("Create a dataset before scheduling snapshots.", true);
        return;
    }

    const fields = [
        {
            name: "dataset_name",
            label: "Dataset",
            type: "select",
            required: true,
            value: existing?.dataset_name,
            options: datasetOptions,
        },
        {
            name: "cadence",
            label: "Schedule",
            type: "select",
            required: true,
            value: existing?.cadence || "daily",
            options: SNAPSHOT_CADENCES,
        },
        {
            name: "time",
            label: "Time (local system time)",
            type: "time",
            required: true,
            value: existing?.time || "02:00",
            hint: "Used for daily, weekly, and monthly schedules.",
        },
        {
            name: "weekday",
            label: "Day of week",
            type: "select",
            required: true,
            value: existing?.weekday || "Mon",
            options: WEEKDAYS,
            hint: "Used for weekly schedules.",
        },
        {
            name: "month_day",
            label: "Day of month",
            type: "number",
            required: true,
            value: existing?.month_day || 1,
            min: 1,
            max: 28,
            step: 1,
            hint: "Used for monthly schedules; limited to days 1–28 so it runs every month.",
        },
        {
            name: "retention_count",
            label: "Snapshots to keep",
            type: "number",
            required: true,
            value: existing?.retention_count ?? 30,
            min: 0,
            max: 10000,
            step: 1,
            hint: "Keeps the latest N snapshots from this schedule per dataset. Use 0 to keep all.",
        },
        {
            name: "recursive",
            label: "Include child datasets",
            type: "checkbox",
            value: existing?.recursive === true,
        },
    ];
    showForm(
        existing ? `Edit snapshot schedule for ${existing.dataset_name}` : "Schedule snapshots",
        fields,
        (values) => {
            const action = existing ? "snapshot.schedule.update" : "snapshot.schedule.create";
            const params = existing ? { id: existing.id, ...values } : values;
            return submitAction(action, params, "Snapshot schedule saved.");
        }
    );
}

function poolActions(pool) {
    const name = pool.name;
    return [
        ["Scrub", () => runAction("pool.scrub", { name }, `Scrub started for ${name}.`)],
        ["Export", () => showForm(`Export pool ${name}`, [
            { name: "confirm_name", label: `Type ${name} to confirm`, required: true },
            { name: "force", label: "Force export", type: "checkbox" },
        ], (values) => {
            if (values.confirm_name !== name) {
                throw new Error("The pool name does not match.");
            }
            return submitAction("pool.export", { name, force: values.force }, `Pool ${name} exported.`,
                values.force ? `Force export pool ${name}?` : `Export pool ${name}? Its datasets will become unavailable.`);
        })],
        ["Destroy", () => showForm(`Destroy pool ${name}`, [
            { name: "confirm_name", label: `Type ${name} to permanently destroy it`, required: true },
            { name: "force", label: "Force destruction", type: "checkbox" },
        ], (values) => {
            if (values.confirm_name !== name) {
                throw new Error("The pool name does not match.");
            }
            return submitAction("pool.destroy", { name, force: values.force }, `Pool ${name} destroyed.`,
                `Permanently destroy pool ${name} and all data on it?${values.force ? " Force mode is enabled." : ""}`);
        }), true],
    ];
}

function renderVdev(parent, node, depth = 0) {
    if (!node) {
        return;
    }
    parent.appendChild(element(
        "div",
        "zfs-vdev",
        `${"— ".repeat(depth)}${node.name} · ${node.vdev_type} · ${node.state} · errors ${node.read_errors}/${node.write_errors}/${node.checksum_errors}`
    ));
    Object.values(node.vdevs || {}).forEach((child) => renderVdev(parent, child, depth + 1));
}

function renderPools(poolList, statuses) {
    const byName = new Map((statuses || []).map((pool) => [pool.name, pool]));
    const container = document.getElementById("zfs-pools");
    container.replaceChildren();
    if (!Array.isArray(poolList) || poolList.length === 0) {
        container.appendChild(element("p", "zfs-muted", "No pools found."));
        return;
    }
    poolList.forEach((pool) => {
        const status = byName.get(pool.name) || pool;
        const card = element("article", "zfs-card");
        card.appendChild(element("div", "zfs-card-title", `${pool.name} (${status.health})`));
        card.appendChild(element(
            "div",
            "zfs-card-meta",
            `Size: ${formatBytes(pool.size)} · Allocated: ${formatBytes(pool.allocated)} · Free: ${formatBytes(pool.free)}`
        ));
        if (status.vdev_tree) {
            const topology = element("div", "zfs-topology");
            renderVdev(topology, status.vdev_tree);
            card.appendChild(topology);
        }
        addActionButtons(card, poolActions(pool));
        container.appendChild(card);
    });
}

function datasetActions(dataset) {
    const name = dataset.name;
    const actions = [
        ["Create child", () => datasetCreateForm(name)],
        ["Rename", () => showForm(`Rename ${name}`, [
            { name: "new_name", label: "New dataset name", required: true, value: name },
            { name: "create_parents", label: "Create missing parent datasets", type: "checkbox" },
        ], (values) => {
            if (!window.confirm(`Rename ${name} to ${values.new_name}?`)) {
                return false;
            }
            return submitAction("dataset.rename", { old_name: name, ...values }, `Dataset ${name} renamed.`);
        })],
        ["Snapshot", () => showForm(`Create snapshot of ${name}`, [
            { name: "snapshot_name", label: "Snapshot name", required: true },
            { name: "recursive", label: "Include child datasets", type: "checkbox" },
        ], (values) => submitAction("dataset.snapshot.create", { dataset_name: name, ...values }, `Snapshot created for ${name}.`))],
    ];

    if (dataset.type === "FILESYSTEM") {
        actions.push([
            dataset.mounted ? "Unmount" : "Mount",
            () => dataset.mounted
                ? showForm(`Unmount ${name}`, [
                    { name: "force", label: "Force unmount", type: "checkbox" },
                    { name: "unload_key", label: "Unload encryption key", type: "checkbox" },
                ], (values) => submitAction(
                    "dataset.unmount",
                    { dataset_name: name, ...values },
                    `Dataset ${name} unmounted.`,
                    values.force ? `Force unmount ${name}? This may interrupt active access.` : undefined
                ))
                : showForm(`Mount ${name}`, [
                    { name: "recursive", label: "Mount child datasets recursively", type: "checkbox" },
                    { name: "encryption_key", label: "Encryption passphrase (if required)", type: "password" },
                ], (values) => submitAction("dataset.mount", { dataset_name: name, ...values }, `Dataset ${name} mounted.`)),
        ]);
    }

    if (dataset.encrypted) {
        actions.push(
            ["Load key", () => showForm(`Load key for ${name}`, [
                { name: "encryption_key", label: "Encryption passphrase", type: "password", required: true },
            ], (values) => submitAction("dataset.load_key", { dataset_name: name, ...values }, `Key loaded for ${name}.`))],
            ["Unload key", () => showForm(`Unload key for ${name}`, [
                { name: "recursive", label: "Unload keys for child datasets", type: "checkbox" },
            ], (values) => submitAction("dataset.unload_key", { dataset_name: name, ...values }, `Key unloaded for ${name}.`))]
        );
    }

    actions.push(["Destroy", () => showForm(`Destroy dataset ${name}`, [
        { name: "confirm_name", label: `Type ${name} to confirm`, required: true },
        { name: "recursive", label: "Destroy child datasets recursively", type: "checkbox" },
    ], (values) => {
        if (values.confirm_name !== name) {
            throw new Error("The dataset name does not match.");
        }
        return submitAction(
            "dataset.destroy",
            { dataset_name: name, recursive: values.recursive },
            `Dataset ${name} destroyed.`,
            `Permanently destroy ${name}${values.recursive ? " and all child datasets" : ""}?`
        );
    }), true]);
    return actions;
}

function renderDatasets(values) {
    const container = document.getElementById("zfs-datasets");
    container.replaceChildren();
    const filesystems = (values || []).filter((dataset) => dataset.type !== "SNAPSHOT");
    if (filesystems.length === 0) {
        container.appendChild(element("p", "zfs-muted", "No datasets found."));
        return;
    }
    filesystems.forEach((dataset) => {
        const card = element("article", "zfs-card");
        card.appendChild(element("div", "zfs-card-title", `${dataset.name} (${dataset.type})`));
        const details = [];
        if (dataset.used !== null && dataset.used !== undefined) {
            details.push(`Used: ${formatBytes(dataset.used)}`);
        }
        if (dataset.available !== null && dataset.available !== undefined) {
            details.push(`Available: ${formatBytes(dataset.available)}`);
        }
        if (dataset.mountpoint) {
            details.push(`Mount: ${dataset.mountpoint}`);
        }
        if (dataset.encrypted) {
            details.push("Encrypted");
        }
        if (dataset.compression) {
            details.push("Compression enabled");
        }
        card.appendChild(element("div", "zfs-card-meta", details.join(" · ") || "No details available."));
        addActionButtons(card, datasetActions(dataset));
        container.appendChild(card);
    });
}

function renderSnapshots(values) {
    const container = document.getElementById("zfs-snapshots");
    container.replaceChildren();
    if (!Array.isArray(values) || values.length === 0) {
        container.appendChild(element("p", "zfs-muted", "No snapshots found."));
        return;
    }
    values.forEach((snapshot) => {
        const [datasetName, snapshotName] = snapshot.name.split("@");
        const card = element("article", "zfs-card");
        card.appendChild(element("div", "zfs-card-title", snapshot.name));
        card.appendChild(element("div", "zfs-card-meta", `Used: ${formatBytes(snapshot.used)}`));
        addActionButtons(card, [
            ["Restore", () => showForm(`Restore ${snapshot.name}`, [
                { name: "destructive", label: "Delete newer snapshots and bookmarks", type: "checkbox" },
                { name: "confirm_text", label: "Type ROLLBACK to confirm", required: true },
            ], (formValues) => {
                if (formValues.confirm_text !== "ROLLBACK") {
                    throw new Error("Type ROLLBACK to continue.");
                }
                return submitAction(
                    "dataset.snapshot.restore",
                    { dataset_name: datasetName, snapshot_name: snapshotName, destructive: formValues.destructive },
                    `Restored ${snapshot.name}.`,
                    `Roll back ${datasetName} to ${snapshotName}?${formValues.destructive ? " Newer snapshots will be deleted." : ""}`
                );
            })],
            ["Replicate", () => showForm(`Replicate ${snapshot.name}`, [
                { name: "target", label: "Target dataset", required: true },
                { name: "remote_host", label: "Remote SSH destination (blank for local)" },
                { name: "incremental_from", label: "Previous snapshot (optional)" },
                { name: "recursive", label: "Include descendant datasets", type: "checkbox" },
                { name: "remote_sudo", label: "Use sudo on remote host", type: "checkbox" },
                { name: "encrypted", label: "Send encrypted data stream", type: "checkbox" },
                { name: "confirm_text", label: "Type REPLICATE to confirm target receive may roll back data", required: true },
            ], (formValues) => {
                if (formValues.confirm_text !== "REPLICATE") {
                    throw new Error("Type REPLICATE to continue.");
                }
                const { confirm_text: ignored, ...params } = formValues;
                return submitAction(
                    "dataset.replicate",
                    { snapshot: snapshot.name, ...params },
                    `Replication of ${snapshot.name} completed.`,
                    `Replicate to ${formValues.target}? The receive operation uses ZFS force rollback on the target.`
                );
            })],
            ["Delete snapshot", () => showForm(`Delete ${snapshot.name}`, [
                { name: "confirm_name", label: `Type ${snapshot.name} to confirm`, required: true },
            ], (formValues) => {
                if (formValues.confirm_name !== snapshot.name) {
                    throw new Error("The snapshot name does not match.");
                }
                return submitAction(
                    "dataset.snapshot.delete",
                    { snapshot: snapshot.name },
                    `Snapshot ${snapshot.name} deleted.`,
                    `Permanently delete snapshot ${snapshot.name}?`
                );
            })],
        ]);
        container.appendChild(card);
    });
}

function scheduleDescription(schedule) {
    if (schedule.cadence === "hourly") {
        return "Hourly";
    }
    if (schedule.cadence === "weekly") {
        const weekday = WEEKDAYS.find((day) => day.value === schedule.weekday)?.label || schedule.weekday;
        return `Every ${weekday} at ${schedule.time}`;
    }
    if (schedule.cadence === "monthly") {
        return `Day ${schedule.month_day} each month at ${schedule.time}`;
    }
    return `Daily at ${schedule.time}`;
}

function renderSnapshotSchedules(values) {
    const container = document.getElementById("zfs-snapshot-schedules");
    container.replaceChildren();
    if (!Array.isArray(values) || values.length === 0) {
        container.appendChild(element("p", "zfs-muted", "No scheduled snapshots."));
        return;
    }
    values.forEach((schedule) => {
        const card = element("article", "zfs-card");
        card.appendChild(element(
            "div",
            "zfs-card-title",
            `${schedule.dataset_name} · ${scheduleDescription(schedule)} · ${schedule.enabled ? "Enabled" : "Disabled"}`
        ));
        const retention = schedule.retention_count === 0
            ? "Keep all snapshots"
            : `Keep latest ${schedule.retention_count}`;
        const recursive = schedule.recursive ? " · Include child datasets" : "";
        card.appendChild(element("div", "zfs-card-meta", `${retention}${recursive}`));
        addActionButtons(card, [
            ["Edit", () => snapshotScheduleForm(schedule)],
            [
                schedule.enabled ? "Disable" : "Enable",
                () => runAction(
                    "snapshot.schedule.set_enabled",
                    { id: schedule.id, enabled: !schedule.enabled },
                    `Snapshot schedule ${schedule.enabled ? "disabled" : "enabled"}.`
                ),
            ],
            [
                "Delete",
                () => runAction(
                    "snapshot.schedule.delete",
                    { id: schedule.id },
                    `Snapshot schedule for ${schedule.dataset_name} deleted.`,
                    `Delete this schedule? Snapshots already created by it will be kept.`
                ),
                true,
            ],
        ]);
        container.appendChild(card);
    });
}

function renderDisks(values) {
    const container = document.getElementById("zfs-disks");
    container.replaceChildren();
    if (!Array.isArray(values) || values.length === 0) {
        container.appendChild(element("p", "zfs-muted", "No disks found."));
        return;
    }
    values.forEach((disk) => {
        const inPool = usedDisks.includes(disk.name);
        const card = element("article", "zfs-card");
        card.appendChild(element("div", "zfs-card-title", disk.name));
        card.appendChild(element(
            "div",
            "zfs-card-meta",
            `${formatBytes(disk.size)} · ${disk.mounted || inPool ? "In use" : "Available"}`
        ));
        container.appendChild(card);
    });
}

async function loadPanel(action, params = {}) {
    try {
        return { result: await call(action, params) };
    } catch (error) {
        return { error };
    }
}

async function loadAll() {
    setStatus("Loading ZFS information…");
    const panels = await Promise.all([
        loadPanel("pool.list"),
        loadPanel("pool.status"),
        loadPanel("pool.used_disks"),
        loadPanel("dataset.list", { detailed: true }),
        loadPanel("dataset.list", { snapshot: true, detailed: true }),
        loadPanel("snapshot.schedule.list"),
        loadPanel("disk.list"),
        loadPanel("disk.list_unused"),
    ]);

    const [poolList, poolStatus, poolUsed, datasetList, snapshotList, scheduleList, diskList, unusedList] = panels;
    if (poolList.result) pools = poolList.result;
    if (poolStatus.result) {
        const statusByName = new Map(poolStatus.result.map((pool) => [pool.name, pool]));
        pools = (pools || []).map((pool) => ({ ...pool, ...statusByName.get(pool.name) }));
    }
    if (poolUsed.result) usedDisks = poolUsed.result;
    if (datasetList.result) datasets = datasetList.result;
    if (snapshotList.result) snapshots = snapshotList.result;
    if (scheduleList.result) snapshotSchedules = scheduleList.result;
    if (diskList.result) disks = diskList.result;
    if (unusedList.result) unusedDisks = unusedList.result;

    renderPools(pools, poolStatus.result);
    renderDatasets(datasets);
    renderSnapshots(snapshots);
    renderSnapshotSchedules(snapshotSchedules);
    renderDisks(disks);

    const errors = panels.filter((panel) => panel.error).map((panel) => panel.error.message);
    setStatus(errors.length ? errors.join(" · ") : "Loaded.", errors.length > 0);
}

configureFromManifest();

cockpit.user().then((user) => {
    if (user) {
        document.getElementById("zfs-identity").textContent =
            `Signed in as ${user.name || user.id || "Cockpit user"}`;
    }
}).catch((error) => {
    console.warn("Could not retrieve Cockpit user identity:", error);
});

document.getElementById("zfs-refresh").addEventListener("click", loadAll);
document.getElementById("create-pool").addEventListener("click", poolCreateForm);
document.getElementById("import-pool").addEventListener("click", poolImportForm);
document.getElementById("create-dataset").addEventListener("click", () => datasetCreateForm());
document.getElementById("schedule-snapshot").addEventListener("click", () => snapshotScheduleForm());
document.getElementById("zfs-cancel").addEventListener("click", () => dialog.close());
loadAll();
