import { configureBridge, setRefresh, setStatus, closeDialog } from "./common.js";
import { bindPoolControls, loadPools } from "./pools.js";
import { bindDatasetControls, loadDatasets } from "./datasets.js";
import { loadSnapshots } from "./snapshots.js";
import { bindSanoidControls, loadSanoidPolicy } from "./sanoid.js";
import { loadDisks } from "./disks.js";

configureBridge();

async function loadSection(loader) {
    try {
        return await loader();
    } catch (error) {
        return [error.message || String(error)];
    }
}

async function refreshAll() {
    setStatus("Loading ZFS information…");
    const errors = (await Promise.all([
        loadSection(loadPools),
        loadSection(loadDatasets),
        loadSection(loadSnapshots),
        loadSection(loadSanoidPolicy),
        loadSection(loadDisks),
    ])).flat();
    setStatus(errors.length ? errors.join(" · ") : "Loaded.", errors.length > 0);
}

setRefresh(refreshAll);
bindPoolControls();
bindDatasetControls();
bindSanoidControls();
document.getElementById("zfs-refresh").addEventListener("click", refreshAll);
document.getElementById("open-sanoid-policy").addEventListener("click", () => {
    document.getElementById("sanoid-policy").scrollIntoView({ behavior: "smooth" });
});
document.getElementById("zfs-cancel").addEventListener("click", closeDialog);

cockpit.user().then((user) => {
    if (user) {
        document.getElementById("zfs-identity").textContent =
            `Signed in as ${user.name || user.id || "Cockpit user"}`;
    }
}).catch((error) => {
    console.warn("Could not retrieve Cockpit user identity:", error);
});

const permission = cockpit.permission({ admin: true });

function updateAdminUi() {
    const isAdmin = permission.allowed;
    document.getElementById("admin").hidden = !isAdmin;
    document.getElementById("not-admin").hidden = isAdmin;
}

permission.addEventListener("changed", updateAdminUi);
updateAdminUi();
