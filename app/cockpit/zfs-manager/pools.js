import {
    addActionButtons,
    call,
    createOptions,
    element,
    formatBytes,
    runAction,
    setStatus,
    showForm,
    submitAction,
} from "./common.js";

const RAID_TYPES = [
    { value: "stripe", label: "Stripe" },
    { value: "mirror", label: "Mirror" },
    { value: "raidz1", label: "RAIDZ1" },
    { value: "raidz2", label: "RAIDZ2" },
    { value: "raidz3", label: "RAIDZ3" },
];

export function bindPoolControls() {
    document.getElementById("create-pool").addEventListener("click", createPoolForm);
    document.getElementById("import-pool").addEventListener("click", importPoolForm);
}

async function createPoolForm() {
    let unusedDisks;
    try {
        unusedDisks = await call("disk.list_unused");
    } catch (error) {
        setStatus(error.message || String(error), true);
        return;
    }
    if (!Array.isArray(unusedDisks) || unusedDisks.length === 0) {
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
        return submitAction("pool.create", values, "Pool created.", confirmation);
    });
}

async function importPoolForm() {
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
                options: createOptions(
                    candidates,
                    (pool) => String(pool.id),
                    (pool) => `${pool.name} (${pool.healthy ? "healthy" : "unhealthy"})`
                ),
            },
            { name: "custom_name", label: "Optional new name", required: false },
        ], (values) => submitAction("pool.import", values, "Pool imported."));
    } catch (error) {
        setStatus(error.message || String(error), true);
    }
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
            return submitAction(
                "pool.export",
                { name, force: values.force },
                `Pool ${name} exported.`,
                values.force ? `Force export pool ${name}?` : `Export pool ${name}? Its datasets will become unavailable.`
            );
        })],
        ["Destroy", () => showForm(`Destroy pool ${name}`, [
            { name: "confirm_name", label: `Type ${name} to permanently destroy it`, required: true },
            { name: "force", label: "Force destruction", type: "checkbox" },
        ], (values) => {
            if (values.confirm_name !== name) {
                throw new Error("The pool name does not match.");
            }
            return submitAction(
                "pool.destroy",
                { name, force: values.force },
                `Pool ${name} destroyed.`,
                `Permanently destroy pool ${name} and all data on it?${values.force ? " Force mode is enabled." : ""}`
            );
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

export async function loadPools() {
    const [poolResult, statusResult] = await Promise.allSettled([
        call("pool.list"),
        call("pool.status"),
    ]);
    const errors = [];
    const poolList = poolResult.status === "fulfilled" ? poolResult.value : [];
    const statuses = statusResult.status === "fulfilled" ? statusResult.value : [];
    if (poolResult.status === "rejected") {
        errors.push(poolResult.reason.message || String(poolResult.reason));
    }
    if (statusResult.status === "rejected") {
        errors.push(statusResult.reason.message || String(statusResult.reason));
    }
    renderPools(poolList, statuses);
    return errors;
}
