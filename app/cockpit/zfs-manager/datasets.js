import {
    addActionButtons,
    call,
    element,
    formatBytes,
    setStatus,
    showForm,
    submitAction,
} from "./common.js";

export function bindDatasetControls() {
    document.getElementById("create-dataset").addEventListener("click", () => createDatasetForm());
}

function createDatasetForm(parent = "") {
    showForm("Create dataset", [
        { name: "parent", label: "Pool or parent dataset", required: true, value: parent },
        { name: "dataset_name", label: "Dataset name", required: true },
        { name: "create_parents", label: "Create missing parent datasets", type: "checkbox" },
        { name: "encryption_key", label: "Encryption passphrase (optional)", type: "password" },
    ], (values) => submitAction("dataset.create", values, "Dataset created."));
}

function datasetActions(dataset) {
    const name = dataset.name;
    const actions = [
        ["Create child", () => createDatasetForm(name)],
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
        ], (values) => submitAction(
            "dataset.snapshot.create",
            { dataset_name: name, ...values },
            `Snapshot created for ${name}.`
        ))],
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
                ], (values) => submitAction(
                    "dataset.mount",
                    { dataset_name: name, ...values },
                    `Dataset ${name} mounted.`
                )),
        ]);
    }

    if (dataset.encrypted) {
        actions.push(
            ["Load key", () => showForm(`Load key for ${name}`, [
                { name: "encryption_key", label: "Encryption passphrase", type: "password", required: true },
            ], (values) => submitAction(
                "dataset.load_key",
                { dataset_name: name, ...values },
                `Key loaded for ${name}.`
            ))],
            ["Unload key", () => showForm(`Unload key for ${name}`, [
                { name: "recursive", label: "Unload keys for child datasets", type: "checkbox" },
            ], (values) => submitAction(
                "dataset.unload_key",
                { dataset_name: name, ...values },
                `Key unloaded for ${name}.`
            ))]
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

export async function loadDatasets() {
    try {
        renderDatasets(await call("dataset.list", { detailed: true }));
        return [];
    } catch (error) {
        setStatus(error.message || String(error), true);
        return [error.message || String(error)];
    }
}
