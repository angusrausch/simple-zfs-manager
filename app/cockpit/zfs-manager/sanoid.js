import { call, element, setStatus } from "./common.js";
import { openPolicyEditor } from "./sanoid_editor.js";

const RETENTION_CLASSES = ["frequently", "hourly", "daily", "weekly", "monthly", "yearly"];
let sections = [];
let optionNames = [];
let defaults = {};
let templateNames = [];
let defaultTemplateNames = [];
let timerActive = false;
let dirty = false;
let policyContainer;
let saveButton;
let discardButton;
let addDatasetButton;
let addTemplateButton;

export function bindSanoidControls() {
    policyContainer = document.getElementById("sanoid-policies");
    saveButton = document.getElementById("sanoid-save");
    discardButton = document.getElementById("sanoid-discard");
    addDatasetButton = document.getElementById("sanoid-add-dataset");
    addTemplateButton = document.getElementById("sanoid-add-template");
    addDatasetButton.disabled = true;
    addTemplateButton.disabled = true;
    addDatasetButton.addEventListener("click", addDatasetPolicy);
    addTemplateButton.addEventListener("click", () => addPolicy("template"));
    saveButton.addEventListener("click", savePolicy);
    discardButton.addEventListener("click", discardChanges);
}

function sectionsByType() {
    return {
        templates: sections.filter((section) => section.name.startsWith("template_")),
        datasets: sections.filter((section) => section.name !== "version" && !section.name.startsWith("template_")),
    };
}

function policySummary(policy) {
    const options = policy.options;
    const activeRetention = RETENTION_CLASSES
        .filter((name) => Number(options[name]) > 0)
        .map((name) => `${name}: ${options[name]}`);
    const parts = [
        `Autosnap ${options.autosnap || "inherited"}`,
        activeRetention.length ? activeRetention.join(" · ") : "No snapshot classes enabled",
    ];
    if (options.autoprune) {
        parts.push(`Autoprune ${options.autoprune}`);
    }
    if (options.recursive) {
        parts.push(`Children ${options.recursive}`);
    }
    if (options.use_template) {
        parts.push(`Templates ${options.use_template}`);
    }
    return parts.join(" · ");
}

function isTemplateUsed(name) {
    const templateName = name.slice("template_".length);
    return sections.some((section) =>
        (section.options.use_template || "")
            .split(",")
            .map((value) => value.trim())
            .includes(templateName)
    );
}

function renderPolicyCard(section, kind) {
    const card = element("article", "zfs-card sanoid-policy-card");
    const title = kind === "template"
        ? `Template: ${section.name.slice("template_".length)}`
        : section.name;
    card.appendChild(element("div", "zfs-card-title", title));
    card.appendChild(element("div", "zfs-card-meta", policySummary(section)));
    const actions = element("div", "zfs-card-actions");
    const edit = element("button", "", "Edit policy");
    edit.type = "button";
    edit.addEventListener("click", () => editPolicy(section, kind));
    actions.appendChild(edit);

    if (section.name !== "template_default") {
        const remove = element("button", "zfs-danger", "Remove");
        remove.type = "button";
        remove.addEventListener("click", () => removePolicy(section, kind));
        actions.appendChild(remove);
    }
    card.appendChild(actions);
    return card;
}

function renderPolicies() {
    policyContainer.replaceChildren();
    const groups = sectionsByType();
    if (!groups.datasets.length && !groups.templates.length) {
        policyContainer.appendChild(element(
            "p",
            "sanoid-policy-empty",
            "No Sanoid policies are configured. Add a dataset policy or reusable template."
        ));
        return;
    }
    [
        ["Dataset policies", groups.datasets, "dataset"],
        ["Reusable templates", groups.templates, "template"],
    ].forEach(([title, policies, kind]) => {
        if (!policies.length) {
            return;
        }
        const group = element("section", "sanoid-policy-group");
        group.appendChild(element("h3", "", title));
        const grid = element("div", "sanoid-policy-grid");
        policies.forEach((policy) => grid.appendChild(renderPolicyCard(policy, kind)));
        group.appendChild(grid);
        policyContainer.appendChild(group);
    });
}

function refreshTemplateNames() {
    templateNames = [...new Set([
        ...defaultTemplateNames,
        ...sections
            .filter((section) => section.name.startsWith("template_"))
            .map((section) => section.name.slice("template_".length)),
    ])].sort();
}

function setDirty(value) {
    dirty = value;
    saveButton.disabled = !dirty;
    discardButton.disabled = !dirty;
    if (dirty) {
        setStatus("Policy changes are not saved.", false, "sanoid-status");
    }
}

async function loadFromServer() {
    const result = await call("sanoid.config.read");
    sections = result.sections || [];
    optionNames = result.option_names || [];
    defaults = result.defaults || {};
    defaultTemplateNames = result.default_template_names || [];
    refreshTemplateNames();
    timerActive = result.timer_active === true;
    renderPolicies();
    addDatasetButton.disabled = false;
    addTemplateButton.disabled = false;
    setDirty(false);
    setStatus(
        timerActive ? "Sanoid timer is active." : "Sanoid timer is not active. Re-run the Cockpit installer to enable it.",
        !timerActive,
        "sanoid-status"
    );
}

function editorOptions(section, kind, datasetNames = []) {
    return openPolicyEditor({
        section,
        kind,
        optionNames,
        defaults,
        templateNames,
        datasetNames,
        existingNames: sections.map((entry) => entry.name),
    });
}

async function addPolicy(kind, datasetNames = []) {
    try {
        const updated = await editorOptions(null, kind, datasetNames);
        if (!updated) {
            return;
        }
        sections = [...sections, updated];
        refreshTemplateNames();
        renderPolicies();
        setDirty(true);
    } catch (error) {
        setStatus(error.message || String(error), true, "sanoid-status");
    }
}

async function addDatasetPolicy() {
    try {
        const datasets = await call("dataset.list", { detailed: true });
        const configured = new Set(sections.map((section) => section.name));
        const available = (datasets || [])
            .filter((dataset) => dataset.type !== "SNAPSHOT" && !configured.has(dataset.name))
            .map((dataset) => dataset.name);
        await addPolicy("dataset", available);
    } catch (error) {
        setStatus(error.message || String(error), true, "sanoid-status");
    }
}

async function editPolicy(section, kind) {
    try {
        const updated = await editorOptions(section, kind);
        if (!updated) {
            return;
        }
        sections = sections.map((entry) => entry.name === section.name ? updated : entry);
        renderPolicies();
        setDirty(true);
    } catch (error) {
        setStatus(error.message || String(error), true, "sanoid-status");
    }
}

function removePolicy(section, kind) {
    if (kind === "template" && isTemplateUsed(section.name)) {
        setStatus(
            `Template ${section.name.slice("template_".length)} is referenced by another policy. Remove those references first.`,
            true,
            "sanoid-status"
        );
        return;
    }
    if (!window.confirm(`Remove ${kind === "template" ? "template" : "policy"} [${section.name}]?`)) {
        return;
    }
    sections = sections.filter((entry) => entry.name !== section.name);
    refreshTemplateNames();
    renderPolicies();
    setDirty(true);
}

async function savePolicy() {
    if (!dirty) {
        return;
    }
    saveButton.disabled = true;
    setStatus("Validating Sanoid policy…", false, "sanoid-status");
    try {
        await call("sanoid.config.save", { sections });
        setDirty(false);
        setStatus(
            timerActive
                ? "Policy validated and saved. Sanoid will apply it on its next timer run."
                : "Policy saved, but the Sanoid timer is not active.",
            !timerActive,
            "sanoid-status"
        );
    } catch (error) {
        saveButton.disabled = false;
        setStatus(error.message || String(error), true, "sanoid-status");
    }
}

async function discardChanges() {
    if (!dirty || !window.confirm("Discard all unsaved Sanoid policy changes?")) {
        return;
    }
    try {
        await loadFromServer();
    } catch (error) {
        setStatus(error.message || String(error), true, "sanoid-status");
    }
}

export async function loadSanoidPolicy() {
    if (dirty) {
        return [];
    }
    try {
        await loadFromServer();
        return [];
    } catch (error) {
        setStatus(error.message || String(error), true, "sanoid-status");
        return [error.message || String(error)];
    }
}
