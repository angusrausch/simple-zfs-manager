const FIELD_GROUPS = [
    {
        title: "Snapshot retention",
        open: true,
        fields: ["autosnap", "autoprune", "frequently", "hourly", "daily", "weekly", "monthly", "yearly", "frequent_period", "prune_defer"],
    },
    {
        title: "Snapshot timing",
        open: true,
        fields: [
            "hourly_min", "daily_hour", "daily_min", "weekly_wday", "weekly_hour", "weekly_min",
            "monthly_mday", "monthly_hour", "monthly_min", "yearly_mon", "yearly_mday",
            "yearly_hour", "yearly_min",
        ],
    },
    {
        title: "Dataset and template behavior",
        open: false,
        fields: ["use_template", "recursive", "process_children_only", "skip_children", "path"],
    },
    {
        title: "Snapshot and pruning hooks",
        open: false,
        fields: [
            "pre_snapshot_script", "post_snapshot_script", "pre_pruning_script", "pruning_script",
            "script_timeout", "no_inconsistent_snapshot", "force_post_snapshot_script",
        ],
    },
    {
        title: "Snapshot monitoring",
        open: false,
        fields: [
            "monitor", "monitor_dont_warn", "monitor_dont_crit",
            "frequently_warn", "frequently_crit", "hourly_warn", "hourly_crit",
            "daily_warn", "daily_crit", "weekly_warn", "weekly_crit",
            "monthly_warn", "monthly_crit", "yearly_warn", "yearly_crit",
        ],
    },
    {
        title: "Pool capacity monitoring",
        open: false,
        fields: ["capacity_warn", "capacity_crit"],
    },
];

const BOOLEAN_FIELDS = new Set([
    "autosnap", "autoprune", "process_children_only", "skip_children",
    "no_inconsistent_snapshot", "force_post_snapshot_script", "monitor",
    "monitor_dont_warn", "monitor_dont_crit",
]);
const RETENTION_FIELDS = new Set(["frequently", "hourly", "daily", "weekly", "monthly", "yearly"]);
const NUMBER_FIELDS = {
    frequently: { min: 0, max: 10000, hint: "Number of frequent snapshots to retain." },
    hourly: { min: 0, max: 10000, hint: "Number of hourly snapshots to retain." },
    daily: { min: 0, max: 10000, hint: "Number of daily snapshots to retain." },
    weekly: { min: 0, max: 10000, hint: "Number of weekly snapshots to retain." },
    monthly: { min: 0, max: 10000, hint: "Number of monthly snapshots to retain." },
    yearly: { min: 0, max: 10000, hint: "Number of yearly snapshots to retain." },
    frequent_period: { min: 1, max: 60, hint: "Minutes between frequent snapshots; use a value that divides 60 evenly." },
    prune_defer: { min: 0, max: 100, hint: "Defer pruning until pool capacity reaches this percentage; 0 always prunes." },
    hourly_min: { min: 0, max: 59 },
    daily_hour: { min: 0, max: 23 },
    daily_min: { min: 0, max: 59 },
    weekly_wday: { min: 0, max: 6 },
    weekly_hour: { min: 0, max: 23 },
    weekly_min: { min: 0, max: 59 },
    monthly_mday: { min: 1, max: 31 },
    monthly_hour: { min: 0, max: 23 },
    monthly_min: { min: 0, max: 59 },
    yearly_mday: { min: 1, max: 31 },
    yearly_hour: { min: 0, max: 23 },
    yearly_min: { min: 0, max: 59 },
    script_timeout: { min: -1, hint: "Execution time limit in seconds; values at or below 0 disable the limit." },
    capacity_warn: { min: 0, max: 100, hint: "Pool usage warning threshold; 0 disables this check." },
    capacity_crit: { min: 0, max: 100, hint: "Pool usage critical threshold; 0 disables this check." },
};
const SELECT_FIELDS = {
    recursive: [
        ["", "Inherit"],
        ["no", "No"],
        ["yes", "Yes (process children individually)"],
        ["zfs", "Use recursive ZFS snapshots"],
    ],
    weekly_wday: [
        ["0", "Sunday"],
        ["1", "Monday"],
        ["2", "Tuesday"],
        ["3", "Wednesday"],
        ["4", "Thursday"],
        ["5", "Friday"],
        ["6", "Saturday"],
    ],
    yearly_mon: [
        ["1", "January"], ["2", "February"], ["3", "March"], ["4", "April"],
        ["5", "May"], ["6", "June"], ["7", "July"], ["8", "August"],
        ["9", "September"], ["10", "October"], ["11", "November"], ["12", "December"],
    ],
};
const LABELS = {
    autosnap: "Create snapshots automatically",
    autoprune: "Prune snapshots automatically",
    frequent_period: "Frequent interval (minutes)",
    prune_defer: "Pruning capacity threshold (%)",
    hourly_min: "Minute of hour",
    daily_hour: "Hour of day",
    daily_min: "Minute of day",
    weekly_wday: "Day of week",
    weekly_hour: "Hour of day",
    weekly_min: "Minute of day",
    monthly_mday: "Day of month",
    monthly_hour: "Hour of day",
    monthly_min: "Minute of day",
    yearly_mon: "Month of year",
    yearly_mday: "Day of month",
    yearly_hour: "Hour of day",
    yearly_min: "Minute of day",
    use_template: "Templates to apply",
    recursive: "Process child datasets",
    process_children_only: "Process children only",
    skip_children: "Skip child datasets",
    path: "Dataset path override",
    pre_snapshot_script: "Before snapshot script",
    post_snapshot_script: "After snapshot script",
    pre_pruning_script: "Before pruning script",
    pruning_script: "After pruning script",
    no_inconsistent_snapshot: "Abort if the pre-snapshot hook fails",
    force_post_snapshot_script: "Run post-snapshot hook after pre-hook failure",
    monitor: "Monitor snapshot health",
    monitor_dont_warn: "Report warnings without warning status",
    monitor_dont_crit: "Report criticals without critical status",
    capacity_warn: "Pool capacity warning (%)",
    capacity_crit: "Pool capacity critical (%)",
};
const HINTS = {
    use_template: "Comma-separated template names; order matters. Templates must be defined before use.",
    skip_children: "When enabled, do not process child datasets.",
    path: "Advanced Sanoid path override. Leave blank to use the section's dataset name.",
    capacity_warn: "Set these only on a pool-root policy. 0 disables the check.",
    capacity_crit: "Set these only on a pool-root policy. 0 disables the check.",
};
const WEEKDAY_HINT = "Sanoid uses 0 for Sunday through 6 for Saturday.";
const DEFAULT_VALUE_HINT = "Leave blank to inherit the template or Sanoid default.";

const dialog = document.getElementById("sanoid-dialog");
const form = document.getElementById("sanoid-form");
const fieldsContainer = document.getElementById("sanoid-form-fields");
const formError = document.getElementById("sanoid-form-error");
const submitButton = document.getElementById("sanoid-submit");
let resolveEditor;

function normalizeBoolean(value) {
    if (["1", "true", "yes", "on"].includes(String(value).toLowerCase())) {
        return "yes";
    }
    if (["0", "false", "no", "off"].includes(String(value).toLowerCase())) {
        return "no";
    }
    return value;
}

function makeOptionField(key, options, defaults, templateNames) {
    const wrapper = document.createElement("div");
    wrapper.className = "sanoid-field";
    const controlId = `sanoid-option-${key}`;
    const label = document.createElement("label");
    label.htmlFor = controlId;
    label.textContent = LABELS[key] || key.replaceAll("_", " ");

    let control;
    if (BOOLEAN_FIELDS.has(key)) {
        control = document.createElement("select");
        [
            ["", "Inherit"],
            ["yes", "Yes"],
            ["no", "No"],
        ].forEach(([value, text]) => {
            const option = new Option(text, value);
            control.appendChild(option);
        });
        control.value = normalizeBoolean(options[key] || "");
    } else if (SELECT_FIELDS[key]) {
        control = document.createElement("select");
        SELECT_FIELDS[key].forEach(([value, text]) => {
            const option = new Option(text, value);
            control.appendChild(option);
        });
        const currentValue = options[key] || "";
        if (currentValue && !Array.from(control.options).some((option) => option.value === currentValue)) {
            control.appendChild(new Option(`Current value: ${currentValue}`, currentValue));
        }
        control.value = currentValue;
    } else {
        control = document.createElement("input");
        control.type = NUMBER_FIELDS[key] ? "number" : "text";
        control.value = options[key] || "";
        if (NUMBER_FIELDS[key]) {
            const bounds = NUMBER_FIELDS[key];
            if (bounds.min !== undefined) {
                control.min = String(bounds.min);
            }
            if (bounds.max !== undefined) {
                control.max = String(bounds.max);
            }
            control.step = "1";
        }
    }
    control.id = controlId;
    control.dataset.policyOption = key;
    if (!control.value && defaults[key] !== undefined) {
        control.placeholder = `Default: ${defaults[key]}`;
    }
    wrapper.append(label, control);

    const hint = NUMBER_FIELDS[key]?.hint || (
        key === "use_template"
            ? `Comma-separated template names; order matters. Available: ${templateNames.join(", ")}.`
            : HINTS[key]
    ) || (
        key === "weekly_wday" ? WEEKDAY_HINT : DEFAULT_VALUE_HINT
    );
    if (hint) {
        const description = document.createElement("small");
        description.textContent = hint;
        wrapper.appendChild(description);
    }
    return wrapper;
}

function appendNameField(section, kind, datasetNames) {
    const wrapper = document.createElement("div");
    wrapper.className = "sanoid-editor-name";
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.id = "sanoid-section-name";
    input.required = true;
    input.autocomplete = "off";
    if (section) {
        input.value = kind === "template" ? section.name.slice("template_".length) : section.name;
        input.readOnly = true;
    } else if (kind === "template") {
        input.pattern = "[A-Za-z0-9_.-]+";
        input.placeholder = "e.g. production";
    } else {
        input.setAttribute("list", "sanoid-dataset-options");
        input.pattern = "[A-Za-z0-9_.:-]+(/[A-Za-z0-9_.:-]+)*";
        input.placeholder = "e.g. tank/home";
        const datalist = document.createElement("datalist");
        datalist.id = "sanoid-dataset-options";
        datasetNames.forEach((name) => datalist.appendChild(new Option(name, name)));
        wrapper.appendChild(datalist);
    }
    label.htmlFor = input.id;
    label.textContent = kind === "template" ? "Template name" : "Dataset name";
    wrapper.append(label, input);
    const hint = document.createElement("small");
    hint.textContent = kind === "template"
        ? "Policies can reuse this template by name."
        : "Choose an existing dataset or enter a valid ZFS dataset name.";
    wrapper.appendChild(hint);
    return wrapper;
}

function makeFieldGroup(title, open, keys, optionNames, options, defaults, templateNames) {
    const group = document.createElement("details");
    group.className = "sanoid-field-group";
    group.open = open;
    const summary = document.createElement("summary");
    summary.textContent = title;
    const grid = document.createElement("div");
    grid.className = "sanoid-field-grid";
    keys.forEach((key) => {
        if (optionNames.includes(key)) {
            grid.appendChild(makeOptionField(key, options, defaults, templateNames));
        }
    });
    if (!grid.childElementCount) {
        return null;
    }
    group.append(summary, grid);
    return group;
}

function closeEditor(value) {
    if (!resolveEditor) {
        return;
    }
    const resolve = resolveEditor;
    resolveEditor = null;
    dialog.close();
    resolve(value);
}

export function openPolicyEditor({
    section,
    kind,
    optionNames,
    defaults,
    templateNames = [],
    datasetNames = [],
    existingNames = [],
}) {
    fieldsContainer.replaceChildren();
    formError.textContent = "";
    submitButton.disabled = false;
    const title = section
        ? `Edit ${kind === "template" ? "template" : "policy"}`
        : `Add ${kind === "template" ? "template" : "dataset policy"}`;
    document.getElementById("sanoid-dialog-title").textContent = title;
    fieldsContainer.appendChild(appendNameField(section, kind, datasetNames));

    const options = { ...(section?.options || {}) };
    const grouped = new Set();
    FIELD_GROUPS.forEach((group) => {
        const visibleFields = group.fields.filter((key) => optionNames.includes(key));
        visibleFields.forEach((key) => grouped.add(key));
        const node = makeFieldGroup(
            group.title,
            group.open,
            visibleFields,
            optionNames,
            options,
            defaults,
            templateNames
        );
        if (node) {
            fieldsContainer.appendChild(node);
        }
    });

    const otherFields = optionNames.filter((key) => !grouped.has(key));
    const otherGroup = makeFieldGroup(
        "Other Sanoid options",
        false,
        otherFields,
        optionNames,
        options,
        defaults,
        templateNames
    );
    if (otherGroup) {
        fieldsContainer.appendChild(otherGroup);
    }

    return new Promise((resolve) => {
        resolveEditor = resolve;
        form.onsubmit = (event) => {
            event.preventDefault();
            const nameInput = document.getElementById("sanoid-section-name");
            const enteredName = nameInput.value.trim();
            const name = kind === "template" ? `template_${enteredName}` : enteredName;
            if (kind === "dataset" && enteredName.split("/").some((part) =>
                !/^[A-Za-z0-9_.:-]+$/.test(part)
                || part === "."
                || part === ".."
                || part.startsWith("-")
            )) {
                formError.textContent = "Enter a valid ZFS dataset name.";
                return;
            }
            if (!section && existingNames.includes(name)) {
                formError.textContent = `A policy section named [${name}] already exists.`;
                return;
            }
            const updatedOptions = { ...options };
            fieldsContainer.querySelectorAll("[data-policy-option]").forEach((control) => {
                const key = control.dataset.policyOption;
                if (control.value === "") {
                    delete updatedOptions[key];
                } else {
                    updatedOptions[key] = control.value;
                }
            });
            closeEditor({ name, options: updatedOptions });
        };
        document.getElementById("sanoid-cancel").onclick = () => closeEditor(null);
        dialog.oncancel = (event) => {
            event.preventDefault();
            closeEditor(null);
        };
        dialog.showModal();
        document.getElementById("sanoid-section-name").focus();
    });
}
