import {
    addActionButtons,
    call,
    element,
    formatBytes,
    showForm,
    submitAction,
} from "./common.js";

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
            ], (values) => {
                if (values.confirm_text !== "ROLLBACK") {
                    throw new Error("Type ROLLBACK to continue.");
                }
                return submitAction(
                    "dataset.snapshot.restore",
                    { dataset_name: datasetName, snapshot_name: snapshotName, destructive: values.destructive },
                    `Restored ${snapshot.name}.`,
                    `Roll back ${datasetName} to ${snapshotName}?${values.destructive ? " Newer snapshots will be deleted." : ""}`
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
            ], (values) => {
                if (values.confirm_text !== "REPLICATE") {
                    throw new Error("Type REPLICATE to continue.");
                }
                const { confirm_text: ignored, ...params } = values;
                return submitAction(
                    "dataset.replicate",
                    { snapshot: snapshot.name, ...params },
                    `Replication of ${snapshot.name} completed.`,
                    `Replicate to ${values.target}? The receive operation uses ZFS force rollback on the target.`
                );
            })],
            ["Delete snapshot", () => showForm(`Delete ${snapshot.name}`, [
                { name: "confirm_name", label: `Type ${snapshot.name} to confirm`, required: true },
            ], (values) => {
                if (values.confirm_name !== snapshot.name) {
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

export async function loadSnapshots() {
    try {
        renderSnapshots(await call("dataset.list", { snapshot: true, detailed: true }));
        return [];
    } catch (error) {
        return [error.message || String(error)];
    }
}
