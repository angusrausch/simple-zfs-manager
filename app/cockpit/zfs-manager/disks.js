import { call, element, formatBytes } from "./common.js";

function renderDisks(values, usedDisks) {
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

export async function loadDisks() {
    const [diskResult, usedResult] = await Promise.allSettled([
        call("disk.list"),
        call("pool.used_disks"),
    ]);
    const errors = [];
    if (diskResult.status === "rejected") {
        errors.push(diskResult.reason.message || String(diskResult.reason));
    }
    if (usedResult.status === "rejected") {
        errors.push(usedResult.reason.message || String(usedResult.reason));
    }
    renderDisks(
        diskResult.status === "fulfilled" ? diskResult.value : [],
        usedResult.status === "fulfilled" ? usedResult.value : []
    );
    return errors;
}
